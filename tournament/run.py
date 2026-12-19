"""Start the tournament app and open it in the browser."""

import socket
import threading
import webbrowser

import uvicorn

PORT = 8765
URL = f"http://127.0.0.1:{PORT}"

if __name__ == "__main__":
    with socket.socket() as probe:
        running = probe.connect_ex(("127.0.0.1", PORT)) == 0

    if running:
        print(f"The app is already running at {URL}")
        webbrowser.open(URL)
    else:
        threading.Timer(1.5, webbrowser.open, [URL]).start()
        print(f"Running at {URL} - close this window to stop.")
        uvicorn.run("app.main:app", host="127.0.0.1", port=PORT, log_level="warning")
