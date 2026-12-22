"""Stand-ins for the Claude API and Ollama that check what we send and replay scripted answers."""

import http.server
import json
import threading


class FakeServer:
    def __init__(self, reply):
        self.requests, outer = [], self

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                outer.requests.append({"path": self.path, "headers": dict(self.headers), "body": body})
                kind, data = reply(len(outer.requests) - 1, body)
                self.send_response(200)
                self.send_header("Content-Type", kind)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
            log_message = lambda *a: None
        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"


def claude(script):
    """script: list of (stop_reason, [content blocks]) or a function of the request body."""
    def reply(index, body):
        check_history(body["messages"])
        stop, blocks = script(body) if callable(script) else script[index]
        events = [{"type": "message_start", "message": {"id": f"msg_{index}", "type": "message", "role": "assistant", "model": body["model"], "content": [],
                                                       "stop_reason": None, "stop_sequence": None, "usage": {"input_tokens": 1, "output_tokens": 1}}}]
        for i, block in enumerate(blocks):
            start = {**block, "text": ""} if block["type"] == "text" else {**block, "input": {}} if block["type"] == "tool_use" else block
            events.append({"type": "content_block_start", "index": i, "content_block": start})
            if block["type"] == "text":
                events.append({"type": "content_block_delta", "index": i, "delta": {"type": "text_delta", "text": block["text"]}})
            if block["type"] == "tool_use":
                events.append({"type": "content_block_delta", "index": i, "delta": {"type": "input_json_delta", "partial_json": json.dumps(block["input"])}})
            events.append({"type": "content_block_stop", "index": i})
        events += [{"type": "message_delta", "delta": {"stop_reason": stop, "stop_sequence": None}, "usage": {"output_tokens": 5}}, {"type": "message_stop"}]
        return "text/event-stream", "".join(f"event: {e['type']}\ndata: {json.dumps(e)}\n\n" for e in events).encode()
    return FakeServer(reply)


def check_history(messages):
    """The API's own rule: every tool call is answered in the very next message, and nothing else is."""
    waiting = set()
    for message in messages:
        blocks = message["content"] if isinstance(message["content"], list) else []
        answers = {b["tool_use_id"] for b in blocks if b["type"] == "tool_result"}
        assert answers == waiting, f"tool calls {waiting} got answers {answers}"
        waiting = {b["id"] for b in blocks if b["type"] == "tool_use"}
    assert not waiting


def ollama(script):
    def reply(index, body):
        message = script(body) if callable(script) else script[index]
        return "application/json", json.dumps({"message": {"role": "assistant", "content": "", **message}, "done": True}).encode()
    return FakeServer(reply)


def text(value):
    return {"type": "text", "text": value}


def use(name, args, id="toolu_1", **extra):
    return {"type": "tool_use", "id": id, "name": name, "input": args, **extra}
