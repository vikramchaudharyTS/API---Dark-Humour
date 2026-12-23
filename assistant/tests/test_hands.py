"""Jarvis's hands on a pretend desktop: a browser with a few pages, a chat and a terminal. The real thing is in tests/windows/hands.py."""

import base64
import io
import threading

import pytest
from PIL import Image

from conftest import PIN
from fakes import local as local_model
from jarvis_brain.config import Config
from jarvis_brain.gate_client import GateClient
from jarvis_brain.service import Service
from jarvis_gate import app
from jarvis_gate.connectors import hands as hands_module
from jarvis_gate.connectors.desk import File, Folder, Thing, Window
from jarvis_gate.core import Refused
from jarvis_gate.rpc import Rpc


def thing(kind, words, row, value="", note="", page=True):
    return Thing(kind, words, (100, 100 * row, 300, 100 * row + 40), value, note, page)


PAGES = {
    "https://www.netflix.com": ("Netflix", [thing("heading", "Who's watching?", 1), thing("link", "Family", 2), thing("link", "unofficial Vikram", 3)]),
    "home": ("Home - Netflix", [thing("heading", "Continue Watching", 1), thing("link", "Friends", 2), thing("field", "Search", 3)]),
    "friends": ("Friends - Netflix", [thing("text", "S3:E2", 1), thing("button", "Resume", 2)]),
    "playing": ("Friends - Netflix", [thing("text", "Now playing Friends", 1), thing("button", "Pause", 2)]),
    "https://shop.example/checkout": ("Checkout - Shop", [thing("button", "Continue", 1), thing("button", "Place your order", 2), thing("button", "", 3)]),
    "https://shop.example": ("Shop", [thing("button", "Place your order", 2), thing("button", "Continue shopping", 3), thing("link", "Delete account", 4), thing("link", "Order history", 5)]),
    "https://wallet.example": ("Wallet", [thing("text", "Slide to pay", 1), thing("item", "Old notes.txt", 2), thing("item", "Recycle Bin", 3), thing("item", "Pictures", 4)]),
    "https://chat.example": ("general - Acme - Slack", [thing("field", "Message general", 1), thing("field", "Search", 2)]),
}
LINKS = {"unofficial Vikram": "home", "Friends": "friends", "Resume": "playing"}


class FakeDesk:
    def __init__(self):
        self.tabs_open, self.now, self.did, self.others = ["https://chat.example", "slack.com"], 0, [], []
        PAGES["https://netflix.com"] = PAGES["https://www.netflix.com"]
        PAGES.setdefault("slack.com", ("Slack", [thing("text", "Welcome to Slack", 1)]))
        self.front, self.focus = "chrome", None

    def _title(self, address):
        return PAGES[address][0]

    def windows(self):
        browser = Window(1, self._title(self.tabs_open[self.now]) + " - Google Chrome", "chrome", "Chrome_WidgetWin_1", (0, 0, 1000, 1000))
        every = [browser, *self.others]
        return sorted(every, key=lambda w: w.program != self.front)

    def activate(self, window):
        self.front = window.program

    def arrange(self, window, do, screen=""):
        self.did.append((do, window.title, screen))

    def picture(self, box):
        return Image.new("RGB", (100, 100), "black"), box

    def things(self, window):
        return [Thing(t.kind, t.words, t.box, t.value, t.note, t.page) for t in (PAGES[self.tabs_open[self.now]][1] if window.program == "chrome" else [])]

    def tabs(self, window):
        return [Thing("tab", self._title(a), (100 * n, 0, 100 * n + 90, 20), note="selected" if n == self.now else "") for n, a in enumerate(self.tabs_open)]

    def at(self, x, y):
        return next((t for t in self.things(self.windows()[0]) if t.box[0] <= x <= t.box[2] and t.box[1] <= y <= t.box[3]), None)

    def focused(self):
        return self.focus

    def click(self, x, y, how="left"):
        self.did.append(("click", x, y))
        if y < 30:
            self.now = x // 100
        elif (hit := self.at(x, y)):
            self.focus = hit
            if hit.words in LINKS:
                self.tabs_open[self.now] = LINKS[hit.words]

    def type(self, text):
        self.did.append(("type", text))

    def keys(self, names):
        self.did.append(("keys", "+".join(names)))

    def scroll(self, x, y, direction, amount):
        self.did.append(("scroll", direction))

    def drag(self, start, end):
        self.did.append(("drag", start, end))

    def browse(self, url, browser):
        assert browser in ("", "chrome")
        self.did.append(("browse", url, browser))
        self.tabs_open.append(url)
        self.now, self.front = len(self.tabs_open) - 1, "chrome"
        return "Chrome"


