#!/usr/bin/env python3
"""stream-tap.py [--port 9932] [--upstream 127.0.0.1:9931] [--dir /tmp/stream-tap]: a pass-through between dsh and
the model server that keeps what the model is thinking while it thinks, and can make it act on it.

Why (S48, 12-01): dsh writes an answer down only when the answer ends. A nudge kills the session mid-answer, so the
thinking that answer held (one ticket's part a: ~11k-20k tokens at each nudge) was thrown away, and the resumed session
planned again from nothing. Josh: save the intermediate output and force it to write right there.

What it does, per builder session (a session is known by its work folder, `/runs/<key>/work`, which dsh puts in
every request):
  1. Every streamed answer is passed on unchanged, and its thinking is appended to <dir>/<key>/reasoning.txt as it
     arrives. <dir>/<key>/state says "streaming", then "done" when the answer ended or "cut" when the client went.
  2. agent-dsh.sh, nudging a session whose answer was cut, writes <dir>/<key>/prefill.json: {"reasoning": the cut
     thinking, "content": a line that commits to acting}. The session's next request then gets one more message:
     the model's own answer, begun with that thinking already closed (</think>) and that line, and vLLM is asked to
     continue it (continue_final_message). Its next tokens come after the thinking, so they are the action.
  3. The reply to that request is given the thinking and the line back at its start, as if the model had written
     them in this answer, so dsh keeps them in the conversation from then on.
Without a prefill.json every byte goes through untouched. Started by session-up.sh only when LAB_STREAM_TAP=1.
"""
import argparse
import http.client
import json
import os
import re
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

WORK_KEY = re.compile(r"/runs/([A-Za-z0-9._-]+)/work\b")
HOP = {"connection", "keep-alive", "transfer-encoding", "content-length", "host"}
seen = {"field": "reasoning"}           # the name the server gives thinking in a streamed delta, once one is seen


def key_of(body: bytes):
    match = WORK_KEY.search(body.decode("utf-8", errors="replace"))
    return match.group(1) if match else None


def take_prefill(folder: str):
    """The prefill waiting for this session, once: it is renamed as it is taken."""
    path = os.path.join(folder, "prefill.json")
    try:
        taken = f"{path}.used-{int(time.time())}"
        os.rename(path, taken)
        with open(taken) as file:
            return json.load(file)
    except (OSError, ValueError):
        return None


def with_prefill(request: dict, prefill: dict) -> dict:
    """The request with the model's own answer begun: the cut thinking, closed, then the line that commits to acting.
    The assistant message's thinking goes under the same name the client uses for earlier answers."""
    earlier = [m for m in request.get("messages", []) if m.get("role") == "assistant"]
    name = next((n for m in earlier for n in ("reasoning_content", "reasoning") if m.get(n)), "reasoning_content")
    answer = {"role": "assistant", "content": prefill["content"], name: prefill["reasoning"]}
    if name != "reasoning_content":
        answer["reasoning_content"] = prefill["reasoning"]   # the chat template reads this name
    return dict(request, messages=request.get("messages", []) + [answer],
                continue_final_message=True, add_generation_prompt=False)


def chunk_like(first: dict, delta: dict) -> bytes:
    chunk = {k: first.get(k) for k in ("id", "object", "created", "model")}
    chunk["choices"] = [{"index": 0, "delta": delta, "logprobs": None, "finish_reason": None}]
    return b"data: " + json.dumps(chunk).encode() + b"\n\n"


