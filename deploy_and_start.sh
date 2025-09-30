#!/bin/bash

# Complete Deployment and Startup Script for ACE-Step
# Usage: ./deploy_and_start.sh [HOST] [PORT] [SSH_KEY_PATH]

set -e

# Default values
HOST="${1:-194.68.245.198}"
PORT="${2:-22167}"
SSH_KEY="${3:-./ssh-keys/id_rsa}"

echo "🚀 ACE-Step Complete Deployment and Startup"
echo "============================================="
echo "📡 Host: $HOST"
echo "🔌 Port: $PORT"
echo "🔑 SSH Key: $SSH_KEY"
echo ""

# Check if SSH key exists
if [ ! -f "$SSH_KEY" ]; then
    echo "❌ SSH key not found: $SSH_KEY"
    exit 1
fi

# Set proper permissions for SSH key
chmod 600 "$SSH_KEY"

# Test SSH connection
echo "🔌 Testing SSH connection..."
if ! ssh -i "$SSH_KEY" -p "$PORT" -o ConnectTimeout=10 -o BatchMode=yes "root@$HOST" "echo 'SSH connection successful'" >/dev/null 2>&1; then
    echo "❌ SSH connection failed. Please check:"
    echo "   - Host is accessible: $HOST"
    echo "   - Port is correct: $PORT"
    echo "   - SSH key is valid: $SSH_KEY"
    exit 1
fi
echo "✅ SSH connection successful"

# Deploy the project
echo "📤 Deploying project to server..."
rsync -avz --exclude='.git' --exclude='__pycache__' --exclude='*.log' ./ "root@$HOST:~/ace-step/"

# Make scripts executable on server
echo "🔧 Setting up scripts on server..."
ssh -i "$SSH_KEY" -p "$PORT" "root@$HOST" "cd ace-step && chmod +x start_service.sh deploy_and_start.sh"

# Start the service
echo "🚀 Starting service on server..."
ssh -i "$SSH_KEY" -p "$PORT" "root@$HOST" "cd ace-step && ./start_service.sh"

echo ""
echo "🎉 Deployment and startup complete!"
echo ""
echo "🌐 Your ACE-Step application is now available at:"
echo "   http://$HOST:8000"
echo "   http://$HOST:8000/editor"
echo ""
echo "🔧 Management commands:"
echo "   SSH: ssh -i $SSH_KEY -p $PORT root@$HOST"
echo "   View logs: ssh -i $SSH_KEY -p $PORT root@$HOST 'cd ace-step && tail -f runpod.log'"
echo "   Check status: ssh -i $SSH_KEY -p $PORT root@$HOST 'cd ace-step && ps aux | grep python'"
echo "   Restart: ssh -i $SSH_KEY -p $PORT root@$HOST 'cd ace-step && ./start_service.sh'"
