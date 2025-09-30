#!/bin/bash

# ACE-Step Service Startup Script
# This script properly starts the service without hanging SSH sessions

set -e

echo "🚀 Starting ACE-Step service..."

# Kill any existing processes
echo "🛑 Stopping existing service..."
pkill -f "python.*app.py" 2>/dev/null || true
sleep 2

# Start the service using tmux if available, otherwise use nohup with proper detaching
if command -v tmux >/dev/null 2>&1; then
    echo "📺 Using tmux for background execution..."
    tmux new-session -d -s ace-step "python app.py"
    echo "✅ Service started in tmux session 'ace-step'"
    echo "📋 To view logs: tmux attach -t ace-step"
    echo "🛑 To stop: tmux kill-session -t ace-step"
elif command -v screen >/dev/null 2>&1; then
    echo "📺 Using screen for background execution..."
    screen -dmS ace-step python app.py
    echo "✅ Service started in screen session 'ace-step'"
    echo "📋 To view logs: screen -r ace-step"
    echo "🛑 To stop: screen -S ace-step -X quit"
else
    echo "📝 Using nohup for background execution..."
    # Use a more reliable method for background execution
    python app.py > runpod.log 2>&1 &
    PID=$!
    echo $PID > runpod.pid
    echo "✅ Service started with PID: $PID"
    echo "📋 To view logs: tail -f runpod.log"
    echo "🛑 To stop: kill $PID"
fi

# Wait a moment for startup
sleep 3

# Check if service is running
if command -v tmux >/dev/null 2>&1; then
    if tmux has-session -t ace-step 2>/dev/null; then
        echo "✅ Service is running in tmux session"
    else
        echo "❌ Service failed to start in tmux"
        exit 1
    fi
elif command -v screen >/dev/null 2>&1; then
    if screen -list | grep -q ace-step; then
        echo "✅ Service is running in screen session"
    else
        echo "❌ Service failed to start in screen"
        exit 1
    fi
else
    if [ -f "runpod.pid" ]; then
        PID=$(cat runpod.pid)
        if kill -0 "$PID" 2>/dev/null; then
            echo "✅ Service is running with PID: $PID"
        else
            echo "❌ Service failed to start (PID: $PID)"
            exit 1
        fi
    else
        echo "❌ PID file not found"
        exit 1
    fi
fi

# Test the service
echo "🧪 Testing service health..."
if curl -s http://localhost:8000/health >/dev/null 2>&1; then
    echo "✅ Service is healthy and responding"
    echo "🌐 Application available at: http://localhost:8000"
    echo "🎵 UI available at: http://localhost:8000/editor"
else
    echo "⚠️  Service started but health check failed"
    echo "📋 Check logs for details"
fi

echo ""
echo "🎉 Service startup complete!"
echo "📊 Management commands:"
echo "  - View logs: tail -f runpod.log"
echo "  - Check status: ps aux | grep python"
echo "  - Test health: curl http://localhost:8000/health"
