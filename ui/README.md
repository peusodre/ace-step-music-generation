# ACE-Step UI

This directory contains the simplified UI for the ACE-Step music generation application.

## 📁 Files

| File | Purpose |
|------|---------|
| `ui.html` | Main music editor interface served at `/editor` endpoint |
| `serve_local_ui.py` | Local development server for testing UI changes |

## 🚀 Usage

### **Production**
The UI is automatically served by the main application at:
- **Live URL**: https://3qzoo9fs8qxjmb-8000.proxy.runpod.net/editor
- **Endpoint**: `/editor`

### **Local Development**
For local UI development and testing:

```bash
cd ui/
python serve_local_ui.py
```

This will:
- Start a local server on port 8080
- Serve the UI for local testing
- Connect to the remote API for functionality
- Open browser automatically

## 🎵 UI Features

The interface provides:
- **Extend**: Extend existing audio files
- **Repaint**: Modify specific sections of audio
- **Audio Upload**: Drag & drop or microphone recording
- **Music Generation**: With play/stop controls
- **Advanced Controls**: Quality, scheduler, guidance settings
- **Workspace**: Generations history, recent files, system logs

## 🔧 Development

1. **Edit UI**: Modify `ui.html` for interface changes
2. **Test Locally**: Run `serve_local_ui.py` for local testing
3. **Deploy**: Sync changes to RunPod instance
4. **Test Live**: Visit the live application URL

## 📝 Notes

- The UI connects to the remote API for music generation
- All functionality is contained in the single `ui.html` file
- The local server is for development only
- Production serves the UI directly from the main application
