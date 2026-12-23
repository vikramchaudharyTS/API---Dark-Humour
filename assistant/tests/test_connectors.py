import http.server
import json
import os
import shutil
import stat
import sys
import subprocess
import threading
from datetime import datetime, timedelta, timezone

import pytest

from jarvis_gate.connectors import web as web_module
from jarvis_gate.connectors.computer import Computer, pick_app
from jarvis_gate.connectors.phone import Phone
from jarvis_gate.connectors.video import Video, ass_file, caption_groups
from jarvis_gate.connectors.web import Web, html_to_text, public_addresses
from jarvis_gate.connectors.youtube import upload_body, upload_preview

needs_ffmpeg = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg not installed")


@pytest.fixture
def clip(home):
    """12 s of video: 4 s tone, 4 s silence, 4 s tone."""
    path = home / "Movies/talk.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc=s=640x360:r=25:d=12", "-f", "lavfi", "-i", "sine=f=300:d=12",
                    "-af", "volume='if(between(t,4,8),0,0.05)':eval=frame", "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac", str(path)], check=True)
    return str(path)


def words(*_):
    return [{"start": i * 0.5, "end": i * 0.5 + 0.4, "text": f"word{i}", "words": [{"start": i * 0.5, "end": i * 0.5 + 0.4, "word": f"word{i}"}]} for i in range(24)]


@needs_ffmpeg
def test_shorts_are_vertical_captioned_and_the_right_length(config, clip):
    video = Video(config, transcriber=words)
    with pytest.raises(ValueError, match="transcribe"):
        video.make_shorts(clip, [{"start": 0, "end": 3, "title": "x"}])
    assert video.transcribe(clip)["lines"][0] == "[0.0-0.4] word0"
    made = video.make_shorts(clip, [{"start": 1, "end": 4, "title": "Hook: / one"}, {"start": 5, "end": 7.5, "title": "two"}])
    for item, seconds in zip(made, (3, 2.5)):
        info = video.probe(item["file"])
        assert (info["width"], info["height"]) == (1080, 1920) and abs(info["seconds"] - seconds) < 0.15 and info["has_audio"]
    plain = video.make_shorts(clip, [{"start": 1, "end": 2, "title": "plain"}], captions=False, layout="crop")
    assert video.probe(plain[0]["file"])["height"] == 1920
    with pytest.raises(ValueError):
        video.make_shorts(clip, [{"start": 1, "end": 60, "title": "too far"}], captions=False)


@needs_ffmpeg
def test_improve_cuts_silence_and_keeps_the_original(config, clip):
    before = os.path.getsize(clip), os.path.getmtime(clip)
    result = Video(config).improve(clip, denoise=True, cut_silence=True)
    assert 8 <= result["seconds_after"] <= 8.8
    assert (os.path.getsize(clip), os.path.getmtime(clip)) == before


def test_captions_are_relative_grouped_and_cannot_inject_styling():
    spoken = [{"start": 10 + i, "end": 10.9 + i, "word": w} for i, w in enumerate(["a", "b", "c", "{\\b1}d"])]
    groups = caption_groups(spoken, 10, 14)
    assert groups[0][0] == 0 and groups[0][2] == "a b c" and len(groups) == 2
    assert "{" not in ass_file(groups).split("[Events]")[1]


def test_scheduled_upload_rules():
    video = {"file": "x", "title": "t", "description": "d", "privacy": "private", "made_for_kids": False, "contains_synthetic_media": False}
    later = (datetime.now(timezone.utc) + timedelta(days=1)).astimezone(timezone(timedelta(hours=5, minutes=30)))
    assert upload_body({**video, "publish_at": later.isoformat()})["status"]["publishAt"] == later.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    for bad in ({"publish_at": later.isoformat(), "privacy": "public"}, {"publish_at": "2020-01-01T00:00:00+00:00"}, {"publish_at": later.replace(tzinfo=None).isoformat()}):
        with pytest.raises(ValueError):
            upload_body({**video, **bad})


def test_upload_card_warns_when_youtube_will_lock_it_private():
    video = {"file": "x", "title": "t", "description": "", "privacy": "public", "made_for_kids": False, "contains_synthetic_media": False}
    assert "lock these as private" in upload_preview([video], audited=False) and "lock" not in upload_preview([video])


