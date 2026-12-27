"""설치판 실행기: 화면 서버를 숨은 프로세스로 켜고 전용 창에 띄운다 (Windows 전용).

  launch.py                  창을 연다. 이미 켜져 있으면 그 창을 앞으로 가져온다
  launch.py --quit           켜져 있는 프로그램을 끝낸다 (설치·제거 프로그램용)
  launch.py --server P PID   화면 서버. 창 프로세스(PID)가 끝나면 함께 끝난다
"""
from __future__ import annotations

import ctypes
import os
import signal
import socket
import subprocess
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
PID_FILE = HOME / "running.txt"
TITLE = "myStock 국내주식 스크리너"
MUTEX = "Local\\myStock-window"
WEBVIEW2_PAGE = "https://developer.microsoft.com/microsoft-edge/webview2/"
ENGINE_TIMEOUT = 45  # 초
START_TIMEOUT = 120  # 초. 설치 직후에는 백신 검사로 느릴 수 있다

ERROR_ALREADY_EXISTS = 183
SYNCHRONIZE = 0x00100000
INFINITE = 0xFFFFFFFF
MB_YESNO, MB_ICONWARNING, MB_ICONINFO, MB_DEFBUTTON2 = 0x4, 0x30, 0x40, 0x100
IDYES = 6

PAGE = """<!doctype html><meta charset="utf-8"><style>
body{{margin:0;height:100vh;display:flex;flex-direction:column;align-items:center;
justify-content:center;font-family:'Malgun Gothic',sans-serif;color:#31333f;background:#fff}}
h1{{font-size:22px;margin:0 0 10px}}p{{margin:0;color:#6b6e7b;font-size:14px}}
</style><h1>{title}</h1><p>{text}</p>"""


def win32():
    """핸들이 잘리지 않도록 64비트 형식을 지정한 Win32 함수들."""
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    u = ctypes.WinDLL("user32", use_last_error=True)
    ptr, dword, wstr = ctypes.c_void_p, ctypes.c_uint32, ctypes.c_wchar_p
    k.CreateMutexW.argtypes, k.CreateMutexW.restype = (ptr, ctypes.c_int, wstr), ptr
    k.OpenMutexW.argtypes, k.OpenMutexW.restype = (dword, ctypes.c_int, wstr), ptr
    k.OpenProcess.argtypes, k.OpenProcess.restype = (dword, ctypes.c_int, dword), ptr
    k.WaitForSingleObject.argtypes = (ptr, dword)
    k.CloseHandle.argtypes = (ptr,)
    u.FindWindowW.argtypes, u.FindWindowW.restype = (wstr, wstr), ptr
    u.IsIconic.argtypes = u.SetForegroundWindow.argtypes = (ptr,)
    u.ShowWindow.argtypes = (ptr, ctypes.c_int)
    u.MessageBoxW.argtypes = (ptr, wstr, wstr, dword)
    return k, u


def message(text: str, flags: int) -> int:
    _, u = win32()
    return u.MessageBoxW(u.FindWindowW(None, TITLE), text, "myStock", flags)


def log_to(name: str) -> None:
    """콘솔 없이 실행되므로 출력을 파일로 남긴다."""
    sys.stdout = sys.stderr = open(HOME / name, "w", encoding="utf-8", buffering=1)


# ---------------------------------------------------------------- 서버 프로세스

def exit_with(pid: int) -> None:
    k, _ = win32()
    handle = k.OpenProcess(SYNCHRONIZE, 0, pid)
    if handle:
        k.WaitForSingleObject(handle, INFINITE)
    os._exit(0)


def serve(port: int, parent: int) -> None:
    log_to("mystock.log")
    threading.Thread(target=exit_with, args=(parent,), daemon=True).start()
    os.environ.setdefault("MYSTOCK_DB", str(HOME / "mystock.duckdb"))
    os.chdir(APP_DIR)
    sys.path.insert(0, str(APP_DIR))
    from streamlit.web import cli

    sys.argv = [
        "streamlit", "run", str(APP_DIR / "app.py"),
        "--server.address=127.0.0.1", f"--server.port={port}", "--server.headless=true",
        "--server.fileWatcherType=none", "--browser.gatherUsageStats=false",
        "--global.developmentMode=false", "--client.toolbarMode=minimal",
    ]
    cli.main()


# ------------------------------------------------------------------ 창 프로세스

def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def healthy(port: int) -> bool:
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(f"http://127.0.0.1:{port}/_stcore/health", timeout=1) as r:
            return r.read().strip() == b"ok"
    except (OSError, ValueError):
        return False


