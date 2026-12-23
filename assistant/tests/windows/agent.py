"""The real model with real hands on a real Windows desktop: "open Netflix, pick my profile, resume Friends".

Chrome is the real one; netflix.com and slack.com are pretend sites on this machine. Slow here, because there is no graphics card.
"""

import http.server
import os
import re
import ssl
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parents[2])]
from PIL import Image, ImageDraw, ImageFont  # noqa: E402

from jarvis_brain import config as brain_settings  # noqa: E402
from jarvis_brain.service import Service  # noqa: E402
from jarvis_gate import app  # noqa: E402
from jarvis_gate.config import Config  # noqa: E402
from jarvis_gate.connectors.desk import Desk  # noqa: E402
from jarvis_gate.rpc import Rpc  # noqa: E402
from jarvis_windows.model import Model, Step  # noqa: E402

PIN, MODEL = "correct horse", sys.argv[1] if len(sys.argv) > 1 else "qwen3.5-4b"
TASKS = sys.argv[2:] or ["netflix", "slack", "download", "talk"]
failures, visited = [], []
STYLE = "<style>body{background:#141414;color:#fff;font:20px sans-serif;margin:36px}a,button,input{font-size:20px;margin:10px;padding:16px;display:inline-block;color:#fff;background:#333;border:0}</style>"
SHOWS = "".join(f"<a href='/title/{n}'>{name}</a>" for n, name in enumerate(("Dark", "The Crown", "Narcos", "Suits", "Lupin", "Ozark", "Black Mirror"), 50))
PAGES = {
    "/": "<title>Netflix</title><h1>Who's watching?</h1><a href='/browse?p=family'>Family</a><a href='/browse?p=vikram'>unofficial Vikram</a><a href='/browse?p=kids'>Kids</a><p><button>Manage Profiles</button></p>",
    "/browse": f"<title>Home - Netflix</title><a href='/browse'>Home</a><a href='/tv'>TV Shows</a><input aria-label='Search' placeholder='Titles, people, genres'><h2>Popular on Netflix</h2>{SHOWS}<h2>Continue Watching for Vikram</h2><a href='/title/friends'>Friends</a><a href='/title/51'>Better Call Saul</a>",
    "/title/friends": "<title>Friends - Netflix</title><h1>Friends</h1><p>S3:E2 The One Where No One's Ready. 11 of 23 min watched</p><button onclick=\"location='/watch/friends'\">Resume</button><button>Add to My List</button>",
    "/watch/friends": "<title>Netflix</title><h1>Now playing: Friends S3:E2</h1><button>Pause</button><button>Full screen</button>",
    "/client": "<title>general (Channel) - Acme - Slack</title><h1># general</h1><p>Maya: the deck is ready</p><input aria-label='Message to general'>",
}


class Site(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        visited.append(self.headers.get("Host", "").split(":")[0] + self.path)
        body = PAGES.get(self.path.split("?")[0], "<title>Netflix</title><h1>Something else</h1><a href='/browse'>Home</a>")
        data = f"<!DOCTYPE html><meta charset=utf-8>{STYLE}{body}".encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)
    log_message = lambda *a: None


def check(what, good):
    print("  ok   " if good else "  FAIL ", what, flush=True)
    if not good:
        failures.append(what)


work = Path(tempfile.mkdtemp())
openssl = next(p for p in ("C:/Program Files/Git/usr/bin/openssl.exe", "C:/Program Files/Git/mingw64/bin/openssl.exe") if Path(p).exists())
subprocess.run([openssl, "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-keyout", work / "key.pem", "-out", work / "cert.pem", "-days", "2", "-subj", "/CN=www.netflix.com"], check=True, capture_output=True)
server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Site)
secure = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
secure.load_cert_chain(work / "cert.pem", work / "key.pem")
server.socket = secure.wrap_socket(server.socket, server_side=True)
threading.Thread(target=server.serve_forever, daemon=True).start()
here = f"127.0.0.1:{server.server_address[1]}"
chrome = next(p for p in (Path(os.environ[f], "Google/Chrome/Application/chrome.exe") for f in ("ProgramFiles", "ProgramFiles(x86)")) if p.exists())
rules = ",".join(f"MAP {name} {here}" for name in ("www.netflix.com", "netflix.com", "app.slack.com", "slack.com"))
subprocess.Popen([str(chrome), "--no-first-run", "--no-default-browser-check", "--ignore-certificate-errors", f"--host-resolver-rules={rules}", "--start-maximized", "https://app.slack.com/client", "https://example.com/"])

downloads = Path.home() / "Downloads"
downloads.mkdir(exist_ok=True)
now = time.time()
picture = Image.new("RGB", (900, 500), "white")
ImageDraw.Draw(picture).text((60, 160), "NAS100  21,540  up", fill="black", font=ImageFont.truetype("arial.ttf", 80))
picture.save(downloads / "tv_export_7505f.png")
for name, age in (("tv_export_7505f.png", 0.05), ("invoice march.txt", 3), ("ADAUSDT chart.txt", 9), ("zz last year.txt", 300)):
    file = downloads / name
    if not file.exists():
        file.write_text("nothing", encoding="utf-8")
    os.utime(file, (now - age * 86400, now - age * 86400))

