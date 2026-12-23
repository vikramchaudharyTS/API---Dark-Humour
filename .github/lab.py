import sys, time, tempfile
from pathlib import Path
from types import SimpleNamespace
sys.path.insert(0, "assistant")
from jarvis_gate.connectors.web import Web
web = Web(SimpleNamespace(brave_api_key=""), SimpleNamespace(run=lambda *a: None))
Q = [("newest version of Python", False), ("who won the last Formula 1 race", False), ("best laptop for video editing 2026", False), ("dollar to indian rupee exchange rate today", False), ("how tall is the Eiffel Tower", False),
     ("opening hours of the Louvre", False), ("technology", True), ("Formula 1", True), ("artificial intelligence", True), ("how to make YouTube Shorts from a long video", False), ("cricket score India", True), ("is it safe to eat raw salmon", False)]
bad = 0
for q, news in Q:
    time.sleep(2); t, problems = time.time(), []
    try:
        found = web._everywhere(q, news, problems); a = time.time() - t
        web._read_along(q, [i for i in found[:5] if i["url"]][:3])
        print(f"{q!r} news={news}: {len(found)} in {a:.1f}s, with pages {time.time()-t:.1f}s  {problems}")
        for r in found[:2]: print("     ", r["title"][:70], "|", r["url"][:60], "|", r.get("when", ""), "|", r.get("from_the_page", r["summary"])[:110].replace("\n", " "))
        bad += not found
    except Exception as e: bad += 1; print(q, repr(e))
for place in ("London", "Delhi, India", "Paris, Texas"):
    w = web.weather(place); print(w["place"], w["now"])
print("BAD", bad)