@pytest.fixture
def desk(monkeypatch):
    monkeypatch.setattr(hands_module.Hands, "_settle", lambda self, *a: None)
    real = hands_module.socket.getaddrinfo
    monkeypatch.setattr(hands_module.socket, "getaddrinfo", lambda host, *rest, **more: [] if str(host).startswith("www.") else real(host, *rest, **more))
    return FakeDesk()


@pytest.fixture
def gate(config, desk):
    config.screen_enabled = True
    gate = app.build(config, desk=desk)
    gate.pin.set(PIN)
    return gate


@pytest.fixture
def allowed(gate, ask, settle):
    """The owner allowed PC control for an hour."""
    waiting = ask("pc.look")
    gate.decide(waiting, True, "dashboard", PIN, grant_minutes=60)
    settle(waiting)
    return lambda action, **args: gate.request(action, args, wait=0)


def test_the_first_time_he_asks_and_then_not_for_an_hour(gate, ask, settle, desk):
    waiting = ask("pc.open", what="Netflix", browser="chrome")
    assert desk.did == []
    gate.decide(waiting, True, "dashboard", PIN, grant_minutes=60)
    outcome = settle(waiting)
    assert outcome["status"] == "done" and "unofficial Vikram" in outcome["output"]["text"] and desk.did == [("browse", "https://www.netflix.com", "chrome")]
    for target, then in (("unofficial Vikram", "Continue Watching"), ("Friends", "Resume"), ("Resume", "Now playing Friends")):
        outcome = gate.request("pc.click", {"target": target}, wait=0)
        assert outcome["status"] == "done" and then in outcome["output"]["text"]


def test_he_goes_to_the_slack_that_is_already_open(allowed, desk):
    desk.now = 1
    outcome = allowed("pc.open", what="Slack", browser="chrome")
    assert "already open" in outcome["output"]["note"] and "Message general" in outcome["output"]["text"] and desk.now == 0
    assert not [d for d in desk.did if d[0] == "browse"] and len(desk.tabs_open) == 2
    assert "Slack" in outcome["output"]["note"].split("Other tabs")[1]
    for address in ("slack.com", "https://app.slack.com"):
        assert "already open" in allowed("pc.open", what=address)["output"]["note"]


@pytest.mark.parametrize("page,action,args", [
    ("https://shop.example", "pc.click", {"target": "Place your order"}), ("https://shop.example", "pc.click", {"target": "200,220", "what": "continue"}),
    ("https://shop.example", "pc.click", {"target": "Delete account"}), ("https://shop.example/checkout", "pc.click", {"target": "Continue"}),
    ("https://wallet.example", "pc.drag", {"start": "Slide to pay", "end": "Pictures"}), ("https://wallet.example", "pc.drag", {"start": "Old notes.txt", "end": "Recycle Bin"}),
    ("https://chat.example", "pc.type", {"text": "hi all", "into": "Message general", "enter": True}), ("https://chat.example", "pc.type", {"text": "hi\n", "into": "Message general"}),
    ("https://shop.example", "pc.key", {"keys": "delete"}),
])
def test_what_matters_asks_every_time(gate, allowed, settle, desk, page, action, args):
    desk.tabs_open.append(page)
    desk.now = 2
    for _ in range(2):  # also the second time, whatever was allowed
        before = list(desk.did)
        outcome = allowed(action, **args)
        assert outcome["status"] == "pending" and desk.did == before
        waiting = next(p for p in gate.pending() if p["id"] == outcome["id"])
        assert "every time" in str(waiting)
        with pytest.raises(Refused):
            gate.decide(outcome["id"], True, "dashboard", PIN, grant_minutes=60)
        gate.decide(outcome["id"], True, "dashboard", PIN)
        assert settle(outcome["id"])["status"] == "done" and len(desk.did) > len(before)


