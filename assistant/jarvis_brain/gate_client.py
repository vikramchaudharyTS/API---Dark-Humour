from __future__ import annotations

from jarvis_common.transport import connect, read_line, write_line


class GateDown(ConnectionError):
    pass


class GateClient:
    """One short connection per call, so slow actions never block other calls."""

    def __init__(self, address: str, token_file: str = ""):
        self._address, self._token_file = address, token_file

    def call(self, method: str, **params):
        try:
            with connect(self._address, self._token_file) as sock, sock.makefile("rwb") as stream:
                write_line(stream, {"method": method, "params": params})
                answer = read_line(stream)
        except OSError as err:
            raise GateDown(f"can't reach the gate: {err}") from err
        if answer is None:
            raise GateDown("the gate closed the connection (is this the user it expects?)")
        if "error" in answer:
            raise RuntimeError(answer["error"])
        return answer["result"]

    def request(self, action: str, args: dict, reason: str = "", wait: float = 90) -> dict:
        return self.call("request", action=action, args=args, reason=reason, wait=wait)
