"""pod/stream-tap.py, run as the pod runs it, between a client and a made-up model server that streams.

    pass-through   with nothing to hand back, the client gets every byte the server sent, and the server gets the
                   request as the client sent it
    keeping        the thinking of each streamed answer is kept per builder session, and an answer the client walked
                   away from is marked "cut"
    handing back   with a prefill.json waiting, the next request ends with the model's own answer begun (the cut
                   thinking, closed, and a line), vLLM is asked to continue it, and the reply carries both back
"""
import http.client
import json
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from tests.support import HARNESS

KEY = "t-1-d1-a"
BODY = {"model": "qwen3.8-27b", "stream": True,
        "messages": [{"role": "system", "content": f"You work in /home/builder/runs/{KEY}/work/first-repo."},
                     {"role": "user", "content": "do the task"},
                     {"role": "assistant", "content": "", "reasoning_content": "earlier thinking"},
                     {"role": "user", "content": "go on"}]}


def chunk(delta) -> bytes:
    event = {"id": "c1", "object": "chat.completion.chunk", "created": 1, "model": "qwen3.8-27b",
             "choices": [{"index": 0, "delta": delta, "logprobs": None, "finish_reason": None}]}
    return b"data: " + json.dumps(event).encode() + b"\n\n"


ANSWER = [chunk({"role": "assistant", "content": ""}), chunk({"reasoning": "First I read "}),
          chunk({"reasoning": "seat_pool.py."}), chunk({"content": "<tool_call>edit</tool_call>"}), b"data: [DONE]\n\n"]


class Server(BaseHTTPRequestHandler):
    """Streams ANSWER, or with `slow` set keeps thinking a word every 50 ms until the client goes."""
    protocol_version = "HTTP/1.0"
    bodies, slow = [], False

    def log_message(self, *args):
        pass

    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Length", "2")
        self.end_headers()
        self.wfile.write(b"ok")

    def do_POST(self):
        Server.bodies.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        if not Server.slow:
            for line in ANSWER:
                self.wfile.write(line)
            return
        self.wfile.write(ANSWER[0])
        try:
            for i in range(400):
                self.wfile.write(chunk({"reasoning": f"step{i} "}))
                self.wfile.flush()
                time.sleep(0.05)
        except OSError:
            pass


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class TheStreamTap(unittest.TestCase):
    def setUp(self):
        Server.bodies, Server.slow = [], False
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Server)
        self.server.daemon_threads = True
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.shutdown)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir, self.port = Path(tmp.name) / "tap", free_port()
        self.tap = subprocess.Popen([sys.executable, str(HARNESS / "pod" / "stream-tap.py"), "--port", str(self.port),
                                     "--upstream", f"127.0.0.1:{self.server.server_address[1]}",
                                     "--dir", str(self.dir)], stdout=subprocess.PIPE, text=True)
        self.addCleanup(self.tap.kill)
        self.tap.stdout.readline()                      # "stream-tap on ...": it is listening

    def post(self, body=BODY):
        client = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        client.request("POST", "/v1/chat/completions", body=json.dumps(body),
                       headers={"Content-Type": "application/json"})
        try:
            return client.getresponse().read()
        finally:
            client.close()

    def session(self, name):
        return (self.dir / KEY / name).read_text()

    def test_with_nothing_to_hand_back_every_byte_goes_through_both_ways(self):
        self.assertEqual(self.post(), b"".join(ANSWER))
        self.assertEqual(Server.bodies, [BODY])
        client = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        client.request("GET", "/health")
        self.assertEqual(client.getresponse().read(), b"ok")
        client.close()

    def test_the_thinking_of_each_answer_is_kept_per_session(self):
        self.post()
        self.assertEqual((self.session("reasoning.txt"), self.session("state")), ("First I read seat_pool.py.", "done"))

    def test_a_request_that_names_no_work_folder_is_only_passed_on(self):
        anonymous = dict(BODY, messages=[{"role": "user", "content": "hello"}])
        self.assertEqual(self.post(anonymous), b"".join(ANSWER))
        self.assertEqual(Server.bodies, [anonymous])
        self.assertFalse(self.dir.exists() and any(self.dir.iterdir()))

    def test_an_answer_the_client_walks_away_from_is_kept_and_marked_cut(self):
        Server.slow = True
        sock = socket.create_connection(("127.0.0.1", self.port))
        raw = json.dumps(BODY).encode()
        sock.sendall(b"POST /v1/chat/completions HTTP/1.1\r\nHost: x\r\nContent-Type: application/json\r\n"
                     + f"Content-Length: {len(raw)}\r\n\r\n".encode() + raw)
        got = b""
        while got.count(b"step") < 5:
            got += sock.recv(4096)
        sock.close()                                    # dsh killed by a nudge
        for _ in range(100):
            if (self.dir / KEY / "state").exists() and self.session("state") == "cut":
                break
            time.sleep(0.05)
        self.assertEqual(self.session("state"), "cut")
        self.assertTrue(self.session("reasoning.txt").startswith("step0 step1 step2 step3 step4 "))

    def test_a_waiting_prefill_begins_the_next_answer_with_the_thinking_closed(self):
        (self.dir / KEY).mkdir(parents=True)
        prefill = {"reasoning": "So the edit goes in seat_pool.py", "content": "I have planned enough."}
        (self.dir / KEY / "prefill.json").write_text(json.dumps(prefill))
        got = self.post()

        sent = Server.bodies[0]
        self.assertEqual(sent["messages"][:-1], BODY["messages"])
        self.assertEqual(sent["messages"][-1], {"role": "assistant", "content": "I have planned enough.",
                                                "reasoning_content": "So the edit goes in seat_pool.py"})
        self.assertEqual((sent["continue_final_message"], sent["add_generation_prompt"]), (True, False))

        events = [json.loads(line[6:]) for line in got.decode().split("\n\n") if line.startswith("data: {")]
        deltas = [e["choices"][0]["delta"] for e in events]
        self.assertEqual(deltas[:3], [{"role": "assistant", "content": ""},
                                      {"reasoning": "So the edit goes in seat_pool.py"},
                                      {"content": "I have planned enough."}])
        self.assertEqual(deltas[3:], [{"reasoning": "First I read "}, {"reasoning": "seat_pool.py."},
                                      {"content": "<tool_call>edit</tool_call>"}])
        self.assertFalse((self.dir / KEY / "prefill.json").exists(), "a prefill is used once")
        self.assertEqual(self.post(), b"".join(ANSWER))
        self.assertNotIn("continue_final_message", Server.bodies[1])


if __name__ == "__main__":
    unittest.main()