@pytest.mark.skipif(sys.platform == "win32", reason="the stand-in for adb is a shell script")
def test_phone_text_cannot_become_a_command(tmp_path):
    fake = tmp_path / "adb"
    fake.write_text(f'#!/bin/sh\nshift\necho "$@" >> {tmp_path}/log\n')
    fake.chmod(fake.stat().st_mode | stat.S_IXUSR)
    phone = Phone(adb=str(fake))
    phone.type("hi there; reboot $(id)")
    phone.tap(10, 20)
    assert (tmp_path / "log").read_text().splitlines() == ["input text 'hi%sthere;%sreboot%s$(id)'", "input tap 10 20"]
    for bad in ("com.app; reboot", "x"):
        with pytest.raises(ValueError):
            phone.open_app(bad)


def test_shell_reports_failure_and_hides_the_gates_environment(config, monkeypatch):
    monkeypatch.setenv("SECRET_TOKEN", "leak")
    mac = Computer(config)
    assert "leak" not in mac.shell("Get-ChildItem env:" if sys.platform == "win32" else "env")
    with pytest.raises(RuntimeError, match="exit code 3"):
        mac.shell("exit 3")
    with pytest.raises(RuntimeError, match="stopped after 1"):
        mac.shell("sleep 30", timeout=1)


def test_shell_leaves_nothing_running(config, home):
    if sys.platform == "win32":
        Computer(config).shell(f"Start-Process -WindowStyle Hidden powershell.exe '-NoProfile -Command Start-Sleep 1; New-Item {home}\\late'")
    else:
        Computer(config).shell(f"(sleep 1; touch {home}/late) >/dev/null 2>&1 &")
    threading.Event().wait(4 if sys.platform == "win32" else 1.5)
    assert not (home / "late").exists()


@pytest.mark.parametrize("host", ["127.0.0.1", "localhost", "10.0.0.1", "192.168.1.1", "169.254.169.254", "::1", "::ffff:127.0.0.1", "0.0.0.0"])
def test_web_cannot_reach_your_own_network(host):
    with pytest.raises(ValueError, match="private"):
        public_addresses(host, 80)


def test_fetch_reads_text_and_rechecks_redirects(gate, config, monkeypatch):
    class Site(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(302 if self.path == "/go" else 200)
            self.send_header("Location", "http://169.254.169.254/latest") if self.path == "/go" else None
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            self.wfile.write(b"<head><title>T</title><script>bad()</script></head><p>Hello&nbsp;<b>you</b></p>")
        log_message = lambda *a: None
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Site)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    web, port = Web(config, gate.store), server.server_address[1]
    web._resolve = lambda host, p: ["127.0.0.2", "127.0.0.1"] if host == "site.test" else public_addresses(host, p)  # nobody answers at the first one
    page = web.fetch(f"http://site.test:{port}/")
    assert "Hello" in page and "bad()" not in page
    with pytest.raises(ValueError, match="private"):
        web.fetch(f"http://site.test:{port}/go")
    server.shutdown()


def test_search_results_become_openable(gate, config):
    config.brave_api_key = "k"
    web = Web(config, gate.store)
    web._get = lambda url, headers=None, redirects=5, timeout=20: (json.dumps({"web": {"results": [{"title": "A", "url": "https://a.example/", "description": "<b>x</b>"}]}}), "")
    assert web.search("a")["results"][0]["summary"] == "x"
    assert gate.store.query("SELECT url FROM urls") == [{"url": "https://a.example/"}]


def test_html_to_text():
    assert html_to_text("<div>a<br>b</div><style>x</style>") == "a\nb"


def test_app_names_are_matched_carefully():
    apps = [{"Name": n, "AppID": n} for n in ("Google Chrome", "Discord", "Discord PTB", "Spotify")]
    assert pick_app("discord", apps)["Name"] == "Discord"
    assert pick_app("chrome", apps)["Name"] == "Google Chrome"
    with pytest.raises(ValueError, match="several"):
        pick_app("o", apps)
    with pytest.raises(ValueError, match="no installed app"):
        pick_app("photoshop", apps)


