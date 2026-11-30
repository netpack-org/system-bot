"""Launches the Enquiry Agent API + compact always-on-top floating popup window."""

from __future__ import annotations

import os
import shutil
import subprocess
import threading
import time
import urllib.request
from pathlib import Path

import uvicorn

from enquiry_agent.api.app import create_app
from enquiry_agent.config import get_settings


def _wait_for_server(url: str, timeout: float = 10.0) -> None:
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(f"{url}/api/health", timeout=1.0) as resp:
                if resp.status == 200:
                    return
        except Exception:
            time.sleep(0.15)


def _find_edge_or_chrome() -> str | None:
    candidates = [
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    ]
    for c in candidates:
        if Path(c).exists():
            return c
    return shutil.which("msedge") or shutil.which("chrome") or shutil.which("google-chrome")


def launch_popup() -> None:
    """Start local FastAPI server and open the compact floating popup UI."""
    settings = get_settings()
    url = f"http://{settings.host}:{settings.port}"

    app = create_app(settings)
    config = uvicorn.Config(app, host=settings.host, port=settings.port, log_level="warning")
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    _wait_for_server(url)

    # Prefer pywebview always-on-top native popup if installed
    try:
        import webview  # type: ignore

        webview.create_window(
            "Enquiry Auto-Fill Agent",
            url,
            width=540,
            height=840,
            on_top=True,
            resizable=True,
        )
        webview.start()
        server.should_exit = True
        return
    except ImportError:
        pass

    # Fallback: launch Edge/Chrome in standalone --app popup mode (frameless, no tabs)
    browser_exe = _find_edge_or_chrome()
    if browser_exe:
        profile_dir = Path("./data/popup_window_profile").resolve()
        profile_dir.mkdir(parents=True, exist_ok=True)
        proc = subprocess.Popen(
            [
                browser_exe,
                f"--app={url}",
                f"--user-data-dir={profile_dir}",
                "--window-size=540,840",
                "--window-position=820,40",
            ]
        )
        try:
            proc.wait()
        except KeyboardInterrupt:
            pass
        server.should_exit = True
        return

    # Final fallback: keep server alive and print URL
    print(f"Popup UI ready at {url} (press Ctrl+C to stop)")
    try:
        while thread.is_alive():
            time.sleep(0.5)
    except KeyboardInterrupt:
        server.should_exit = True


if __name__ == "__main__":
    launch_popup()
