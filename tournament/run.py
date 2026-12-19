"""Build the interface if needed, start the app and open it in the browser."""

import os
import shutil
import socket
import subprocess
import threading
import webbrowser
from pathlib import Path

import uvicorn

PORT = int(os.environ.get("CSUKA_PORT", 8765))
URL = f"http://127.0.0.1:{PORT}"

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
BUILT = HERE / "web" / "dist" / "index.html"

# the interface is made from these (the site's styles and pictures included)
SOURCES = [
    HERE / "web" / "src",
    HERE / "web" / "astro.config.mjs",
    ROOT / "src" / "styles",
    ROOT / "src" / "components",
    ROOT / "src" / "assets" / "players" / "avatar",
    ROOT / "src" / "assets" / "favicon.png",
]


def outdated():
    if not BUILT.exists():
        return True
    newest = max(
        path.stat().st_mtime
        for source in SOURCES
        for path in [source, *source.rglob("*")]
    )
    return newest > BUILT.stat().st_mtime


def build_interface():
    npm = shutil.which("npm")
    if npm is None:
        if BUILT.exists():
            print("Node.js not found; using the interface built earlier.")
            return
        raise SystemExit("Install Node.js 22.12 or newer (https://nodejs.org).")

    environment = {**os.environ, "ASTRO_TELEMETRY_DISABLED": "1"}
    if not (ROOT / "node_modules" / "astro").exists():
        print("Installing the website packages (first start only)...")
        subprocess.run([npm, "ci"], cwd=ROOT, env=environment, check=True)

    print("Building the interface...")
    subprocess.run(
        [npm, "run", "build:tournament"],
        cwd=ROOT, env=environment, check=True,
    )


if __name__ == "__main__":
    with socket.socket() as probe:
        running = probe.connect_ex(("127.0.0.1", PORT)) == 0

    if outdated():
        build_interface()

    if running:
        print(f"The app is already running at {URL}")
        webbrowser.open(URL)
    else:
        threading.Timer(1.5, webbrowser.open, [URL]).start()
        print(f"Running at {URL} - close this window to stop.")
        uvicorn.run("app.main:app", host="127.0.0.1", port=PORT, log_level="warning")
