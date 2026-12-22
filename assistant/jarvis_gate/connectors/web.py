"""Web search and page reading. Can't reach the owner's own network, only the public internet."""

from __future__ import annotations

import http.client
import ipaddress
import json
import re
import socket
import ssl
import time
from html.parser import HTMLParser
from urllib.parse import urlencode, urljoin, urlsplit

MAX_BYTES = 3_000_000
MAX_CHARS = 60_000
AGENT = "Mozilla/5.0 (compatible; PersonalAssistant/1.0)"


class _Text(HTMLParser):
    SKIP = {"script", "style", "noscript", "svg", "template"}
    BREAK = {"p", "div", "br", "li", "tr", "h1", "h2", "h3", "h4", "section", "article"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out: list[str] = []
        self._skipping = 0

    def handle_starttag(self, tag, attrs):
        self._skipping += tag in self.SKIP
        if tag in self.BREAK:
            self.out.append("\n")

    def handle_endtag(self, tag):
        if tag in self.SKIP and self._skipping:
            self._skipping -= 1

    def handle_data(self, data):
        if not self._skipping:
            self.out.append(data)


def html_to_text(html: str) -> str:
    parser = _Text()
    parser.feed(html)
    text = re.sub(r"[ \t\r\f\v]+", " ", "".join(parser.out))
    return re.sub(r"\s*\n\s*", "\n", text).strip()


def public_address(host: str, port: int) -> str:
    """Resolve once and return the address to connect to, so it can't change after the check."""
    for *_, address in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM):
        if not ipaddress.ip_address(address[0].split("%")[0]).is_global:
            raise ValueError("that address is on a private network")
    return address[0]


class Web:
    def __init__(self, config, store):
        self._cfg, self._store = config, store
        self._resolve = public_address

    def _get(self, url: str, headers: dict | None = None, redirects: int = 5) -> tuple[str, str]:
        parts = urlsplit(url)
        if parts.scheme not in ("http", "https") or not parts.hostname or parts.username:
            raise ValueError("only ordinary http(s) addresses")
        secure = parts.scheme == "https"
        port = parts.port or (443 if secure else 80)
        sock = socket.create_connection((self._resolve(parts.hostname, port), port), timeout=20)
        if secure:
            sock = ssl.create_default_context().wrap_socket(sock, server_hostname=parts.hostname)
        connection = http.client.HTTPConnection(parts.hostname, port, timeout=20)
        connection.sock = sock
        try:
            target = (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
            connection.request("GET", target, headers={"User-Agent": AGENT, "Accept": "text/html,application/json,text/plain", **(headers or {})})
            response = connection.getresponse()
            if response.status in (301, 302, 303, 307, 308) and response.getheader("Location"):
                if not redirects:
                    raise ValueError("too many redirects")
                return self._get(urljoin(url, response.getheader("Location")), None, redirects - 1)
            if response.status >= 400:
                raise RuntimeError(f"the site answered {response.status}")
            kind = response.getheader("Content-Type", "")
            if not re.match(r"(text/|application/(json|xml|xhtml))", kind):
                raise ValueError(f"not a readable page ({kind or 'unknown type'})")
            body = response.read(MAX_BYTES).decode(response.headers.get_content_charset() or "utf-8", "replace")
            return body, kind
        finally:
            connection.close()

    def fetch(self, url: str) -> str:
        body, kind = self._get(url)
        text = html_to_text(body) if "html" in kind else body
        return text[:MAX_CHARS] + (f"\n… cut, {len(text):,} characters in total" if len(text) > MAX_CHARS else "")

    def search(self, query: str) -> list[dict]:
        if not self._cfg.brave_api_key:
            raise RuntimeError("web search needs a Brave Search API key in gate.toml under [web]")
        address = "https://api.search.brave.com/res/v1/web/search?" + urlencode({"q": query, "count": 10})
        body, _ = self._get(address, {"X-Subscription-Token": self._cfg.brave_api_key}, redirects=0)
        found = json.loads(body).get("web", {}).get("results", [])
        for item in found:  # these may now be opened without asking
            self._store.run("INSERT OR REPLACE INTO urls(url,ts) VALUES(?,?)", item["url"], time.time())
        return [{"title": r["title"], "url": r["url"], "summary": html_to_text(r.get("description", ""))} for r in found]
