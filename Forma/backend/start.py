"""PID 1 forwards termination and fails the container if any required child exits."""

import os
import signal
import subprocess
import sys
import time

service = os.environ["SERVICE"]
commands = [
    ["nginx", "-c", "/app/nginx.conf", "-g", "daemon off;"],
    [
        sys.executable,
        "-m",
        "uvicorn",
        service + ".api:app",
        "--host",
        "127.0.0.1",
        "--port",
        "8000",
        "--no-access-log",
    ],
]
if service != "provider":
    commands.append([sys.executable, "-m", "shared.worker"])
children = []
stopping = False


def stop(signum, frame):
    global stopping
    stopping = True


signal.signal(signal.SIGTERM, stop)
signal.signal(signal.SIGINT, stop)
try:
    for command in commands:
        children.append(subprocess.Popen(command))
    while not stopping and all(child.poll() is None for child in children):
        time.sleep(0.25)
finally:
    for child in children:
        if child.poll() is None:
            child.terminate()
    for child in children:
        try:
            child.wait(timeout=6)
        except subprocess.TimeoutExpired:
            child.kill()
            child.wait()
sys.exit(0 if stopping else 1)
