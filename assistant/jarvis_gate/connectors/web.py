"""Web search, weather and page reading. Can't reach the owner's own network, only the public internet.

Search works without an account: it asks several public search engines and feeds at once and
combines what comes back, because each of them refuses now and then. With a Brave Search key in
gate.toml, the official Brave API is used first.
"""

from __future__ import annotations

import http.client
import ipaddress
import json
import re
import socket
import ssl
import time
import xml.etree.ElementTree as ElementTree
from concurrent.futures import ThreadPoolExecutor, as_completed, wait
from html.parser import HTMLParser
from urllib.parse import parse_qs, quote, quote_plus, urlencode, urljoin, urlsplit

MAX_BYTES = 3_000_000
MAX_CHARS = 60_000
AGENT = "Mozilla/5.0 (compatible; PersonalAssistant/1.0)"


class _Text(HTMLParser):
    SKIP = {"script", "style", "noscript", "svg", "template", "nav", "footer", "aside", "form", "button", "select", "iframe"}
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


def public_addresses(host: str, port: int) -> list[str]:
    """Resolve once and return the addresses to connect to, so they can't change after the check. The older
    kind (IPv4) comes first, because many homes can't reach the newer kind."""
    found = list(dict.fromkeys(address[0] for *_, address in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)))
    if not all(ipaddress.ip_address(address.split("%")[0]).is_global for address in found):
        raise ValueError("that address is on a private network")
    return sorted(found, key=lambda address: ":" in address)


