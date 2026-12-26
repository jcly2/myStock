"""설치판 실행기: 화면 서버를 켜고 브라우저를 연다."""
from __future__ import annotations

import os
import signal
import socket
import sys
import threading
import time
import traceback
import urllib.request
import webbrowser
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent
HOME = Path(os.environ.get("MYSTOCK_HOME")
            or Path(os.environ.get("LOCALAPPDATA", Path.home())) / "myStock")
STATE_FILE = HOME / "running.txt"  # 포트와 프로세스 번호


def healthy(port: int) -> bool:
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(f"http://127.0.0.1:{port}/_stcore/health", timeout=1) as r:
            return r.read().strip() == b"ok"
    except (OSError, ValueError):
        return False


def running() -> tuple[int, int] | None:
    """이미 켜진 인스턴스의 (포트, 프로세스 번호)."""
    try:
        port, pid = map(int, STATE_FILE.read_text().split())
    except (OSError, ValueError):
        return None
    return (port, pid) if healthy(port) else None


def quit_running() -> None:
    """설치·제거 프로그램이 파일을 바꾸기 전에 부른다."""
    state = running()
    if state:
        os.kill(state[1], signal.SIGTERM)
        time.sleep(1.5)
    STATE_FILE.unlink(missing_ok=True)


def free_port() -> int:
    for port in range(8610, 8640):
        with socket.socket() as s:
            try:
                s.bind(("127.0.0.1", port))
                return port
            except OSError:
                continue
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def open_browser(port: int) -> None:
    if not os.environ.get("MYSTOCK_NO_BROWSER"):
        webbrowser.open(f"http://127.0.0.1:{port}")


def wait_and_open(port: int) -> None:
    for _ in range(240):
        if healthy(port):
            STATE_FILE.write_text(f"{port} {os.getpid()}")
            open_browser(port)
            return
        time.sleep(0.5)


def main() -> None:
    HOME.mkdir(parents=True, exist_ok=True)
    if "--quit" in sys.argv:
        quit_running()
        return
    state = running()
    if state:  # 이미 켜져 있으면 브라우저만 다시 연다
        open_browser(state[0])
        return
    # 콘솔 없이 실행되므로 출력을 파일로 남긴다.
    log = open(HOME / "mystock.log", "w", encoding="utf-8", buffering=1)
    sys.stdout = sys.stderr = log
    try:
        os.environ.setdefault("MYSTOCK_DB", str(HOME / "mystock.duckdb"))
        os.environ["MYSTOCK_DESKTOP"] = "1"
        os.chdir(APP_DIR)
        sys.path.insert(0, str(APP_DIR))
        port = free_port()
        threading.Thread(target=wait_and_open, args=(port,), daemon=True).start()
        from streamlit.web import cli

        sys.argv = [
            "streamlit", "run", str(APP_DIR / "app.py"),
            "--server.address=127.0.0.1", f"--server.port={port}", "--server.headless=true",
            "--server.fileWatcherType=none", "--browser.gatherUsageStats=false",
            "--global.developmentMode=false", "--client.toolbarMode=minimal",
        ]
        cli.main()
    except Exception:
        traceback.print_exc()
        raise


if __name__ == "__main__":
    main()
