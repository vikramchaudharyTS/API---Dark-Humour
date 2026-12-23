"""Stand-ins for the Claude API and the local model that check what we send and replay scripted answers."""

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
                self.send_response(kind if isinstance(kind, int) else 200)
                kind = "application/json" if isinstance(kind, int) else kind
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


def local(script):
    """A local "chat completions" server that streams. script: list of messages, or a function of the request body.
    Each message is {"content": "..."} and/or {"tool_calls": [{"function": {"name": ..., "arguments": {...} or "..."}}]}."""
    def reply(index, body):
        message = script(body) if callable(script) else script[index]
        if isinstance(message, tuple):  # (500, "what went wrong")
            return message[0], json.dumps({"error": {"message": message[1]}}).encode()
        deltas = []
        if message.get("content"):
            deltas.append({"content": message["content"]})
        for i, call in enumerate(message.get("tool_calls") or []):
            fn = call["function"]
            args = fn["arguments"]
            deltas.append({"tool_calls": [{"index": i, "id": call.get("id", f"call_{i}"), "type": "function",
                                           "function": {"name": fn["name"], "arguments": args if isinstance(args, str) else json.dumps(args)}}]})
        chunks = [{"choices": [{"index": 0, "delta": d}]} for d in deltas] + [{"choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}]}]
        data = "".join(f"data: {json.dumps(c)}\n\n" for c in chunks).encode() + b"data: [DONE]\n\n"
        return "text/event-stream", data
    return FakeServer(reply)


def text(value):
    return {"type": "text", "text": value}


def use(name, args, id="toolu_1", **extra):
    return {"type": "tool_use", "id": id, "name": name, "input": args, **extra}


def pdf(text: str) -> bytes:
    """A small real PDF."""
    stream = f"BT /F1 24 Tf 40 100 Td ({text}) Tj ET".encode()
    parts = [b"<</Type/Catalog/Pages 2 0 R>>", b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
             b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 500 200]/Contents 4 0 R/Resources<</Font<</F1 5 0 R>>>>>>",
             b"<</Length %d>>stream\n%s\nendstream" % (len(stream), stream), b"<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>"]
    out, places = b"%PDF-1.4\n", []
    for number, part in enumerate(parts, 1):
        places.append(len(out))
        out += b"%d 0 obj%s endobj\n" % (number, part)
    start = len(out)
    return out + b"xref\n0 6\n0000000000 65535 f \n" + b"".join(b"%010d 00000 n \n" % p for p in places) + b"trailer<</Size 6/Root 1 0 R>>\nstartxref\n%d\n%%%%EOF" % start