@pytest.mark.parametrize("page,action,args", [
    ("https://wallet.example", "pc.drag", {"start": "Old notes.txt", "end": "Pictures"}), ("https://shop.example", "pc.click", {"target": "Continue shopping"}), ("https://shop.example", "pc.click", {"target": "Order history"}), ("https://chat.example", "pc.type", {"text": "invoices", "into": "Search", "enter": True}),
    ("https://chat.example", "pc.type", {"text": "a draft", "into": "Message general"}), ("https://shop.example", "pc.key", {"keys": "f5"}), ("https://shop.example", "pc.scroll", {}), ("https://shop.example", "pc.window", {"title": "Shop", "do": "maximize"}),
])
def test_what_does_not_matter_just_happens(allowed, desk, page, action, args):
    desk.tabs_open.append(page)
    desk.now = 2
    assert allowed(action, **args)["status"] == "done"


def test_typing_in_a_command_window_asks(allowed, desk):
    desk.others.append(Window(2, "Windows PowerShell", "powershell", "ConsoleWindowClass", (0, 0, 500, 500)))
    desk.front = "powershell"
    assert allowed("pc.type", text="del C:\\stuff", enter=True)["status"] == "pending"


def test_after_the_pin_he_goes_back_to_the_right_window(gate, allowed, settle, desk):
    desk.tabs_open.append("https://shop.example")
    desk.now = 2
    waiting = allowed("pc.click", target="Place your order")["id"]
    desk.others.append(Window(3, "Jarvis", "jarvis", "x", (0, 0, 500, 500)))
    desk.front = "jarvis"  # the owner typed the PIN there
    gate.decide(waiting, True, "dashboard", PIN)
    assert settle(waiting)["status"] == "done" and desk.front == "chrome" and ("click", 200, 220) in desk.did


def test_a_thing_that_isnt_there_says_what_is(allowed):
    outcome = allowed("pc.click", target="Settings")
    assert outcome["status"] == "failed" and "Message general" in outcome["error"]


def test_nothing_about_the_screen_leaks_before_permission(gate):
    outcome = gate.request("pc.click", {"target": "Settings"}, wait=0)
    assert "Message general" not in str(outcome) and "Slack" not in str(outcome)


def test_stop_everything_stops_the_hands(gate, allowed, desk):
    gate.stop("dashboard")
    assert allowed("pc.click", target="Search")["status"] == "denied" and not desk.did


DAY = 86400.0
FILES = [File("chart 10.png", 5 * DAY, 9 * DAY, 3000, False), File("chart 9.png", 9 * DAY, 5 * DAY, 9_000_000, False), File("Old stuff", 7 * DAY, 1 * DAY, 0, True), File("this nasdaq.png", 8 * DAY, 8 * DAY, 200, False)]


@pytest.mark.parametrize("order,sort,first", [
    ("prop:-System.DateModified;", "", ["chart 9.png", "this nasdaq.png", "Old stuff", "chart 10.png"]), ("prop:System.ItemNameDisplay;", "", ["Old stuff", "chart 9.png", "chart 10.png", "this nasdaq.png"]),
    ("prop:System.ItemNameDisplay;", "newest", ["chart 9.png", "this nasdaq.png", "Old stuff", "chart 10.png"]), ("prop:-System.DateModified;", "largest", ["chart 9.png", "chart 10.png", "this nasdaq.png", "Old stuff"]),
])
def test_he_reads_the_open_folder_in_the_order_you_see(allowed, desk, order, sort, first):
    desk.folders = lambda: [Folder(9, "C:\\Users\\me\\Downloads", "Downloads", order, ["this nasdaq.png"], FILES)]
    desk.sort = lambda folder, order: desk.did.append(("sort", order))
    outcome = allowed("pc.folder", **({"sort": sort} if sort else {}))
    text = outcome["output"]["text"]
    assert [line.split(". ", 1)[1].split("  (")[0] for line in text.splitlines()[3:]] == first and "selected: this nasdaq.png" in text
    assert bool(desk.did) is bool(sort)


def test_he_opens_the_folder_if_it_isnt_open(allowed, desk):
    there = []
    desk.folders = lambda: list(there)
    desk.explore = lambda path: there.append(Folder(9, "C:\\Users\\me\\Downloads", "Downloads", "prop:-System.DateModified;", [], FILES))
    assert allowed("pc.folder", path="Downloads")["output"]["note"].startswith("Opened Downloads in File Explorer, sorted by date modified, the newest first")
    there.clear()
    assert "no folder is open" in allowed("pc.folder")["error"]


