#!/usr/bin/env python3
"""A stand-in for devbox's `qa machine`: calls out for the next command, runs it, sends what it said, and ends
when there is none. It keeps what docs/machines.md asks of the real one: the key and the address from the
environment, the file it touches while there is work, nothing of the session on its own output."""

import json
import os
import subprocess
import sys
import urllib.request

ADDRESS, KEY, ALIVE = os.environ["QA_ADDRESS"], os.environ["QA_KEY"], os.environ["QA_ALIVE"]


def ask(path: str, body: dict) -> dict:
    req = urllib.request.Request(f"{ADDRESS}{path}", data=json.dumps(body).encode(), method="POST", headers={"Authorization": f"Bearer {KEY}"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read() or b"{}")


def main() -> int:
    assert sys.argv[1:] == ["machine"], sys.argv
    env = {k: v for k, v in os.environ.items() if k != "QA_KEY"}
    while not (job := ask("/next", {})).get("end"):
        os.utime(ALIVE)
        done = subprocess.run(["bash", "-c", job["command"]], cwd=os.environ["QA_FOLDER"], env=env, capture_output=True, text=True, errors="replace")
        os.utime(ALIVE)
        ask("/output", {"id": job["id"], "code": done.returncode, "output": done.stdout + done.stderr})
    return 0


if __name__ == "__main__":
    sys.exit(main())