def test_search_needs_no_account_and_reads_the_first_pages(gate, config, monkeypatch):
    import ddgs

    class Engines:
        def __init__(self, timeout): pass
        def text(self, query, max_results, backend):
            if backend != "yahoo":
                raise RuntimeError("No results found.")
            return [{"title": "Final", "href": f"https://{n}.example/", "body": "who won"} for n in "abcd"]
        def news(self, query, max_results): return [{"title": "New", "url": "https://n.example/", "body": "b", "date": "2026-12-23"}]
    monkeypatch.setattr(ddgs, "DDGS", Engines)
    web = Web(config, gate.store)

    def get(url, headers=None, redirects=5, timeout=20):
        if "format=rss" in url or "/rss/" in url:  # one feed is down, the other one answers with something odd first
            if "google" in url:
                raise OSError("down")
            link = "http://www.bing.com/news/apiclick.aspx?ref=x&amp;url=https%3a%2f%2fa.example" if "news" in url else "https://www.a.example"
            return f"<rss><channel><item><title>Shop</title><link>https://odd.example/</link></item><item><title>The final shop</title><link>https://final.example/</link></item><item><title>Final &amp;amp; more</title><link>{link}</link></item></channel></rss>", "text/xml"
        if "b.example" in url:
            raise OSError("down")
        return "<nav>Menu menu menu menu menu menu menu final menu</nav><p>The final was won by the home team, three goals to one.</p><p>Cookies are used on this page to improve your experience.</p>", "text/html"
    web._get = get
    found = web.search("who won the final")["results"]
    assert [item["url"].split("//")[1].strip("w./") for item in found] == ["a.example", "b.example", "c.example", "d.example", "final.example"]  # best first, no doubles
    assert found[0]["from_the_page"] == "The final was won by the home team, three goals to one." and "from_the_page" not in found[1]
    assert gate.store.query("SELECT url FROM urls WHERE url='https://d.example/'")  # may be opened without asking
    news = {item["url"]: item for item in web.search("final", news=True)["results"]}
    assert news["https://n.example/"]["when"] == "2026-12-23" and "https://a.example" in news


def test_facts_come_from_the_page_about_it_first(gate, config):
    web = Web(config, gate.store)
    asked = []

    def get(url, headers=None, redirects=5, timeout=20):
        asked.append(url)
        return json.dumps({"query": {"pages": {"1": {"index": 1, "title": "Red Bull Racing", "extract": "A racing team."}, "2": {"index": 2, "title": "Red Bull", "extract": "Founded by Mateschitz and Yoovidhya."}}}}), ""
    web._get, web._read_along = get, lambda *a: None
    web._everywhere = lambda *a: [{"title": "Red Bull wins again", "url": "https://sport.example/", "summary": "news"}]
    found = web.search("interesting facts about Red Bull")["results"]
    assert found[0]["title"] == "Red Bull - Wikipedia" and "Yoovidhya" in found[0]["summary"] and found[1]["url"] == "https://sport.example/" and "gsrsearch=Red+Bull&" in asked[0]


def test_a_search_that_fails_everywhere_says_so(gate, config, monkeypatch):
    web = Web(config, gate.store)
    monkeypatch.setattr(web_module.time, "sleep", lambda seconds: None)
    web._feed = web._engines = web._wikipedia = web._encyclopedia = lambda *anything: 1 / 0
    with pytest.raises(RuntimeError, match="didn't answer"):
        web.search("x")


def test_weather_picks_the_right_place(gate, config):
    web = Web(config, gate.store)

    def get(url, headers=None, redirects=5, timeout=20):
        if "geocoding" in url:
            return json.dumps({"results": [{"name": "Paris", "country": "France", "latitude": 48.8, "longitude": 2.3}, {"name": "Paris", "admin1": "Texas", "country": "United States", "latitude": 33.6, "longitude": -95.5}]}), ""
        assert "latitude=33.6" in url
        return json.dumps({"current": {"time": "2026-12-23T10:00", "weather_code": 61, "temperature_2m": 9, "apparent_temperature": 7, "wind_speed_10m": 12, "relative_humidity_2m": 80},
                           "daily": {"time": ["2026-12-23"], "weather_code": [0], "temperature_2m_max": [12], "temperature_2m_min": [3], "precipitation_probability_max": [70],
                                     "sunrise": ["2026-12-23T07:20"], "sunset": ["2026-12-23T17:15"]}}), ""
    web._get = get
    report = web.weather("Paris, Texas")
    assert report["place"] == "Paris, Texas, United States" and report["now"]["sky"] == "light rain" and report["days"][0]["sunset"] == "17:15"
