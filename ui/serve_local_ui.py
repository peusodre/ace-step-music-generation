#!/usr/bin/env python3
"""
Local UI Server for ACE-Step Music Editor
Serves the local_ui.html file for easy iteration and testing
"""

import http.server
import socketserver
import webbrowser
import os
import sys
from pathlib import Path

def main():
    # Get the directory where this script is located
    script_dir = Path(__file__).parent
    os.chdir(script_dir)
    
    # Check if ui.html exists
    if not os.path.exists('ui.html'):
        print("❌ Error: ui.html not found!")
        print("Make sure you're running this from the ace-step-ec2 directory")
        sys.exit(1)
    
    # Configuration
    PORT = 8080
    HOST = 'localhost'
    
    class CustomHTTPRequestHandler(http.server.SimpleHTTPRequestHandler):
        def end_headers(self):
            # Add CORS headers to allow API calls to the remote server
            self.send_header('Access-Control-Allow-Origin', '*')
            self.send_header('Access-Control-Allow-Methods', 'GET, POST, OPTIONS')
            self.send_header('Access-Control-Allow-Headers', 'Content-Type')
            super().end_headers()
        
        def do_OPTIONS(self):
            # Handle preflight requests
            self.send_response(200)
            self.end_headers()
    
    try:
        with socketserver.TCPServer((HOST, PORT), CustomHTTPRequestHandler) as httpd:
            print("🎵 ACE-Step Local UI Server")
            print("=" * 40)
            print(f"🌐 Server running at: http://{HOST}:{PORT}")
            print(f"📁 Serving from: {script_dir}")
            print(f"🎯 UI File: ui.html")
            print("")
            print("💡 Tips:")
            print("  • The UI will connect to the remote API at 54.160.168.203:8000")
            print("  • Make sure the remote server is running")
            print("  • Edit ui.html and refresh the browser to see changes")
            print("")
            print("Press Ctrl+C to stop the server")
            print("=" * 40)
            
            # Try to open the browser automatically
            try:
                webbrowser.open(f'http://{HOST}:{PORT}/ui.html')
                print("🚀 Opening browser...")
            except Exception as e:
                print(f"⚠️  Could not open browser automatically: {e}")
                print(f"   Please open http://{HOST}:{PORT}/ui.html manually")
            
            print("")
            httpd.serve_forever()
            
    except KeyboardInterrupt:
        print("\n👋 Server stopped by user")
    except OSError as e:
        if e.errno == 48:  # Address already in use
            print(f"❌ Error: Port {PORT} is already in use!")
            print(f"   Try running: lsof -ti:{PORT} | xargs kill -9")
            print(f"   Or use a different port by editing this script")
        else:
            print(f"❌ Error starting server: {e}")
        sys.exit(1)
    except Exception as e:
        print(f"❌ Unexpected error: {e}")
        sys.exit(1)

if __name__ == "__main__":
    main()