class Tap(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    upstream = ("127.0.0.1", 9931)
    root = "/tmp/stream-tap"

    def log_message(self, *args):
        pass

    def do_GET(self):
        self.forward(b"")

    def do_POST(self):
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        self.forward(body)

    def forward(self, body: bytes):
        key = key_of(body) if self.path.endswith("/chat/completions") else None
        folder, prefill, streaming = None, None, False
        if key:
            folder = os.path.join(self.root, key)
            os.makedirs(folder, exist_ok=True)
            os.chmod(folder, 0o777)             # the tap runs as root; the builder writes prefill.json here
            try:
                request = json.loads(body)
                streaming = bool(request.get("stream"))
                prefill = take_prefill(folder) if streaming else None
                if prefill:
                    body = json.dumps(with_prefill(request, prefill)).encode()
                    self.note(folder, "prefilled", f"{len(prefill['reasoning'])} chars of thinking")
            except ValueError:
                pass
        headers = {k: v for k, v in self.headers.items() if k.lower() not in HOP}
        headers["Content-Length"] = str(len(body))
        upstream = http.client.HTTPConnection(*self.upstream, timeout=3600)
        try:
            upstream.request(self.command, self.path, body=body or None, headers=headers)
            reply = upstream.getresponse()
        except OSError as error:
            self.send_error(502, f"stream-tap: upstream: {error}")
            return
        try:
            if streaming and folder and reply.status == 200:
                self.stream(reply, folder, prefill)
            else:
                self.copy(reply)
        finally:
            upstream.close()

    def copy(self, reply):
        data = reply.read()
        self.send_response(reply.status)
        for k, v in reply.getheaders():
            if k.lower() not in HOP:
                self.send_header(k, v)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def stream(self, reply, folder: str, prefill):
        self.send_response(reply.status)
        for k, v in reply.getheaders():
            if k.lower() not in HOP:
                self.send_header(k, v)
        self.send_header("Transfer-Encoding", "chunked")
        self.end_headers()
        self.set_state(folder, "streaming")
        thinking = open(os.path.join(folder, "reasoning.txt"), "w")
        owed, first = prefill, None         # the prefilled thinking and line, sent once, after the first event ends
        try:
            while True:
                line = reply.readline()
                if not line:
                    break
                self.send_chunk(line)
                text = line.strip()
                if not text and owed and first:     # a blank line ends an event: the two go in between events
                    self.send_chunk(chunk_like(first, {seen["field"]: owed["reasoning"]}))
                    self.send_chunk(chunk_like(first, {"content": owed["content"]}))
                    owed = None
                if not text.startswith(b"data:") or text == b"data: [DONE]":
                    continue
                try:
                    event = json.loads(text[5:])
                except ValueError:
                    continue
                first = first or event
                for choice in event.get("choices") or []:
                    delta = choice.get("delta") or {}
                    for name in ("reasoning", "reasoning_content"):
                        if delta.get(name):
                            seen["field"] = name
                            thinking.write(delta[name])
                            thinking.flush()
            self.send_chunk(b"")
            self.set_state(folder, "done")
        except (BrokenPipeError, ConnectionResetError):
            self.set_state(folder, "cut")      # the client went: dsh was interrupted mid-answer
        finally:
            thinking.close()

    def send_chunk(self, data: bytes):
        self.wfile.write(f"{len(data):x}\r\n".encode() + data + b"\r\n")
        self.wfile.flush()

    @staticmethod
    def set_state(folder: str, state: str):
        with open(os.path.join(folder, "state"), "w") as file:
            file.write(state)

    @staticmethod
    def note(folder: str, what: str, detail: str):
        with open(os.path.join(folder, "tap.log"), "a") as file:
            file.write(json.dumps({"at": time.time(), "what": what, "detail": detail}) + "\n")


def main(argv) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=9932)
    ap.add_argument("--upstream", default="127.0.0.1:9931")
    ap.add_argument("--dir", default="/tmp/stream-tap")
    a = ap.parse_args(argv[1:])
    host, port = a.upstream.rsplit(":", 1)
    Tap.upstream, Tap.root = (host, int(port)), a.dir
    os.makedirs(a.dir, exist_ok=True)
    os.chmod(a.dir, 0o1777)
    server = ThreadingHTTPServer(("127.0.0.1", a.port), Tap)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    print(f"stream-tap on 127.0.0.1:{a.port} -> {a.upstream}, sessions in {a.dir}", flush=True)
    threading.Event().wait()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
