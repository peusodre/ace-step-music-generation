"""
FastAPI web interface for ACE-Step on EC2
"""

import os
import tempfile
import uuid
import json
import time
from typing import Optional, List
from pathlib import Path
import asyncio
from contextlib import asynccontextmanager

from fastapi import FastAPI, File, UploadFile, HTTPException, BackgroundTasks, Form
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
import uvicorn
from loguru import logger

import torch
from acestep.pipeline_ace_step import ACEStepPipeline


# Global pipeline instance
pipeline = None


class GenerationRequest(BaseModel):
    task: str = "extend"  # "extend" or "repaint"
    prompt: str = "Electronic dance music, upbeat, energetic"
    lyrics: str = ""
    
    # Repaint controls
    inpaint_start_time: float = 0.0
    inpaint_end_time: float = 0.0
    repaint_strength: float = 0.5
    
    # Extend controls
    target_total_seconds: float = 60.0
    seam_seconds: float = 0.75
    extend_bootstrap_edge_sec: float = 2.0
    
    # Diffusion/guidance
    infer_steps: int = 60
    scheduler_type: str = "heun"  # "euler", "heun", "pingpong"
    cfg_type: str = "apg"  # "apg", "cfg", "cfg_star"
    guidance_scale: float = 12.0
    omega_scale: float = 8.0
    guidance_interval_decay: float = 0.9
    min_guidance_scale: float = 3.0
    guidance_scale_text: float = 0.0
    guidance_scale_lyric: float = 0.0
    
    # Seeds
    seed: Optional[int] = None
    retake_seed: Optional[int] = None
    
    # LoRA
    lora_name_or_path: str = "none"
    lora_weight: float = 1.0
    
    # Output
    output_format: str = "mp3"  # "wav", "mp3", "ogg"
    sample_rate: int = 44100


class GenerationResponse(BaseModel):
    task_id: str
    status: str
    message: str
    download_url: Optional[str] = None


class ProgressInfo(BaseModel):
    steps_completed: int
    total_steps: int
    percentage: float
    time_elapsed: int  # seconds
    eta_seconds: int   # estimated time remaining in seconds
    current_step_time: float  # average time per step

class StatusResponse(BaseModel):
    task_id: str
    status: str
    progress: Optional[ProgressInfo] = None
    message: str
    download_url: Optional[str] = None


# Store for tracking generation tasks
generation_tasks = {}
GENERATIONS_FILE = "generations.json"

def load_generations():
    """Load generations from persistent storage"""
    global generation_tasks
    if os.path.exists(GENERATIONS_FILE):
        try:
            with open(GENERATIONS_FILE, 'r') as f:
                generation_tasks = json.load(f)
                logger.info(f"Loaded {len(generation_tasks)} generations from storage")
        except Exception as e:
            logger.error(f"Failed to load generations: {e}")
            generation_tasks = {}
    else:
        generation_tasks = {}

