"""The "control this computer" connector. The class is Windows-focused, but these tests run anywhere:
we stand in for Get-StartApps, the launcher and Win32 so the logic can be checked without a real desktop."""

import json
import types

import pytest

from jarvis_gate.connectors import computer
from jarvis_gate.connectors.computer import Computer, pick_monitor, running_image

CHROME = {"Name": "Google Chrome", "AppID": "Chrome"}
SPOTIFY = {"Name": "Spotify", "AppID": "SpotifyAB.SpotifyMusic_zpdnekdrzrea0!Spotify"}


def as_windows(monkeypatch, apps):
    """Pretend we're on Windows, with `apps` as the installed Start apps and a launcher we can watch."""
    launched = []
    monkeypatch.setattr(computer, "WINDOWS", True)
    monkeypatch.setattr(computer.subprocess, "Popen", lambda args, **kwargs: launched.append(list(args)))
    monkeypatch.setattr(computer, "_capture", lambda *args, **kwargs: json.dumps(apps))
    return launched


# --- open_app: truthful, and clear when it can't find the app -----------------------------------

def test_open_app_opens_and_confirms_the_real_name(config, monkeypatch):
    launched = as_windows(monkeypatch, [CHROME, SPOTIFY])
    comp = Computer(config)
    # "chrome" resolves to Google Chrome; its AppID isn't an .exe so we can't tell it's running → plain, honest "Opened".
    assert comp.open_app("chrome") == "Opened Google Chrome."
    assert launched[-1] == ["explorer.exe", "shell:AppsFolder\\Chrome"]


def test_open_app_refuses_to_claim_success_for_an_unknown_app(config, monkeypatch):
    as_windows(monkeypatch, [CHROME, SPOTIFY])
    comp = Computer(config)
    with pytest.raises(ValueError, match="no installed app"):
        comp.open_app("photoshop")
    with pytest.raises(ValueError, match="not an app name"):
        comp.open_app("-h")


def test_open_app_says_already_open_only_when_a_process_truly_matches(config, monkeypatch):
    notepad = {"Name": "Notepad", "AppID": r"C:\Windows\System32\notepad.exe"}
    as_windows(monkeypatch, [notepad])
    comp = Computer(config)
    monkeypatch.setattr(Computer, "_running", lambda self: {"notepad", "explorer"})
    assert comp.open_app("notepad") == "Notepad is already open, so I brought it to the front."
    monkeypatch.setattr(Computer, "_running", lambda self: {"explorer"})  # not running now
    assert comp.open_app("notepad") == "Opened Notepad."


def test_running_image_only_trusts_a_real_exe():
    assert running_image({"AppID": r"C:\Program Files\Google\Chrome\Application\chrome.exe"}) == "chrome"
    assert running_image({"AppID": "chrome/nested/FIREFOX.EXE"}) == "firefox"
    assert running_image({"AppID": "Chrome"}) is None  # the legacy App ID, not a path
    assert running_image({"AppID": "Microsoft.WindowsNotepad_8wekyb3d8bbwe!App"}) is None  # a Store app
    assert running_image({}) is None


# --- open_url / open_url_in ---------------------------------------------------------------------

def test_open_url_accepts_only_http_and_https(config, monkeypatch):
    comp = Computer(config)
    for bad in ("ftp://x.test", "file:///etc/passwd", "javascript:alert(1)", "data:text/html,x"):
        with pytest.raises(ValueError, match="http"):
            comp.open_url(bad)
    opened = []
    monkeypatch.setattr(computer, "WINDOWS", False)
    monkeypatch.setattr(computer, "_capture", lambda args, *a, **k: opened.append(list(args)) or "")
    assert comp.open_url("https://example.com/x") == "Opened https://example.com/x."
    assert opened[-1][0] in ("xdg-open", "open")  # handed to the OS opener, not run as a shell


