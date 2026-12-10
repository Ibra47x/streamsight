"""StreamSight desktop launcher: starts the engine and opens the UI in its own app window.

StreamSight.exe              -> local only (this PC)
StreamSight.exe --network    -> also reachable from phones / other PCs on the LAN
"""
import os
import socket
import subprocess
import sys
import threading
import time
import webbrowser

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from config import DATA_DIR, INSTALLED  # noqa: E402

os.makedirs(DATA_DIR, exist_ok=True)
if INSTALLED or sys.stdout is None:
    # windowed build has no console: keep a log for troubleshooting
    _log = open(os.path.join(DATA_DIR, "streamsight.log"), "a", encoding="utf-8", buffering=1)
    sys.stdout = sys.stderr = _log
    print(f"\n==== StreamSight start {time.strftime('%Y-%m-%d %H:%M:%S')} ====", flush=True)

PORT = 8080


def port_in_use(port):
    with socket.socket() as s:
        s.settimeout(0.3)
        return s.connect_ex(("127.0.0.1", port)) == 0


def find_edge():
    for base in (os.environ.get("ProgramFiles(x86)"), os.environ.get("ProgramFiles"),
                 os.environ.get("LOCALAPPDATA")):
        if base:
            p = os.path.join(base, "Microsoft", "Edge", "Application", "msedge.exe")
            if os.path.exists(p):
                return p
    return None


def open_window(url, wait):
    """Open a chromeless app window. Returns when the window is closed (if wait)."""
    edge = find_edge()
    if not edge:
        webbrowser.open(url)
        return False
    profile = os.path.join(DATA_DIR, "window")
    args = [edge, f"--app={url}", f"--user-data-dir={profile}", "--no-first-run",
            "--no-default-browser-check", "--disable-features=Translate", "--window-size=1500,950",
            "--autoplay-policy=no-user-gesture-required"]
    p = subprocess.Popen(args)
    if wait:
        p.wait()
        # Edge may hand the window to an existing process of the same profile; wait for it too
        time.sleep(1.0)
        while _profile_running(profile):
            time.sleep(1.0)
    return True


def _profile_running(profile):
    lock = os.path.join(profile, "lockfile")
    if not os.path.exists(lock):
        return False
    try:
        os.remove(lock)  # fails while Edge holds it open
        return False
    except OSError:
        return True


def main():
    network = "--network" in sys.argv
    url = f"http://127.0.0.1:{PORT}/"
    if port_in_use(PORT):
        # already running: just show another window
        open_window(url, wait=False)
        return
    import uvicorn

    import server
    if "--autostart" in sys.argv:
        threading.Timer(1.0, lambda: server.hub.command("start", {})).start()
    cfg = uvicorn.Config(server.app, host="0.0.0.0" if network else "127.0.0.1", port=PORT,
                         log_level="warning", log_config=None)
    srv = uvicorn.Server(cfg)
    t = threading.Thread(target=srv.run, daemon=True)
    t.start()
    for _ in range(100):
        if port_in_use(PORT):
            break
        time.sleep(0.1)
    print(f"Serving {url} (network={network})", flush=True)
    windowed = False if "--headless" in sys.argv else open_window(url, wait=True)
    if not windowed:
        # no Edge: keep serving until the process is ended
        t.join()
    srv.should_exit = True
    try:
        server.hub.recorder.stop()
        server.hub.ingest.stop()
    except Exception:
        pass
    t.join(timeout=5)
    os._exit(0)


if __name__ == "__main__":
    main()