class Web:
    def __init__(self, config, store):
        self._cfg, self._store = config, store
        self._resolve = public_addresses

    def _connect(self, host: str, port: int, timeout: float) -> socket.socket:
        *others, last = self._resolve(host, port)[:4]
        for address in others:
            try:
                return socket.create_connection((address, port), timeout=min(timeout, 5))
            except OSError:
                pass
        return socket.create_connection((last, port), timeout=timeout)

    def _get(self, url: str, headers: dict | None = None, redirects: int = 5, timeout: float = 20) -> tuple[str, str]:
        parts = urlsplit(url)
        if parts.scheme not in ("http", "https") or not parts.hostname or parts.username:
            raise ValueError("only ordinary http(s) addresses")
        secure = parts.scheme == "https"
        port = parts.port or (443 if secure else 80)
        sock = self._connect(parts.hostname, port, timeout)
        if secure:
            sock = ssl.create_default_context().wrap_socket(sock, server_hostname=parts.hostname)
        connection = http.client.HTTPConnection(parts.hostname, port, timeout=timeout)
        connection.sock = sock
        try:
            target = (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
            connection.request("GET", target, headers={"User-Agent": AGENT, "Accept": "text/html,application/json,text/plain", **(headers or {})})
            response = connection.getresponse()
            if response.status in (301, 302, 303, 307, 308) and response.getheader("Location"):
                if not redirects:
                    raise ValueError("too many redirects")
                return self._get(urljoin(url, response.getheader("Location")), None, redirects - 1, timeout)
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

    def search(self, query: str, news: bool = False) -> dict:
        problems, found = [], []
        if self._cfg.brave_api_key:
            try:
                found = self._brave(query, news)
            except Exception as err:
                problems.append(f"Brave: {type(err).__name__}: {err}"[:200])
        aside = ThreadPoolExecutor(1)
        page = None if news else aside.submit(self._encyclopedia, query)  # for facts, better than whatever is popular this week
        for pause in (0, 1.5):
            if not found:
                time.sleep(pause)
                found = self._everywhere(query, news, problems)
        try:
            if about := page and page.result(3):
                found = [about, *(item for item in found if item["url"] != about["url"])]
        except Exception as err:
            problems.append(f"Wikipedia: {type(err).__name__}: {err}"[:200])
        aside.shutdown(wait=False, cancel_futures=True)
        if not found:
            raise RuntimeError("the search engines didn't answer. " + "; ".join(problems) if problems else "nothing was found")
        for item in filter(lambda item: item["url"], found):  # these may now be opened without asking
            self._store.run("INSERT OR REPLACE INTO urls(url,ts) VALUES(?,?)", item["url"], time.time())
        self._read_along(query, [item for item in found[:5] if item["url"]][:3])
        return {"today": time.strftime("%A %d %B %Y"), "results": found}

    def _brave(self, query: str, news: bool) -> list[dict]:
        kind = "news" if news else "web"
        address = f"https://api.search.brave.com/res/v1/{kind}/search?" + urlencode({"q": query, "count": 8})
        data = json.loads(self._get(address, {"X-Subscription-Token": self._cfg.brave_api_key}, 0)[0])
        return [_result(r["title"], r["url"], r.get("description", ""), r.get("age", "")) for r in (data if news else data.get("web", {})).get("results", [])]

    def _everywhere(self, query: str, news: bool, problems: list[str]) -> list[dict]:
        """Ask all free sources at the same time. Two that answer are enough."""
        q, wanted = quote_plus(query), key_words(query)
        fitting = lambda found: [item for item in found if 2 * sum(w in f"{item['title']} {item['summary']}".casefold() for w in wanted) >= len(wanted)]
        google_news = lambda: self._feed(f"https://news.google.com/rss/search?hl=en-US&gl=US&ceid=US:en&q={q}+when:30d")
        sources = {
            "Bing News": lambda: self._feed(f"https://www.bing.com/news/search?format=rss&q={q}"),
            "Google News": google_news,
            "others": lambda: self._engines(query, True),
        } if news else {
            "Bing": lambda: fitting(self._feed(f"https://www.bing.com/search?format=rss&q={q}")),  # it likes to pick one word and forget the rest
            "Yahoo": lambda: self._engines(query, False, "yahoo"),
            "others": lambda: self._engines(query, False, "brave,duckduckgo,startpage,mojeek"),
        }
        pool, answers = ThreadPoolExecutor(len(sources)), []
        asked = {pool.submit(ask): name for name, ask in sources.items()}
        try:
            for done in as_completed(asked, timeout=9):
                try:
                    answers += [found] if (found := done.result()) else []
                except Exception as err:
                    problems.append(f"{asked[done]}: {type(err).__name__}: {err}"[:200])
                if len(answers) == 2:
                    break
        except TimeoutError:
            problems.append("some took too long")
        pool.shutdown(wait=False, cancel_futures=True)
        for name, ask in {} if news or answers else {"Wikipedia": lambda: self._wikipedia(query), "Google News": lambda: fitting(google_news())}.items():
            try:
                answers += [found] if (found := ask()) else []
            except Exception as err:
                problems.append(f"{name}: {type(err).__name__}: {err}"[:200])
        return combine(query, answers)

    def _encyclopedia(self, query: str) -> dict | None:
        """The start of the Wikipedia page about exactly this, if there is one."""
        said = re.findall(r"\w+", query)
        topic = [w for w in said if w.casefold() not in SMALL_WORDS | NOT_THE_TOPIC]
        if not topic:
            return None
        address = "https://en.wikipedia.org/w/api.php?" + urlencode({"action": "query", "format": "json", "generator": "search", "gsrlimit": 3, "gsrsearch": " ".join(topic),
                                                                     "prop": "extracts", "exintro": 1, "explaintext": 1, "exlimit": 3, "exchars": 1200})
        pages = sorted(json.loads(self._get(address, None, 3, 6)[0]).get("query", {}).get("pages", {}).values(), key=lambda p: p.get("index", 9))
        words = {w.casefold() for w in said}
        for page in pages:
            name = re.sub(r"\s*\(.*?\)", "", page["title"])
            if page.get("extract") and {w.casefold() for w in re.findall(r"\w+", name)} <= words:
                return {"title": f"{page['title']} - Wikipedia", "url": "https://en.wikipedia.org/wiki/" + quote(page["title"].replace(" ", "_")), "summary": page["extract"]}
        return None

    def _wikipedia(self, query: str) -> list[dict]:
        address = "https://en.wikipedia.org/w/api.php?" + urlencode({"action": "query", "list": "search", "format": "json", "srlimit": 5, "srsearch": " ".join(key_words(query))})
        return [_result(r["title"], "https://en.wikipedia.org/wiki/" + quote(r["title"].replace(" ", "_")), r["snippet"]) for r in json.loads(self._get(address, None, 3, 8)[0])["query"]["search"]]

    def _feed(self, address: str) -> list[dict]:
        text = self._get(address, None, 3, 8)[0]
        if "<!ENTITY" in text:
            raise ValueError("strange feed")
        found = []
        for item in ElementTree.fromstring(text.encode()).iter("item"):
            link = item.findtext("link") or ""
            link = parse_qs(urlsplit(link).query).get("url", [link])[0] if "bing.com/news/apiclick" in link else link
            found.append(_result(item.findtext("title") or "", link, item.findtext("description") or "", item.findtext("pubDate") or ""))
        return found[:15]

    def _engines(self, query: str, news: bool, which: str = "auto") -> list[dict]:
        from ddgs import DDGS

        engine = DDGS(timeout=8)
        if news:
            return [_result(r["title"], r["url"], r.get("body", ""), r.get("date", "")) for r in engine.news(query, max_results=8)]
        return [_result(r["title"], r["href"], r.get("body", "")) for r in engine.text(query, max_results=8, backend=which)]

    def _read_along(self, query: str, items: list[dict]) -> None:
        """Add the most fitting lines of the first pages, so one search is usually enough to answer."""
        def read(item: dict) -> None:
            if lines := best_lines(query, html_to_text(self._get(item["url"], None, 3, 4)[0])):
                item["from_the_page"] = lines

        pool = ThreadPoolExecutor(len(items) or 1)
        wait([pool.submit(read, item) for item in items], timeout=5)
        pool.shutdown(wait=False, cancel_futures=True)

    def weather(self, place: str) -> dict:
        spots = json.loads(self._get("https://geocoding-api.open-meteo.com/v1/search?" + urlencode({"name": place.split(",")[0].strip(), "count": 5}))[0]).get("results")
        if not spots:
            raise ValueError(f"I don't know a place called {place}")
        wanted = {w.casefold() for w in re.findall(r"\w+", place)}
        spot = max(spots, key=lambda s: len(wanted & {w.casefold() for k in ("name", "admin1", "country", "country_code") for w in re.findall(r"\w+", str(s.get(k, "")))}))
        data = json.loads(self._get("https://api.open-meteo.com/v1/forecast?" + urlencode({
            "latitude": spot["latitude"], "longitude": spot["longitude"], "timezone": "auto", "forecast_days": 7,
            "current": "temperature_2m,apparent_temperature,weather_code,wind_speed_10m,relative_humidity_2m",
            "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max,sunrise,sunset"}))[0])
        now, days = data["current"], data["daily"]
        return {
            "place": ", ".join(str(spot[k]) for k in ("name", "admin1", "country") if spot.get(k)),
            "now": {"local_time": now["time"], "sky": SKY.get(now["weather_code"], "unknown"), "temperature_c": now["temperature_2m"], "feels_like_c": now["apparent_temperature"],
                    "wind_kmh": now["wind_speed_10m"], "humidity_percent": now["relative_humidity_2m"]},
            "days": [{"date": days["time"][i], "sky": SKY.get(days["weather_code"][i], "unknown"), "high_c": days["temperature_2m_max"][i], "low_c": days["temperature_2m_min"][i],
                      "chance_of_rain_percent": days["precipitation_probability_max"][i], "sunrise": days["sunrise"][i][-5:], "sunset": days["sunset"][i][-5:]} for i in range(len(days["time"]))],
        }


SKY = {0: "clear", 1: "mostly clear", 2: "partly cloudy", 3: "overcast", 45: "fog", 48: "freezing fog", 51: "light drizzle", 53: "drizzle", 55: "heavy drizzle",
       56: "freezing drizzle", 57: "freezing drizzle", 61: "light rain", 63: "rain", 65: "heavy rain", 66: "freezing rain", 67: "freezing rain", 71: "light snow", 73: "snow",
       75: "heavy snow", 77: "snow grains", 80: "light showers", 81: "showers", 82: "violent showers", 85: "snow showers", 86: "heavy snow showers",
       95: "thunderstorm", 96: "thunderstorm with hail", 99: "thunderstorm with heavy hail"}


def _result(title: str, url: str, summary: str, when: str = "") -> dict:
    url = url if url.startswith(("http://", "https://")) else ""  # some engines only give a link into themselves
    return {"title": html_to_text(title), "url": url, "summary": html_to_text(summary)[:400], **({"when": when} if when else {})}


SMALL_WORDS = set("the and for who what when where why how which was were are is did does has have with from that this about into can you your an of on in at to is it or my me do be".split())


NOT_THE_TOPIC = set("interesting fun random some few facts fact things thing history story stories about company brand founder founded founders origin information info wikipedia tell give latest newest current today now 2024 2025 2026 2027".split())


def key_words(query: str) -> list[str]:
    return [w for w in dict.fromkeys(re.findall(r"\w{2,}", query.casefold())) if w not in SMALL_WORDS]


def combine(query: str, answers: list[list[dict]], limit: int = 8) -> list[dict]:
    """One list, without doubles. What fits the question and what several sources name comes first."""
    wanted = set(key_words(query))
    words = [wanted & set(re.findall(r"\w{2,}", f"{item['title']} {item['summary']}".casefold())) for found in answers for item in found]
    weight = {w: sum(w in some for some in words) for w in wanted}  # a word that most results share is what it is about
    whole, scores, items, words = sum(weight.values()) or 1, {}, {}, iter(words)
    for found in answers:
        for place, item in enumerate(found):
            key = re.sub(r"^https?://(www\.)?|[/#]*$", "", item["url"] or item["title"]).casefold()
            known = items.setdefault(key, item)
            if len(item["summary"]) > len(known["summary"]):
                known["summary"] = item["summary"]
            scores[key] = scores.get(key, 0) + 2 * sum(weight[w] for w in next(words)) / whole + 1 / (place + 2)
    return [items[key] for key in sorted(scores, key=scores.get, reverse=True)[:limit]]


def best_lines(query: str, text: str, limit: int = 700) -> str:
    """The lines that share the most words with the question, in the order of the page."""
    wanted = {w for w in re.findall(r"\w{3,}", query.casefold())}
    lines = [line for line in text.split("\n") if 40 < len(line)]
    scored = sorted(((len(wanted & set(re.findall(r"\w{3,}", line.casefold()))) + bool(re.search(r"\d", line)) * 0.5, -i) for i, line in enumerate(lines)), reverse=True)
    chosen, used = [], 0
    for score, i in scored:
        if score < 1 or used >= limit:
            break
        chosen.append(-i)
        used += len(lines[-i])
    return " … ".join(lines[i][:limit] for i in sorted(chosen))[:limit]