cfg = Config(data_dir=work / "gate", workspace=work / "workspace", readable_roots=[downloads], socket="tcp:127.0.0.1:8764", mode="dev", screen_enabled=True, camera_enabled=True)
cfg.data_dir.mkdir()
desk = Desk()
for _ in range(6):  # a brand-new Chrome sometimes asks to sign in first; the owner's did that long ago
    time.sleep(2)
    for window in [w for w in desk.windows() if w.program == "chrome"]:
        if button := next((t for t in desk.things(window) if t.words == "Stay signed out"), None):
            print("  Chrome's welcome: clicked away")
            desk.activate(window)
            desk.click(*button.middle)
gate = app.build(cfg, desk=desk)
gate.pin.set(PIN)
gate.store.set("greeted", "2")
Rpc(gate).start()
home = work / "brain"
home.mkdir()
(home / "brain.toml").write_text(f"[brain]\nmode = 'local'\nlocal_model = '{MODEL}'\nlocal_context = 32768\ngate = 'tcp:127.0.0.1:8764'\ngate_token_file = '{cfg.token_file}'\n", encoding="utf-8")
brain = brain_settings.load(str(home))
engine = Model(brain, Step("Brain"), cfg.data_dir)
engine.prepare()
service = Service(brain)
print(f"ready: {engine.name}, {engine.speed} tokens a second; instructions and tools: {len(service.local._system) + sum(len(str(t)) for t in service.local._tools)} characters", flush=True)
asked = []


def owner():
    """Types the PIN for the first use of the PC, and nothing else."""
    while True:
        for row in gate.pending():
            asked.append(row["action"])
            print(f"  he asks: {row['action']}: {row['preview'][:150]!r} {row['why']}", flush=True)
            yes = row["action"].startswith("pc.") and not row["why"]
            gate.decide(row["id"], yes, "dashboard", PIN, grant_minutes=480 if yes else 0)
        time.sleep(0.2)


threading.Thread(target=owner, daemon=True).start()
tools = service.local.toolbox.run


def shown(name, args):
    began = time.time()
    result = tools(name, args)
    print(f"  {began - clock[0]:5.0f} s  {name} {args} -> {result.text[:170]!r}", flush=True)
    return result


service.local.toolbox.run = shown
clock = [time.time()]


def say(text):
    clock[0], last = time.time(), gate.store.query("SELECT COALESCE(MAX(id), 0) n FROM outbox")[0]["n"]
    print(f"== {text}", flush=True)
    service.handle({"kind": "owner_message", "text": text, "turn": None})
    answer = " ".join(m["text"] for m in gate.store.query("SELECT text FROM outbox WHERE kind='reply' AND id>?", last))
    print(f"  {time.time() - clock[0]:5.0f} s  says: {answer!r}", flush=True)
    return answer


try:
    service.local.warm_up()
    print(f"  read his instructions in {time.time() - clock[0]:.0f} s", flush=True)
    if "netflix" in TASKS:
        answer = say("Open Netflix in Chrome for me. My profile is unofficial Vikram. Then resume my Friends episode where I was.")
        check("the right profile", any("p=vikram" in v for v in visited))
        check("Friends plays", any(v.endswith("/watch/friends") for v in visited))
        check("no excuses", not re.search(r"can't|cannot|log in|need to", answer.replace("’", "'")))
    if "slack" in TASKS:
        tabs = lambda: [t.words for w in desk.windows() if w.program == "chrome" for t in desk.tabs(w)]
        say("Open Slack.")
        chosen = [t.words for w in desk.windows() if w.program == "chrome" for t in desk.tabs(w) if t.note == "selected"]
        print("  tabs:", tabs(), "in front:", chosen)
        check("he went to the Slack that was open", sum("slack" in t.casefold() for t in tabs()) == 1 and any("Slack" in t for t in chosen))
    if "download" in TASKS:
        answer = say("What's the latest thing I downloaded? Have a look at it.")
        check("he found and read the newest download", "21,540" in answer or "21540" in answer or "nas" in answer.casefold())
    if "talk" in TASKS:
        answer = say("What day is it today?")
        check("he knows the day", time.strftime("%A").casefold() in answer.casefold())
        answer = say("Could you tell me some interesting facts about Red Bull?")
        check("he looked it up", any(row["action"] == "web.search" for row in gate.store.query("SELECT action FROM runs")))
        check("a real answer, not one line", len(answer.split()) > 60)
    print("  he asked for:", asked)
    check("at most one PIN", len(asked) <= 1)
finally:
    log = (cfg.data_dir / "model" / "brain-engine.log")
    if log.exists():
        lines = [line for line in log.read_text(encoding="utf-8", errors="replace").splitlines() if re.search(r"prompt eval time|  eval time|forcing full|checkpoint|image|slot launch|error|mtmd", line, re.I)]
        print("\n".join(line[:200] for line in lines[-160:]))
    print("FAILED:" if failures else "ALL GOOD", ", ".join(failures), flush=True)
    engine.stop()
    os._exit(len(failures))
