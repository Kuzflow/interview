#!/usr/bin/env python3
import os
import signal
import socket
import subprocess
import time
import webbrowser
from pathlib import Path
from urllib.request import ProxyHandler, build_opener

ROOT = Path(__file__).resolve().parent
PYTHON = ROOT / "backend/.venv/bin/python"
HOME = "http://127.0.0.1:4317/"
HTTP = build_opener(ProxyHandler({}))
processes = []


def launch(command, folder):
    child = subprocess.Popen(command, cwd=ROOT / folder, shell=isinstance(command, str),
                             start_new_session=True)
    processes.append(child)
    return child


def wait_for(url, seconds):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if any(process.poll() is not None for process in processes):
            raise RuntimeError("服务启动失败，请检查上方错误")
        try:
            with HTTP.open(url, timeout=2) as response:
                if response.status == 200:
                    return
        except OSError:
            time.sleep(0.4)
    raise RuntimeError("服务启动超时")


def stop(signum, frame):
    raise KeyboardInterrupt


def main():
    os.environ["PATH"] = "/opt/homebrew/bin:/usr/local/bin:" + os.environ.get("PATH", "")
    if not PYTHON.exists():
        raise RuntimeError("未找到后端 Python 环境")
    for port in (8817, 4317):
        with socket.socket() as probe:
            if probe.connect_ex(("127.0.0.1", port)) == 0:
                raise RuntimeError(f"端口 {port} 已占用")
    launch([str(PYTHON), "main.py"], "backend")
    wait_for("http://127.0.0.1:8817/api/documents", 180)
    launch("npm run build && npm run start", "frontend")
    wait_for(HOME + "api/documents", 300)
    print("拾页", HOME, flush=True)
    webbrowser.open(HOME)
    while all(process.poll() is None for process in processes):
        time.sleep(1)


if __name__ == "__main__":
    signal.signal(signal.SIGHUP, stop)
    signal.signal(signal.SIGTERM, stop)
    try:
        main()
    except KeyboardInterrupt:
        pass
    except (OSError, RuntimeError) as error:
        raise SystemExit(str(error))
    finally:
        for process in reversed(processes):
            if process.poll() is None:
                try:
                    os.killpg(process.pid, signal.SIGTERM)
                except ProcessLookupError:
                    pass
