"""A model service on a loopback port for the tests of the cut probe and the cache flush: /models always answers, and the
chat route, /flush_cache, /metrics and /server_info answer as the test sets them. No model runs.

For a model agent on the chat route: with reply, the chat route answers the last message of every request with reply(text);
with context, /models lists that context length and /tokenize counts the words of the messages; with ids, every answer carries
an id of its own; with fail_requests, the first that many chat requests are answered 503 and take no reply, so the retry of the
client sends them again; and with answered, every answered chat request calls answered(id) after its id is drawn, so a test can
write one made-up export line of the engine per answer. ``answers`` keeps the ids in the order of the answers and ``failed``
counts the requests failed."""
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


class FakeService:
    def __init__(self, generates=True, flush_status=200, metrics="sglang:num_running_reqs 0.0\nsglang:num_queue_reqs 0.0\n", server_info=None,
                 reply=None, context=None, ids=False, fail_requests=0, answered=None):
        self.generates, self.flush_status, self.metrics, self.server_info = generates, flush_status, metrics, server_info
        self.reply, self.context, self.ids, self.fail_requests, self.answered = reply, context, ids, fail_requests, answered
        self.answers, self.failed = [], 0
        self._lock = threading.Lock()
        self.paths = []
        self.authorization = None  # the Authorization header of the last request
        service = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def _send(self, status, body, kind="application/json"):
                data = body.encode() if isinstance(body, str) else json.dumps(body).encode()
                self.send_response(status)
                self.send_header("Content-Type", kind)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self):
                service.paths.append(("GET", self.path))
                service.authorization = self.headers.get("Authorization")
                if self.path.endswith("/models"):
                    card = {"id": "stand-in", **({} if service.context is None else {"object": "model", "max_model_len": service.context})}
                    self._send(200, {"data": [card]})
                elif self.path == "/metrics":
                    self._send(200, service.metrics, "text/plain")
                elif self.path == "/server_info" and service.server_info is not None:
                    self._send(200, service.server_info)
                else:
                    self._send(404, {})

            def do_POST(self):
                service.paths.append(("POST", self.path))
                length = int(self.headers.get("Content-Length") or 0)
                raw = self.rfile.read(length)
                if self.path.rstrip("/").endswith("/tokenize") and service.context is not None:
                    body = json.loads(raw or b"{}")
                    text = " ".join(str(m.get("content", "")) for m in body.get("messages", [])) or str(body.get("prompt", ""))
                    self._send(200, {"count": len(text.split())})
                elif self.path.endswith("/chat/completions"):
                    if service.generates and service.reply is not None:
                        answer = service.answer(json.loads(raw or b"{}"))
                        if answer is None:
                            self._send(503, {"error": "the service fails this request first"})
                        else:
                            self._send(200, answer)
                    elif service.generates:
                        self._send(200, {"choices": [{"message": {"content": "o"}}], "usage": {"completion_tokens": 1}})
                    else:  # a front end that takes the request and generates nothing
                        self._send(503, {"error": "engine not ready"})
                elif self.path.startswith("/flush_cache"):
                    self._send(service.flush_status, "Cache flushed.\n" if service.flush_status == 200 else "Timed out waiting for idle state.",
                               "text/plain")
                else:
                    self._send(404, {})

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    def answer(self, body):
        """The answer of one chat request under reply, None for a request that the service fails first."""
        with self._lock:
            if self.failed < self.fail_requests:
                self.failed += 1
                return None
            ident = f"fake-{len(self.answers)}" if self.ids else None
            self.answers.append(ident)
            if self.answered is not None:
                self.answered(ident)
        content = self.reply(body["messages"][-1]["content"])
        return {**({} if ident is None else {"id": ident}), "object": "chat.completion", "model": body.get("model"),
                "choices": [{"index": 0, "finish_reason": "stop", "message": {"role": "assistant", "content": content}}],
                "usage": {"prompt_tokens": 11, "completion_tokens": 7, "total_tokens": 18}}

    @property
    def base_url(self):
        return f"http://127.0.0.1:{self.server.server_address[1]}/v1"

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *exc):
        self.server.shutdown()
        self.server.server_close()