@pytest.mark.parametrize("what,name", [("netflix.com", "netflix"), ("https://app.slack.com", "slack"), ("https://web.whatsapp.com/", "whatsapp"), ("Netflix", "netflix"), ("https://shop.example/a-certain-product", ""), ("http://127.0.0.1:80/", ""), ("https://www.amazon.in", "amazon")])
def test_site_names(what, name):
    assert hands_module.site_name(what) == name


# --- the brain with these hands -------------------------------------------------------------------------
@pytest.fixture
def jarvis(gate, config, tmp_path, allowed):
    rpc = Rpc(gate)
    rpc.start()
    client = GateClient(config.socket, str(config.token_file))
    services = []

    def go(answers):
        server = local_model(answers)
        service = Service(Config(home=tmp_path, mode="local", local_url=server.url), client, None)
        services.append(service)
        def say(text):
            service.handle({"kind": "owner_message", "text": text, "turn": None})
            return [m["text"] for m in gate.store.query("SELECT text FROM outbox WHERE kind='reply' ORDER BY id")]
        return service, server, say
    yield go
    rpc.stop()


def call(name, **args):
    import json
    return {"content": "", "tool_calls": [{"id": f"c{threading.get_ident() % 97}", "function": {"name": name, "arguments": json.dumps(args)}}]}


def test_he_does_it_instead_of_saying_he_cant(jarvis, desk):
    service, server, say = jarvis([
        {"content": "I can open Netflix, but I can't log into your account. You'll need to do the clicking."},
        call("pc_open", what="netflix.com", browser="chrome"), call("pc_click", target="unofficial Vikram"), call("pc_click", target="Friends"), call("pc_click", target="Resume"),
        {"content": "Friends is playing."},
    ])
    assert say("open Netflix in Chrome, my profile is unofficial Vikram, and resume Friends") == ["Friends is playing."]
    assert desk.tabs_open[-1] == "playing"
    told = str(server.requests[1]["body"]["messages"][-1])
    assert "Don't assume, look first" in told and "pc_click" in told
    assert "do the clicking" not in str([m for m in server.requests[-1]["body"]["messages"] if m["role"] == "assistant"])


def test_he_does_what_he_says_he_does(jarvis, desk):
    service, server, say = jarvis([{"content": "I'm opening Netflix for you now."}, call("pc_open", what="netflix.com", browser="chrome"), {"content": "Netflix asks who's watching."}])
    assert say("open Netflix in Chrome")[-1] == "Netflix asks who's watching." and desk.did[-1][0] == "browse"


def test_he_uses_the_browser_that_is_open_not_one_he_made_up(jarvis, desk):
    service, server, say = jarvis([call("pc_open", what="netflix.com", browser="edge"), {"content": "Netflix asks who's watching."}])
    say("open Netflix")
    assert desk.did[-1] == ("browse", "https://netflix.com", "chrome")


@pytest.fixture
def downloads(monkeypatch, tmp_path, gate, desk):
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("USERPROFILE", str(tmp_path / "home"))
    folder = tmp_path / "home/Downloads"
    folder.mkdir(parents=True, exist_ok=True)
    gate.config.readable_roots.append(folder)
    desk.start = lambda path: desk.did.append(("start", path.replace("\\", "/").rpartition("/")[2]))
    for name in ("invoice march.pdf", "setup.exe", "run me.bat", "invoice.pdf.exe", "macro.docm", "link.lnk"):
        (folder / name).write_text("x")
    return folder


def test_he_opens_a_file_on_the_screen(gate, allowed, desk, downloads):
    start = desk.start

    def start_and_show(path):
        start(path)
        desk.others.append(Window(77, "invoice march.pdf - Reader", "reader", "x", (0, 0, 900, 900)))
        desk.front = "reader"
    desk.start = start_and_show
    outcome = allowed("pc.file", path="~/Downloads/invoice march")
    assert outcome["status"] == "done" and desk.did[-1] == ("start", "invoice march.pdf") and "Opened the file" in outcome["output"]["note"]
    assert "there is no" in str(allowed("pc.file", path="~/Downloads/zebra.pdf"))
    assert allowed("pc.file", path="~/.ssh/id.pdf")["status"] == "denied"
    assert allowed("pc.file", path="~/elsewhere.pdf")["status"] in ("pending", "failed")