def test_open_url_in_launches_the_named_browser_with_the_url(config, monkeypatch):
    comp = Computer(config)
    with pytest.raises(ValueError, match="http"):  # the address is checked before anything else
        comp.open_url_in("ftp://x.test", "chrome")
    launched = as_windows(monkeypatch, [CHROME, {"Name": "Firefox", "AppID": "Mozilla.Firefox_x!App"}])
    link = "https://www.netflix.com/watch/80049278"
    assert comp.open_url_in(link, "chrome") == f"Opened {link} in Google Chrome."
    assert launched[-1] == ["explorer.exe", "shell:AppsFolder\\Chrome", link]
    with pytest.raises(ValueError, match="no installed app"):
        comp.open_url_in(link, "safari")


# --- move_window: the monitor-choosing math, plus the guards around it --------------------------

def test_pick_monitor_chooses_the_right_screen():
    screens = [{"work": (0, 0, 1920, 1040), "primary": True}, {"work": (1920, 0, 3840, 1040), "primary": False}]
    assert pick_monitor("next", screens, 0) == 1
    assert pick_monitor("next", screens, 1) == 0            # wraps round the ring
    assert pick_monitor("secondary", screens, 0) == 1
    assert pick_monitor("primary", screens, 1) == 0
    assert pick_monitor("right", screens, 0) == 1
    assert pick_monitor("right", screens, 1) == 1           # already at the right edge, so it stays
    assert pick_monitor("left", screens, 1) == 0
    assert pick_monitor("left", screens, 0) == 0            # already leftmost, so it stays
    with pytest.raises(ValueError, match="where must be one of"):
        pick_monitor("up", screens, 0)
    # three screens with the primary in the middle: "secondary" is the first that isn't primary
    three = [{"work": (0, 0, 1, 1), "primary": False}, {"work": (1, 0, 2, 1), "primary": True}, {"work": (2, 0, 3, 1), "primary": False}]
    assert pick_monitor("secondary", three, 1) == 0
    assert pick_monitor("primary", three, 2) == 1


def test_move_window_guards_bad_input_and_a_single_screen(config, monkeypatch):
    comp = Computer(config)
    monkeypatch.setattr(computer, "WINDOWS", False)
    with pytest.raises(ValueError, match="where must be one of"):  # rejected before we touch the platform
        comp.move_window("up")
    assert "only works on Windows" in comp.move_window("next")  # honest message on this Linux box
    monkeypatch.setattr(computer, "WINDOWS", True)
    monkeypatch.setattr(Computer, "_monitors", lambda self: [{"rect": (0, 0, 1920, 1080), "work": (0, 0, 1920, 1040), "primary": True}])
    assert "only one monitor" in comp.move_window("next")


def test_move_window_moves_the_active_window_onto_the_other_screen(config, monkeypatch):
    monkeypatch.setattr(computer, "WINDOWS", True)
    screens = [{"rect": (0, 0, 1920, 1080), "work": (0, 0, 1920, 1040), "primary": True},
               {"rect": (1920, 0, 3840, 1080), "work": (1920, 0, 3840, 1040), "primary": False}]
    monkeypatch.setattr(Computer, "_monitors", lambda self: screens)
    moves = []

    def get_rect(_hwnd, box):
        box[0], box[1], box[2], box[3] = 100, 100, 700, 500  # a window sitting on the left (primary) screen
        return True

    user = types.SimpleNamespace(
        SetProcessDPIAware=lambda *a: None,
        GetForegroundWindow=(lambda: 0x1234),
        GetWindowRect=get_rect,
        ShowWindow=lambda *a: None,
        MoveWindow=lambda hwnd, x, y, w, h, repaint: moves.append((x, y, w, h)),
    )
    monkeypatch.setattr(computer.ctypes, "windll", types.SimpleNamespace(user32=user), raising=False)
    comp = Computer(config)
    assert comp.move_window("next") == "Moved the active window to the next monitor."
    assert moves[-1] == (1920, 0, 1920, 1040)  # filled the second screen's work area
    comp.move_window("secondary")               # the other screen is also the only non-primary one
    assert moves[-1] == (1920, 0, 1920, 1040)
    comp.move_window("primary")                  # ...and back to the main screen
    assert moves[-1] == (0, 0, 1920, 1040)