def show_existing() -> None:
    _, u = win32()
    for _ in range(40):  # 방금 켜지는 중이면 창이 생길 때까지 기다린다
        hwnd = u.FindWindowW(None, TITLE)
        if hwnd:
            if u.IsIconic(hwnd):
                u.ShowWindow(hwnd, 9)  # SW_RESTORE
            u.SetForegroundWindow(hwnd)
            return
        time.sleep(0.25)


def quit_running() -> None:
    k, _ = win32()
    handle = k.OpenMutexW(SYNCHRONIZE, 0, MUTEX)
    if not handle:
        return
    k.CloseHandle(handle)
    try:
        os.kill(int(PID_FILE.read_text()), signal.SIGTERM)
    except (OSError, ValueError):
        return
    time.sleep(1.5)  # 서버가 뒤따라 끝나 파일을 놓을 시간


def open_window() -> None:
    log_to("window.log")
    PID_FILE.write_text(str(os.getpid()))
    updating = HOME / "updating"
    updating.unlink(missing_ok=True)  # 지난번에 강제 종료됐다면 남아 있을 수 있다

    import webview
    from webview.guilib import initialize

    if getattr(initialize(), "renderer", "") != "edgechromium":
        message("화면 표시에 필요한 Microsoft Edge WebView2 런타임이 없습니다.\n"
                "확인을 누르면 Microsoft 다운로드 페이지가 열립니다. "
                "설치한 뒤 myStock을 다시 실행해 주세요.", MB_ICONINFO)
        webbrowser.open(WEBVIEW2_PAGE)
        return

    port = free_port()
    server = subprocess.Popen(
        [sys.executable, "-s", "-E", str(Path(__file__).resolve()), "--server", str(port), str(os.getpid())])
    webview.settings["ALLOW_DOWNLOADS"] = True  # CSV 저장
    window = webview.create_window(
        TITLE, html=PAGE.format(title="myStock", text="화면을 준비하고 있습니다..."),
        width=1400, height=900, min_size=(900, 600), text_select=True, zoomable=True)

    def confirm_close() -> bool:
        if not updating.exists():
            return True
        return message("데이터를 받는 중입니다. 지금 끝내시겠습니까?\n"
                       "받은 데이터는 보관되고, 다음 업데이트 때 이어서 받습니다.",
                       MB_YESNO | MB_ICONWARNING | MB_DEFBUTTON2) == IDYES

    def follow_server() -> None:
        deadline = time.monotonic() + START_TIMEOUT
        while server.poll() is None and time.monotonic() < deadline:
            if healthy(port):
                window.load_url(f"http://127.0.0.1:{port}")
                server.wait()
                break
            time.sleep(0.3)
        window.load_html(PAGE.format(
            title="화면을 표시할 수 없습니다",
            text=f"창을 닫고 다시 실행해 주세요. 계속되면 {HOME / 'mystock.log'} 파일을 확인해 주세요."))

    def watch_engine() -> None:
        # 첫 안내 화면조차 뜨지 않으면 WebView2가 고장 난 것이다. 흰 창만 남기지 않는다.
        if not window.events.loaded.wait(ENGINE_TIMEOUT):
            message("화면 엔진(Microsoft Edge WebView2)이 응답하지 않습니다.\n"
                    "WebView2 런타임을 다시 설치한 뒤 실행해 주세요.\n"
                    f"자세한 내용: {HOME / 'window.log'}", MB_ICONWARNING)

    def on_start() -> None:
        for task in (follow_server, watch_engine):
            threading.Thread(target=task, daemon=True).start()

    window.events.closing += confirm_close
    try:
        webview.start(on_start, private_mode=False, storage_path=str(HOME / "webview"),
                      icon=str(APP_DIR / "myStock.ico"))
    finally:
        server.kill()
        updating.unlink(missing_ok=True)
        PID_FILE.unlink(missing_ok=True)


def main() -> None:
    HOME.mkdir(parents=True, exist_ok=True)
    if "--server" in sys.argv:
        i = sys.argv.index("--server")
        serve(int(sys.argv[i + 1]), int(sys.argv[i + 2]))
        return
    if "--quit" in sys.argv:
        quit_running()
        return
    k, _ = win32()
    mutex = k.CreateMutexW(None, 0, MUTEX)  # 프로세스가 끝날 때까지 쥐고 있는다
    if mutex and ctypes.get_last_error() == ERROR_ALREADY_EXISTS:
        show_existing()
        return
    open_window()


if __name__ == "__main__":
    try:
        main()
    except Exception:
        if sys.stderr:
            traceback.print_exc()
        sys.exit(1)
    # 창 라이브러리의 남은 스레드가 종료를 붙잡지 않게 한다
    if sys.stderr:
        sys.stderr.flush()
    os._exit(0)