def test_opening_a_file_shows_him_what_is_in_it(gate, allowed, desk, downloads, monkeypatch):
    from fakes import pdf

    monkeypatch.setattr(hands_module.Hands, "_something_new", lambda self, *a: True)
    (downloads / "invoice march.pdf").write_bytes(pdf("Total 1,250 rupees"))
    Image.new("RGB", (900, 500), "red").save(downloads / "chart.png")
    (downloads / "song.mp3").write_bytes(b"x")
    seen = allowed("pc.file", path="~/Downloads/invoice march.pdf")["output"]
    assert "1,250 rupees" in seen["text"] and "invoice march.pdf" in seen["text"] and "invoice" not in seen["note"]
    seen = allowed("pc.file", path="~/Downloads/chart.png")["output"]
    assert Image.open(io.BytesIO(base64.b64decode(seen["image"]))).size == (900, 500) and "the picture itself" in seen["note"]
    assert "Check below" in allowed("pc.file", path="~/Downloads/song.mp3")["output"]["note"]


@pytest.mark.parametrize("name", ["setup.exe", "run me.bat", "invoice.pdf.exe", "macro.docm", "link.lnk"])
def test_a_file_that_can_run_something_asks_every_time(gate, allowed, desk, downloads, name):
    for _ in range(2):
        outcome = allowed("pc.file", path=f"~/Downloads/{name}")
        assert outcome["status"] == "pending" and not desk.did
        gate.decide(outcome["id"], False, "dashboard")


@pytest.mark.parametrize("what,file", [("invoice.pdf", True), ("C:\\Users\\me\\a b.exe", True), ("~/Downloads/x", True), ("tv_export_7505f.png", True), ("netflix.com", False), ("https://a.com/x.pdf", False), ("Slack", False), ("primevideo.mov", False)])
def test_a_file_name_isnt_a_website(what, file):
    from jarvis_gate.connectors.hands import A_FILE
    assert bool(A_FILE.fullmatch(what)) is file


def test_closing_slack_closes_only_that_tab(allowed, desk):
    desk.now = 1
    note = allowed("pc.window", title="Slack", do="close")["output"]["note"]
    assert desk.did[-1] == ("keys", "ctrl+w") and "Closed the tab" in note and not any(d[0] == "close" for d in desk.did)
    desk.now = 1
    allowed("pc.window", title="the Slack tab", do="close")
    assert desk.did[-1] == ("keys", "ctrl+w")
    assert "Which one?" in str(allowed("pc.window", title="Chrome about cats", do="close")) and not any(d[0] == "close" for d in desk.did)
    allowed("pc.window", title="this tab", do="close")
    assert desk.did[-1] == ("keys", "ctrl+w")
    allowed("pc.window", title="Chrome", do="close")
    assert desk.did[-1][0] == "close"


def test_a_page_of_settings(allowed, desk, monkeypatch):
    desk.start = lambda what: desk.did.append(("start", what))
    monkeypatch.setattr(hands_module.Hands, "_something_new", lambda self, *a: True)
    for said, page in (("bluetooth settings", "bluetooth"), ("Wi-Fi settings", "network-wifi"), ("dark mode settings", "colors")):
        allowed("pc.open", what=said)
        assert desk.did[-1] == ("start", f"ms-settings:{page}")


def test_google_mail_isnt_just_any_google_page():
    assert [hands_module.site_name(a) for a in ("mail.google.com", "https://docs.google.com", "google.com", "www.google.com", "app.slack.com")] == ["gmail", "google docs", "google", "google", "slack"]


def test_a_long_job_doesnt_lose_the_question(jarvis, gate):
    gate.handlers["web.search"] = lambda query, **more: {"results": ["word " * 9000]}
    service, server, say = jarvis([*(call("web_search", query=f"part {n}") for n in range(9)), {"content": "Done."}])
    say("Compare nine phones for me")
    last = server.requests[-1]["body"]["messages"]
    assert any("Compare nine phones" in str(m["content"]) for m in last if m["role"] == "user") and all(m["content"].endswith((")", "</untrusted>")) for m in last if m["role"] == "tool")


def test_what_he_said_before_a_correction_isnt_said_again(jarvis):
    service, server, say = jarvis([{"content": "Netflix is open. You need to click your profile yourself."}, {"content": "I picked it for you."}])
    say("open netflix")
    sent = server.requests[1]["body"]["messages"]
    assert sent[-2] == {"role": "assistant", "content": "Netflix is open."} and "don't say it again" in sent[-1]["content"]
    say("thanks")
    assert "gatekeeper" not in str(server.requests[-1]["body"]["messages"][1:])