def save_generations():
    """Save generations to persistent storage"""
    try:
        with open(GENERATIONS_FILE, 'w') as f:
            json.dump(generation_tasks, f, indent=2)
        logger.info(f"Saved {len(generation_tasks)} generations to storage")
    except Exception as e:
        logger.error(f"Failed to save generations: {e}")


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Initialize the pipeline on startup"""
    global pipeline
    
    logger.info("Initializing ACE-Step pipeline...")
    
    # Load persistent generations
    load_generations()
    
    # Set environment variables
    os.environ["TOKENIZERS_PARALLELISM"] = "false"
    os.environ["HF_HUB_DISABLE_PROGRESS_BARS"] = "1"
    os.environ["HF_HUB_DISABLE_TELEMETRY"] = "1"
    
    # Determine optimal dtype
    dtype = "bfloat16"
    try:
        if torch.backends.mps.is_available():
            dtype = "float32"
        elif torch.cuda.is_available() and not torch.cuda.is_bf16_supported():
            dtype = "float32"
        elif not torch.cuda.is_available():
            dtype = "float32"
    except Exception:
        dtype = "float32"
    
    # Initialize pipeline
    pipeline = ACEStepPipeline(
        checkpoint_dir=None,
        device_id=0,
        dtype=dtype,
        torch_compile=True,
        cpu_offload=True,
        overlapped_decode=True,
    )
    pipeline.load_checkpoint()
    
    logger.info("Pipeline initialized successfully!")
    
    yield
    
    # Cleanup on shutdown
    logger.info("Shutting down...")


app = FastAPI(
    title="ACE-Step EC2 API",
    description="Music generation API using ACE-Step model",
    version="1.0.0",
    lifespan=lifespan
)

# Add CORS middleware
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # Configure this properly for production
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


def _duration_sec(wav_path: str) -> float:
    """Get duration of audio file in seconds"""
    try:
        import librosa
        return float(librosa.get_duration(path=wav_path))
    except Exception:
        import torchaudio
        info = torchaudio.info(wav_path)
        return info.num_frames / float(info.sample_rate)


def _validate_request(request: GenerationRequest, input_audio_path: Optional[str]) -> None:
    """Validate the generation request"""
    if request.task not in ("extend", "repaint"):
        raise ValueError("task must be 'extend' or 'repaint'")
    
    if request.task in ("extend", "repaint") and not input_audio_path:
        raise ValueError(f"Task '{request.task}' requires input audio")
    
    if request.task == "repaint" and request.inpaint_end_time <= request.inpaint_start_time:
        raise ValueError("inpaint_end_time must be greater than inpaint_start_time")


async def generate_music_task(task_id: str, request: GenerationRequest, input_audio_path: str):
    """Background task for music generation"""
    try:
        generation_tasks[task_id]["status"] = "processing"
        generation_tasks[task_id]["message"] = "Starting music generation..."
        generation_tasks[task_id]["progress"] = {
            "steps_completed": 0,
            "total_steps": int(request.infer_steps),
            "percentage": 0.0,
            "time_elapsed": 0,
            "eta_seconds": 0,
            "current_step_time": 0.0
        }
        
        # Validate request
        _validate_request(request, input_audio_path)
        
        # Prepare seeds
        manual_seeds = [request.seed] if request.seed is not None else None
        retake_seeds = [request.retake_seed] if request.retake_seed is not None else manual_seeds
        
        # Build repaint window
        if request.task == "extend":
            src_len = _duration_sec(input_audio_path)
            repaint_start = 0.0
            repaint_end = float(request.target_total_seconds)
            guidance_scale_eff = max(request.guidance_scale, 12.0)
            min_cfg_eff = max(request.min_guidance_scale, 6.0)
        else:
            repaint_start = float(request.inpaint_start_time)
            repaint_end = float(request.inpaint_end_time)
            guidance_scale_eff = request.guidance_scale
            min_cfg_eff = request.min_guidance_scale
        
        retake_variance = float(request.repaint_strength)
        logger.info(f"[DEBUG] repaint_strength received: {request.repaint_strength}, retake_variance: {retake_variance}")
        
        # Create temp directory for output
        temp_dir = tempfile.mkdtemp()
        
        # Call the pipeline
        kwargs = dict(
            format=request.output_format,
            save_path=temp_dir,
            sample_rate=int(request.sample_rate),
            
            task=request.task,
            src_audio_path=input_audio_path,
            repaint_start=repaint_start,
            repaint_end=repaint_end,
            
            prompt=request.prompt,
            lyrics=request.lyrics,
            
            infer_step=int(request.infer_steps),
            scheduler_type=request.scheduler_type,
            cfg_type=request.cfg_type,
            guidance_scale=float(guidance_scale_eff),
            omega_scale=float(request.omega_scale),
            guidance_interval_decay=float(request.guidance_interval_decay),
            min_guidance_scale=float(min_cfg_eff),
            guidance_scale_text=float(request.guidance_scale_text),
            guidance_scale_lyric=float(request.guidance_scale_lyric),
            
            manual_seeds=manual_seeds,
            retake_seeds=retake_seeds,
            retake_variance=retake_variance,
            
            seam_seconds=float(request.seam_seconds),
            extend_bootstrap_edge_sec=float(request.extend_bootstrap_edge_sec),
            
            lora_name_or_path=request.lora_name_or_path,
            lora_weight=float(request.lora_weight),
            
            batch_size=1,
            debug=False,
        )
        
        generation_tasks[task_id]["message"] = "Generating music..."
        
        # Create a custom pipeline wrapper with progress tracking
        def pipeline_with_progress(**pipeline_kwargs):
            import time
            import threading
            start_time = time.time()
            
            # Create a custom tqdm class that updates our progress
            class ProgressTqdm:
                def __init__(self, iterable, total=None, disable=False):
                    logger.info(f"[DEBUG] ProgressTqdm.__init__ called with total={total}, disable={disable}")
                    self.iterable = iterable
                    self.total = total or len(iterable)
                    self.disable = disable
                    self.n = 0
                    self.start_time = time.time()
                    
                def __iter__(self):
                    for item in self.iterable:
                        yield item
                        if not self.disable:
                            self.n += 1
                            self._update_progress()
                
                def _update_progress(self):
                    current_time = time.time()
                    elapsed = current_time - self.start_time
                    
                    if self.n > 0:
                        avg_time_per_step = elapsed / self.n
                        remaining_steps = self.total - self.n
                        eta = remaining_steps * avg_time_per_step
                        
                        generation_tasks[task_id]["progress"] = {
                            "steps_completed": self.n,
                            "total_steps": self.total,
                            "percentage": (self.n / self.total) * 100,
                            "time_elapsed": int(elapsed),
                            "eta_seconds": int(eta),
                            "current_step_time": avg_time_per_step
                        }
                        # Save progress updates to persistent storage
                        save_generations()
            
            # Monkey patch tqdm to use our custom class
            import tqdm
            import acestep.pipeline_ace_step
            original_tqdm = tqdm.tqdm
            
            def custom_tqdm(iterable, *args, **kwargs):
                logger.info(f"[DEBUG] custom_tqdm called with args={args}, kwargs={kwargs}")
                if 'total' in kwargs or (args and len(args) > 0):
                    total = kwargs.get('total', args[0] if args else None)
                    disable = kwargs.get('disable', False)
                    logger.info(f"[DEBUG] Using ProgressTqdm with total={total}, disable={disable}")
                    return ProgressTqdm(iterable, total=total, disable=disable)
                else:
                    logger.info(f"[DEBUG] Using original tqdm")
                    return original_tqdm(iterable, *args, **kwargs)
            
            # Patch both the module-level import and the pipeline's import
            tqdm.tqdm = custom_tqdm
            acestep.pipeline_ace_step.tqdm = custom_tqdm
            
            try:
                return pipeline(**pipeline_kwargs)
            finally:
                # Restore original tqdm
                tqdm.tqdm = original_tqdm
                acestep.pipeline_ace_step.tqdm = original_tqdm
        
        # Run the pipeline asynchronously to prevent blocking the event loop
        output_paths = await asyncio.to_thread(pipeline_with_progress, **kwargs)
        
        if not output_paths or len(output_paths) == 0:
            raise RuntimeError("Pipeline returned no output files")
        
        output_path = output_paths[0]
        if not os.path.exists(output_path):
            raise RuntimeError(f"Output file does not exist: {output_path}")
        
        # Move output to a permanent location
        output_filename = f"{task_id}.{request.output_format}"
        permanent_output_path = f"/tmp/generated/{output_filename}"
        os.makedirs(os.path.dirname(permanent_output_path), exist_ok=True)
        
        import shutil
        shutil.move(output_path, permanent_output_path)
        
        # Update task status
        generation_tasks[task_id]["status"] = "completed"
        generation_tasks[task_id]["message"] = "Generation completed successfully!"
        generation_tasks[task_id]["download_url"] = f"/download/{task_id}"
        generation_tasks[task_id]["completed_at"] = time.time()
        
        # Save to persistent storage
        save_generations()
        
        # Cleanup temp directory
        shutil.rmtree(temp_dir, ignore_errors=True)
        
    except Exception as e:
        logger.error(f"Generation failed for task {task_id}: {e}")
        generation_tasks[task_id]["status"] = "failed"
        generation_tasks[task_id]["message"] = f"Generation failed: {str(e)}"


@app.get("/")
async def root():
    """Health check endpoint"""
    return {
        "message": "ACE-Step EC2 API is running!",
        "status": "healthy",
        "pipeline_loaded": pipeline is not None
    }


@app.get("/health")
async def health_check():
    """Detailed health check"""
    return {
        "status": "healthy",
        "pipeline_loaded": pipeline is not None,
        "gpu_available": torch.cuda.is_available(),
        "gpu_count": torch.cuda.device_count() if torch.cuda.is_available() else 0,
        "device": str(torch.cuda.get_device_name(0)) if torch.cuda.is_available() else "CPU"
    }


@app.post("/generate", response_model=GenerationResponse)
async def generate_music(
    background_tasks: BackgroundTasks,
    request: str = Form(...),
    input_audio: UploadFile = File(None)
):
    """Generate music using ACE-Step"""
    if pipeline is None:
        raise HTTPException(status_code=503, detail="Pipeline not initialized")
    
    # Parse the JSON request string
    try:
        import json
        request_data = json.loads(request)
        request_obj = GenerationRequest(**request_data)
    except (json.JSONDecodeError, ValueError) as e:
        raise HTTPException(status_code=400, detail=f"Invalid request format: {str(e)}")
    
    # Generate unique task ID
    task_id = str(uuid.uuid4())
    
    # Initialize task tracking
    generation_tasks[task_id] = {
        "status": "queued",
        "message": "Task queued for processing",
        "download_url": None,
        "task": request_obj.task,
        "prompt": request_obj.prompt,
        "lyrics": request_obj.lyrics,
        "created_at": time.time(),
        # Store all generation parameters
        "parameters": {
            "target_total_seconds": request_obj.target_total_seconds,
            "infer_steps": request_obj.infer_steps,
            "guidance_scale": request_obj.guidance_scale,
            "guidance_scale_text": request_obj.guidance_scale_text,
            "guidance_scale_lyric": request_obj.guidance_scale_lyric,
            "omega_scale": request_obj.omega_scale,
            "guidance_interval_decay": request_obj.guidance_interval_decay,
            "min_guidance_scale": request_obj.min_guidance_scale,
            "scheduler_type": request_obj.scheduler_type,
            "output_format": request_obj.output_format,
            "sample_rate": request_obj.sample_rate,
            "inpaint_start_time": request_obj.inpaint_start_time,
            "inpaint_end_time": request_obj.inpaint_end_time,
            "repaint_strength": request_obj.repaint_strength,
            "seed": request_obj.seed,
            "retake_seed": request_obj.retake_seed
        }
    }
    
    # Save to persistent storage
    save_generations()
    
    # Handle input audio
    input_audio_path = None
    if input_audio:
        # Save uploaded file temporarily
        temp_dir = tempfile.mkdtemp()
        input_audio_path = os.path.join(temp_dir, f"input_{input_audio.filename}")
        
        with open(input_audio_path, "wb") as f:
            content = await input_audio.read()
            f.write(content)
    
    # Start background task
    background_tasks.add_task(generate_music_task, task_id, request_obj, input_audio_path)
    
    return GenerationResponse(
        task_id=task_id,
        status="queued",
        message="Task queued for processing"
    )


@app.get("/status/{task_id}", response_model=StatusResponse)
async def get_task_status(task_id: str):
    """Get the status of a generation task"""
    if task_id not in generation_tasks:
        raise HTTPException(status_code=404, detail="Task not found")
    
    task_info = generation_tasks[task_id]
    progress_info = None
    if "progress" in task_info and task_info["progress"]:
        progress_info = ProgressInfo(**task_info["progress"])
    
    return StatusResponse(
        task_id=task_id,
        status=task_info["status"],
        progress=progress_info,
        message=task_info["message"],
        download_url=task_info.get("download_url")
    )


@app.get("/download/{task_id}")
async def download_result(task_id: str):
    """Download the generated audio file"""
    if task_id not in generation_tasks:
        raise HTTPException(status_code=404, detail="Task not found")
    
    task_info = generation_tasks[task_id]
    if task_info["status"] != "completed":
        raise HTTPException(status_code=400, detail="Task not completed yet")
    
    download_url = task_info.get("download_url")
    if not download_url:
        raise HTTPException(status_code=404, detail="Download URL not available")
    
    # Get the output format from task parameters
    output_format = task_info.get("parameters", {}).get("output_format", "wav")
    filename = f"{task_id}.{output_format}"
    
    file_path = f"/tmp/generated/{filename}"
    if not os.path.exists(file_path):
        raise HTTPException(status_code=404, detail="Generated file not found")
    
    # Set appropriate media type
    media_type = "audio/wav" if output_format == "wav" else "audio/mpeg"
    
    return FileResponse(
        path=file_path,
        filename=filename,
        media_type=media_type
    )

@app.get("/preview/{task_id}")
async def preview_result(task_id: str):
    """Preview the generated audio file (streaming)"""
    if task_id not in generation_tasks:
        raise HTTPException(status_code=404, detail="Task not found")
    
    task_info = generation_tasks[task_id]
    if task_info["status"] != "completed":
        raise HTTPException(status_code=400, detail="Task not completed yet")
    
    # Get the output format from task parameters
    output_format = task_info.get("parameters", {}).get("output_format", "wav")
    filename = f"{task_id}.{output_format}"
    file_path = f"/tmp/generated/{filename}"
    
    if not os.path.exists(file_path):
        raise HTTPException(status_code=404, detail="Generated file not found")
    
    # Set appropriate media type
    media_type = "audio/wav" if output_format == "wav" else "audio/mpeg"
    
    return FileResponse(
        path=file_path,
        media_type=media_type,
        headers={"Accept-Ranges": "bytes"}
    )


@app.get("/tasks")
async def list_tasks():
    """List all generation tasks"""
    return {
        "tasks": [
            {
                "task_id": task_id,
                "status": info["status"],
                "message": info["message"],
                "download_url": info.get("download_url"),
                "task": info.get("task"),
                "prompt": info.get("prompt"),
                "lyrics": info.get("lyrics"),
                "parameters": info.get("parameters"),
                "created_at": info.get("created_at"),
                "completed_at": info.get("completed_at"),
                "progress": info.get("progress")
            }
            for task_id, info in generation_tasks.items()
        ]
    }

@app.delete("/tasks/{task_id}")
async def delete_task(task_id: str):
    """Delete a generation task"""
    if task_id not in generation_tasks:
        raise HTTPException(status_code=404, detail="Task not found")
    
    # Remove the audio file if it exists
    filename = f"{task_id}.wav"
    file_path = f"/tmp/generated/{filename}"
    if os.path.exists(file_path):
        try:
            os.remove(file_path)
        except Exception as e:
            logger.warning(f"Failed to delete audio file {file_path}: {e}")
    
    # Remove from memory and save
    del generation_tasks[task_id]
    save_generations()
    
    return {"message": "Task deleted successfully"}

@app.get("/logs")
async def get_logs():
    """Get recent logs"""
    try:
        with open("runpod.log", "r") as f:
            lines = f.readlines()
            # Return last 50 lines
            return {"logs": lines[-50:]}
    except FileNotFoundError:
        return {"logs": ["No logs available"]}


@app.get("/editor", response_class=HTMLResponse)
async def serve_ui():
    """Serve the ACE-Step music editor UI"""
    try:
        with open("ui/ui.html", "r") as f:
            return HTMLResponse(content=f.read())
    except FileNotFoundError:
        return HTMLResponse(content="<h1>UI not found</h1><p>Please upload ui.html to ui/ directory</p>", status_code=404)


if __name__ == "__main__":
    # Create necessary directories
    os.makedirs("/tmp/generated", exist_ok=True)
    
    # Run the server
    uvicorn.run(
        "app:app",
        host="0.0.0.0",
        port=8000,
        reload=False,
        workers=2  # Allow 2 workers for better concurrency while managing memory
    )
