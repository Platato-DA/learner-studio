"""Loopback-only OpenAI protocol double; fixed text, no inference or AI model."""

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import time


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_args):
        pass

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))))
        text = "本地测试替身：此回复仅验证保存、刷新和取消流程，不是 AI 教学结果。"
        if "[SLOW]" in json.dumps(body):
            time.sleep(15)
        if "[FAIL]" in json.dumps(body):
            self.send_response(503)
            self.end_headers()
            self.wfile.write(b'{"error":{"message":"G1 controlled failure"}}')
            return
        self.send_response(200)
        self.send_header(
            "Content-Type", "text/event-stream" if body.get("stream") else "application/json"
        )
        self.end_headers()
        if body.get("stream"):
            for content in (text[:15], text[15:]):
                chunk = {
                    "id": "g1-double",
                    "object": "chat.completion.chunk",
                    "model": "g1-local-test-double",
                    "choices": [{"index": 0, "delta": {"content": content}, "finish_reason": None}],
                }
                self.wfile.write(
                    ("data: " + json.dumps(chunk, ensure_ascii=False) + "\n\n").encode()
                )
                self.wfile.flush()
            chunk = {
                "id": "g1-double",
                "object": "chat.completion.chunk",
                "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
            }
            self.wfile.write(("data: " + json.dumps(chunk) + "\n\ndata: [DONE]\n\n").encode())
        else:
            self.wfile.write(
                json.dumps(
                    {
                        "id": "g1-double",
                        "model": "g1-local-test-double",
                        "object": "chat.completion",
                        "choices": [
                            {
                                "index": 0,
                                "message": {"role": "assistant", "content": text},
                                "finish_reason": "stop",
                            }
                        ],
                        "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
                    },
                    ensure_ascii=False,
                ).encode()
            )


ThreadingHTTPServer(("127.0.0.1", 8020), Handler).serve_forever()
