#!/usr/bin/env python3
"""Spend-free OpenAI-compatible model for rig homes: every chat completion answers "done".

A user message ending in ``[[user-terminal: <command>]]`` is answered instead with one ``terminal`` call
on the user's computer (``device: "user"``), so a scenario can drive a remote agent's reach for the
Desktop's computer; the turn's next request (the tool result) gets "done". A user message containing
``[[stream: N]]`` is answered with N lines streamed a few per second, for mid-reply scroll scenarios.

Usage: fake_provider.py <port> <requests.jsonl>. Streams when asked to; logs each request's
path, message count and last role so a scenario can assert a turn reached the model.
"""

import json
import re
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PORT = int(sys.argv[1])
LOG = sys.argv[2]
MODEL = "fake-model"
USER_TERMINAL = re.compile(r"\[\[user-terminal: (.+?)\]\]\s*$", re.DOTALL)
STREAM = re.compile(r"\[\[stream: (\d+)\]\]")


def _text(message: dict) -> str:
    content = message.get("content")
    if isinstance(content, list):
        return "".join(part.get("text", "") for part in content if isinstance(part, dict))
    return content if isinstance(content, str) else ""


def _tool_call(msgs: list) -> dict | None:
    """The scripted ``terminal(device="user")`` call the last user message asks for, if any."""
    match = USER_TERMINAL.search(_text(msgs[-1])) if msgs[-1].get("role") == "user" else None
    if not match:
        return None
    args = json.dumps({"command": match.group(1).strip(), "device": "user"})
    return {"id": f"call_{int(time.time() * 1000)}", "type": "function",
            "function": {"name": "terminal", "arguments": args}}


class Handler(BaseHTTPRequestHandler):
    def _send(self, ctype: str, body: bytes) -> None:
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        self._send("application/json", json.dumps({"object": "list", "data": [{"id": MODEL, "object": "model"}]}).encode())

    def do_POST(self) -> None:
        raw = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        req = json.loads(raw or b"{}")
        msgs = req.get("messages") or [{}]
        with open(LOG, "a", encoding="utf-8") as log:
            log.write(json.dumps({"t": time.time(), "path": self.path, "messages": len(msgs),
                                  "last_role": msgs[-1].get("role")}) + "\n")
        usage = {"prompt_tokens": 10, "completion_tokens": 1, "total_tokens": 11}
        call = _tool_call(msgs)
        if call is not None:
            return self._tool_reply(req, call, usage)
        lines = STREAM.search(_text(msgs[-1])) if msgs[-1].get("role") == "user" else None
        if lines and req.get("stream"):
            return self._slow_stream(int(lines.group(1)), usage)
        if req.get("stream"):
            base = {"id": "x", "object": "chat.completion.chunk", "created": 0, "model": MODEL}
            chunks = [dict(base, choices=[{"index": 0, "delta": {"role": "assistant", "content": "done"}, "finish_reason": None}]),
                      dict(base, choices=[{"index": 0, "delta": {}, "finish_reason": "stop"}], usage=usage)]
            body = "".join(f"data: {json.dumps(c)}\n\n" for c in chunks) + "data: [DONE]\n\n"
            return self._send("text/event-stream", body.encode())
        reply = {"id": "x", "object": "chat.completion", "created": 0, "model": MODEL, "usage": usage,
                 "choices": [{"index": 0, "message": {"role": "assistant", "content": "done"}, "finish_reason": "stop"}]}
        return self._send("application/json", json.dumps(reply).encode())

    def _tool_reply(self, req: dict, call: dict, usage: dict) -> None:
        if req.get("stream"):
            base = {"id": "x", "object": "chat.completion.chunk", "created": 0, "model": MODEL}
            delta = {"role": "assistant", "content": None, "tool_calls": [{"index": 0, **call}]}
            chunks = [dict(base, choices=[{"index": 0, "delta": delta, "finish_reason": None}]),
                      dict(base, choices=[{"index": 0, "delta": {}, "finish_reason": "tool_calls"}], usage=usage)]
            body = "".join(f"data: {json.dumps(c)}\n\n" for c in chunks) + "data: [DONE]\n\n"
            return self._send("text/event-stream", body.encode())
        message = {"role": "assistant", "content": None, "tool_calls": [call]}
        reply = {"id": "x", "object": "chat.completion", "created": 0, "model": MODEL, "usage": usage,
                 "choices": [{"index": 0, "message": message, "finish_reason": "tool_calls"}]}
        return self._send("application/json", json.dumps(reply).encode())

    def _slow_stream(self, count: int, usage: dict) -> None:
        """Stream ``count`` numbered lines, a few per second, so a scenario can act mid-reply."""
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Connection", "close")
        self.end_headers()
        base = {"id": "x", "object": "chat.completion.chunk", "created": 0, "model": MODEL}
        for index in range(count):
            text = f"Line {index + 1} of the long reply.\n\n"
            delta = {"role": "assistant", "content": text} if index == 0 else {"content": text}
            chunk = dict(base, choices=[{"index": 0, "delta": delta, "finish_reason": None}])
            self.wfile.write(f"data: {json.dumps(chunk)}\n\n".encode())
            self.wfile.flush()
            time.sleep(0.25)
        done = dict(base, choices=[{"index": 0, "delta": {}, "finish_reason": "stop"}], usage=usage)
        self.wfile.write(f"data: {json.dumps(done)}\n\ndata: [DONE]\n\n".encode())
        self.wfile.flush()
        self.close_connection = True

    def log_message(self, format, *args) -> None:
        pass


ThreadingHTTPServer(("127.0.0.1", PORT), Handler).serve_forever()
