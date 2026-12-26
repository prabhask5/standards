#!/usr/bin/env python3
"""Starts Claude Code, Codex and OpenCode, each for real, in a repository of the standard, with the kit put there by
`standards agents setup` and a model that is a stand-in here: what the model is sent has to have the lines
`standards hello` says, once. And in a folder that is none of the standard's, nothing of them.

    start.py <folder with node_modules/.bin>     (`claude`, `codex`, `opencode`: those that are there)

Nobody is signed in anywhere, and nothing leaves this machine but what the agents look up themselves."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SAID = "This repository's tests and CI are standards'"


def events(*all_: tuple[str, dict]) -> bytes:
    return b"".join(f"event: {name}\ndata: {json.dumps(data)}\n\n".encode() if name else f"data: {json.dumps(data) if data else '[DONE]'}\n\n".encode() for name, data in all_)


def anthropic() -> bytes:
    message = {"id": "m", "type": "message", "role": "assistant", "model": "stand-in", "content": [], "stop_reason": None, "stop_sequence": None, "usage": {"input_tokens": 1, "output_tokens": 1}}
    return events(("message_start", {"type": "message_start", "message": message}),
                  ("content_block_start", {"type": "content_block_start", "index": 0, "content_block": {"type": "text", "text": ""}}),
                  ("content_block_delta", {"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": "Hello."}}),
                  ("content_block_stop", {"type": "content_block_stop", "index": 0}),
                  ("message_delta", {"type": "message_delta", "delta": {"stop_reason": "end_turn", "stop_sequence": None}, "usage": {"output_tokens": 1}}),
                  ("message_stop", {"type": "message_stop"}))


def responses() -> bytes:
    item = {"type": "message", "id": "i", "role": "assistant", "status": "completed", "content": [{"type": "output_text", "text": "Hello.", "annotations": []}]}
    done = {"id": "r", "object": "response", "status": "completed", "output": [item], "usage": {"input_tokens": 1, "output_tokens": 1, "total_tokens": 2}}
    return events(("response.created", {"type": "response.created", "response": {"id": "r", "status": "in_progress", "output": []}}),
                  ("response.output_item.done", {"type": "response.output_item.done", "output_index": 0, "item": item}),
                  ("response.completed", {"type": "response.completed", "response": done}))


def chat() -> bytes:
    one = lambda delta, why=None: ("", {"id": "c", "object": "chat.completion.chunk", "created": 1, "model": "stand-in", "choices": [{"index": 0, "delta": delta, "finish_reason": why}]})
    return events(one({"role": "assistant", "content": "Hello."}), one({}, "stop"), ("", {}))


class Model(BaseHTTPRequestHandler):
    asked: list[str] = []

    def log_message(self, *_a):
        pass

    def do_GET(self):  # noqa: N802
        self._send(b'{"data": [], "object": "list", "models": []}', "application/json")

    def do_POST(self):  # noqa: N802
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0)).decode("utf-8", "replace")
        path = self.path.partition("?")[0]
        for end, answer in (("/messages", anthropic), ("/responses", responses), ("/chat/completions", chat)):
            if path.endswith(end):
                self.asked.append(body)
                self._send(answer(), "text/event-stream")
                return
        self._send(b"{}", "application/json")

    def _send(self, data: bytes, kind: str) -> None:
        self.send_response(200)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


def commands(at: str, bin_: Path) -> dict[str, tuple[list[str], dict[str, str]]]:
    """How each is asked one thing without a person, with the stand-in for its model."""
    provider = {"$schema": "https://opencode.ai/config.json", "model": "here/stand-in", "small_model": "here/stand-in", "autoupdate": False, "share": "disabled",
                "provider": {"here": {"npm": "@ai-sdk/openai-compatible", "name": "Here", "options": {"baseURL": f"{at}/v1", "apiKey": "FAKE"}, "models": {"stand-in": {"name": "Stand-in"}}}}}
    codex = ('model = "stand-in"\nmodel_provider = "here"\n[model_providers.here]\nname = "Here"\n'
             f'base_url = "{at}/v1"\nwire_api = "responses"\nenv_key = "HERE_KEY"\nrequires_openai_auth = false\nsupports_websockets = false\n')
    return {
        "claude": ([str(bin_ / "claude"), "-p", "Hi", "--model", "claude-sonnet-4-5"], {"ANTHROPIC_BASE_URL": at, "ANTHROPIC_API_KEY": "FAKE", "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1"}),
        "codex": ([str(bin_ / "codex"), "exec", "--skip-git-repo-check", "--dangerously-bypass-hook-trust", "Hi"], {"HERE_KEY": "FAKE", "CONFIG.TOML": codex}),
        "opencode": ([str(bin_ / "opencode"), "run", "Hi"], {"OPENCODE_CONFIG_CONTENT": json.dumps(provider)}),
    }


def main() -> int:
    bin_ = Path(sys.argv[1]).resolve() / "node_modules/.bin"
    server = ThreadingHTTPServer(("127.0.0.1", 0), Model)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    at, bad = f"http://127.0.0.1:{server.server_port}", 0
    with tempfile.TemporaryDirectory() as d:
        home, ours, other = Path(d) / "home", Path(d) / "atlas", Path(d) / "other"
        for folder in (home / ".claude", home / ".codex", home / ".config/opencode", ours / "tests", other):
            folder.mkdir(parents=True)
        (ours / "tests/ci.toml").write_text("version = 2\n")
        for folder in (ours, other):
            subprocess.run(["git", "init", "-q", str(folder)], check=True)
        clean = {k: v for k, v in os.environ.items() if not k.startswith(("CLAUDE", "ANTHROPIC", "OPENAI", "CODEX", "OPENCODE", "XDG_"))}
        env = {**clean, "HOME": str(home), "NO_PROXY": "127.0.0.1,localhost", "no_proxy": "127.0.0.1,localhost"}
        subprocess.run([sys.executable, str(ROOT / "ci/standards.py"), "agents", "setup", "--home", str(home)], cwd=other, env=env, check=True, stdout=subprocess.DEVNULL)
        for name, (command, more) in commands(at, bin_).items():
            if not Path(command[0]).exists() and not shutil.which(name):
                print(f"- {name} is not here")
                bad += 1
                continue
            command[0] = command[0] if Path(command[0]).exists() else str(shutil.which(name))
            if "CONFIG.TOML" in more:
                (home / ".codex/config.toml").write_text(more.pop("CONFIG.TOML"))
            for folder, times in ((ours, 1), (other, 0)):
                Model.asked = []
                try:
                    done = subprocess.run(command, cwd=folder, env={**env, **more, "PWD": str(folder)}, capture_output=True, text=True, timeout=120, stdin=subprocess.DEVNULL)
                    out = done.stdout + done.stderr
                except subprocess.TimeoutExpired as e:
                    out = f"it did not end in {e.timeout:.0f} s: {e.stdout!r} {e.stderr!r}"
                main_ = max(Model.asked, key=len, default="")  # (a small one asks for a title)
                got = main_.count(SAID)
                good = bool(main_) and got == times
                bad += not good
                where = "a repository of the standard" if times else "another folder"
                print(f"{'✓' if good else '✗'} {name} in {where}: the model was told {got} times" + ("" if good else f"; {len(Model.asked)} requests\n{out[-3000:]}"))
    server.shutdown()
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