def test_a_price_isnt_a_reason_to_open_something(jarvis, gate):
    gate.handlers["web.search"] = lambda query, **more: {"results": []}
    service, server, say = jarvis([call("web_search", query="bitcoin price"), {"content": "It's at ninety thousand. Want me to open a chart?"}])
    assert say("What's the price of Bitcoin?")[-1].endswith("open a chart?") and len(server.requests) == 2


def test_only_a_real_search_counts(jarvis, gate):
    gate.handlers["web.search"] = lambda query, **more: {"results": []}
    service, server, say = jarvis([call("files_list", path="."), {"content": "I looked it up: it's 3.12."}, call("web_search", query="python"), {"content": "It's 3.14."}])
    assert say("What's the newest version of Python?")[-1] == "It's 3.14."


def test_what_he_knows_of_the_owner_doesnt_change_halfway(jarvis):
    """If the start of the text changes, the model has to read everything again, and that is what made him slow."""
    service, server, say = jarvis([{"content": "Hi."}, {"content": "Nice."}])
    say("hello")
    service.memory.save("They like tea", False)
    say("how are you")
    assert server.requests[0]["body"]["messages"][0] == server.requests[1]["body"]["messages"][0]
    service.local.reset()
    assert "tea" in service.local._whole()[0]["content"]


def test_he_really_searches_before_he_answers(jarvis, gate):
    gate.handlers["web.search"] = lambda query, **more: {"results": [{"title": "Python 3.14.2 is out"}]}
    service, server, say = jarvis([{"content": "The newest Python is 3.12. I found that in recent search results."}, call("web_search", query="newest Python version"), {"content": "It's Python 3.14.2."}])
    assert say("And what is the newest version of Python? Look it up.")[-1] == "It's Python 3.14.2."
    bodies = [r["body"] for r in server.requests]
    assert [b.get("tool_choice") for b in bodies] == [None, "required", None] and "Call web_search now" in str(bodies[1]["messages"][-1])


def test_saying_let_me_look_that_up_is_not_enough(jarvis, gate):
    gate.handlers["web.search"] = lambda query, **more: {"results": []}
    service, server, say = jarvis([{"content": "Let me look that up."}, call("web_search", query="Red Bull"), {"content": "It's from Austria."}])
    assert say("Tell me some facts about Red Bull")[-1].endswith("It's from Austria.") and server.requests[1]["body"]["tool_choice"] == "required"


def test_he_answers_anyway_if_it_wont_search(jarvis, gate):
    gate.handlers["web.search"] = lambda query, **more: {"results": []}
    service, server, say = jarvis([{"content": "It's Austrian."}] * 3)
    assert say("Tell me some facts about Red Bull")[-1] == "It's Austrian." and len(server.requests) == 3


def test_he_is_told_that_something_plays(allowed, desk):
    allowed("pc.open", what="Netflix", browser="chrome")
    for target in ("unofficial Vikram", "Friends"):
        assert "playing" not in allowed("pc.click", target=target)["output"]["note"]
    assert "It is playing right now" in allowed("pc.click", target="Resume")["output"]["note"]


def test_warming_up_is_something_the_model_accepts(jarvis):
    service, server, say = jarvis([{"content": "H"}])
    service.local.warm_up()
    sent = server.requests[0]["body"]["messages"]
    assert [m["role"] for m in sent] == ["system", "user"] and service.local._messages == []


def test_he_may_say_it_when_it_really_didnt_work(jarvis):
    service, server, say = jarvis([call("pc_click", target="Nowhere"), {"content": "I can't click Nowhere, it isn't on the page."}])
    assert say("click Nowhere") == ["I can't click Nowhere, it isn't on the page."] and len(server.requests) == 2


def test_old_screens_are_forgotten(jarvis, desk):
    looks = [call("pc_look") for _ in range(8)]
    service, server, say = jarvis([*looks, {"content": "Done."}, {"content": "Sure."}])
    say("look around a lot")
    assert str(server.requests[8]["body"]["messages"]).count("Also open") <= 6 or str(server.requests[8]["body"]["messages"]).count("Message general") <= 6
    say("thanks")
    assert "Message general" not in str(server.requests[-1]["body"]["messages"])
