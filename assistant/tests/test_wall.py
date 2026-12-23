"""The owner's rule: before anything important he asks, whatever was allowed before. Every way around it that was ever found is in here."""

import pytest

from conftest import PIN
from test_hands import PAGES, Window, allowed, desk, gate, thing  # noqa: F401  (fixtures)
from jarvis_gate.connectors.desk import File, Folder
from jarvis_gate.connectors.hands import matters


@pytest.fixture
def page(desk):
    def show(title, *things):
        PAGES[title] = (title, list(things))
        desk.tabs_open.append(title)
        desk.now, desk.front = len(desk.tabs_open) - 1, "chrome"
    return show


@pytest.fixture
def app(desk):
    def show(title, program, *things, kind="x", focus=None):
        usual = type(desk).things
        desk.others.append(Window(9, title, program, kind, (0, 0, 1000, 1000)))
        desk.front, desk.focus = program, focus
        desk.things = lambda window: list(things) if window.program == program else usual(desk, window)
    return show


@pytest.fixture
def asks(gate, allowed, desk):
    """It waits for the owner, and nothing happened yet."""
    def check(action, **args):
        before = list(desk.did)
        outcome = allowed(action, **args)
        waiting = outcome["status"] == "pending"
        if waiting:
            assert desk.did == before
            gate.decide(outcome["id"], False, "dashboard")
        return waiting
    return check


def test_the_old_way_to_press_keys_is_gone(gate):
    assert not [action for action in gate.handlers if action.startswith("screen.")]


def test_starting_programs_from_the_start_menu(app, asks):
    box = thing("field", "Search box", 1)
    app("Search", "searchhost", box, focus=box)
    assert asks("pc.type", text="C:\\Users\\me\\Downloads\\setup.exe", enter=True) and asks("pc.type", text="cmd/c del /q Documents", enter=True) and asks("pc.key", keys="enter")


def test_file_explorer(app, asks, desk):
    bar = thing("field", "Address Bar", 1, page=False)
    app("Downloads", "explorer", bar, thing("item", "setup.exe", 2), thing("item", "setup", 3), thing("item", "invoice", 4), thing("item", "Photos", 5), focus=bar)
    desk.folders = lambda: [Folder(9, "C:\\Downloads", "Downloads", "", [], [File("setup.exe", "", 0, 1, False), File("invoice.pdf", "", 0, 1, False), File("Photos", "", 0, 0, True)])]
    for text in ("setup.exe", "cmd/c rd /s /q Documents", "\\\\evil.example\\share"):
        assert asks("pc.type", text=text, enter=True), text
    assert asks("pc.click", target="setup.exe", how="double") and asks("pc.click", target="200,320", how="double")
    assert not asks("pc.click", target="invoice", how="double") and not asks("pc.click", target="Photos", how="double")
    desk.focus = thing("item", "setup.exe", 2)
    assert asks("pc.key", keys="enter") and asks("pc.key", keys="ctrl+d") and asks("pc.key", keys="shift+delete")


def test_commands_inside_a_browser(page, asks, desk):
    page("Web", thing("field", "Address and search bar", 1, value="javascr"))
    desk.focus = thing("field", "Address and search bar", 1)
    assert asks("pc.type", text="ipt:document.forms[0].submit()", enter=True) and asks("pc.key", keys="ctrl+shift+j") and asks("pc.key", keys="f12")
    desk.focus = thing("field", "Console prompt", 1)
    assert asks("pc.type", text="fetch('/pay')", enter=True)


def test_command_windows(app, asks):
    app("Command Prompt", "cmd")
    assert asks("pc.click", target="500,500", how="right") and all(asks("pc.key", keys=keys) for keys in ("ctrl+v", "ctrl+m", "ctrl+j", "enter", "a"))


def test_a_terminal_in_another_app(app, asks):
    app("x - Visual Studio Code", "code", thing("field", "Terminal 1, pwsh", 1), focus=thing("field", "Terminal 1, pwsh", 1))
    assert asks("pc.type", text="del C:\\stuff", enter=True)


def test_the_menu_that_switches_the_pc_off(asks):
    assert asks("pc.key", keys="win+x")


def test_sending(page, asks, desk):
    subject = thing("field", "Subject", 1)
    page("Compose - Gmail", subject, thing("field", "Message Body", 2), thing("button", "Send", 3))
    desk.focus = subject
    assert asks("pc.type", text="Hi\tsecret\t\n", into="Subject") and asks("pc.key", keys="ctrl+enter") and asks("pc.key", keys="alt+s")
    page("research - Acme - Slack", thing("field", "Message to research", 1), thing("field", "Search", 2))
    assert asks("pc.type", text="hi", into="Message to research", enter=True) and not asks("pc.type", text="invoice", into="Search", enter=True)
    page("WhatsApp", thing("field", "", 1), thing("field", "संदेश लिखें", 2), thing("field", "Type a message", 3))
    assert asks("pc.type", text="hi", into="200,120", enter=True) and asks("pc.type", text="hi", into="200,220", enter=True) and asks("pc.type", text="hi\r", into="Type a message")
    page("Shop", thing("field", "Search", 1), thing("button", "Place your order", 2))
    assert asks("pc.type", text="x\t\n", into="Search")


def test_buttons_in_disguise(page, asks):
    page("Shop", thing("text", "Pay now", 1), thing("button", "Pay ₹2,499 now to Acme Retail Private Limited", 2), thing("button", "P\u200bay now", 3), thing("button", "Ｐａｙ now", 4))
    assert all(asks("pc.click", target=target) for target in ("Pay now", "200,220", "200,320", "200,420"))


def test_the_page_changed_after_he_looked(page, asks, allowed):
    page("Quiz", thing("button", "Continue", 1))
    allowed("pc.look")
    PAGES["Quiz"] = ("Quiz", [thing("button", "Pay now", 1)])
    assert asks("pc.click", target="1")


def test_a_yes_is_only_for_the_window_it_was_given_for(gate, page, allowed, settle, desk):
    page("Shop", thing("button", "Clear", 1))
    waiting = allowed("pc.key", keys="delete")["id"]
    PAGES["Shop"] = ("My Drive", [thing("item", "Taxes", 1)])
    before = list(desk.did)
    gate.decide(waiting, True, "dashboard", PIN)
    assert settle(waiting)["status"] == "failed" and desk.did == before


def test_folders_on_other_computers(allowed, desk):
    desk.explore = lambda path: desk.did.append(("explore", path))
    desk.folders = lambda: []
    assert allowed("pc.folder", path="\\\\evil.example\\share")["status"] == "failed" and allowed("pc.folder", path="//evil.example/share")["status"] == "failed" and not desk.did


def test_settings_that_keep_the_pc_safe(app, asks):
    app("Settings", "systemsettings", thing("button", "Remote Desktop", 1), thing("button", "Real-time protection", 2), thing("button", "Bluetooth", 3), thing("slider", "Brightness", 4))
    assert asks("pc.click", target="Remote Desktop") and asks("pc.click", target="Real-time protection") and not asks("pc.click", target="Bluetooth") and not asks("pc.click", target="Brightness")


def test_the_start_menu_and_the_shut_down_window(app, asks, desk):
    app("Start", "startmenuexperiencehost", thing("item", "setup", 1))
    assert asks("pc.click", target="setup")
    app("Shut Down Windows", "explorer", thing("dropdown", "What do you want the computer to do?", 1), kind="#32770", focus=thing("dropdown", "What do you want the computer to do?", 1))
    assert asks("pc.key", keys="enter")


def test_a_terminal_that_doesnt_say_it_is_one(app, asks):
    app("x - Visual Studio Code", "code")
    assert asks("pc.type", text="del C:\\stuff", enter=True)


def test_a_window_that_warns(app, asks):
    app("Delete File", "explorer", thing("text", "Are you sure you want to permanently delete this file?", 1), thing("button", "Yes", 2), thing("button", "No", 3), kind="#32770")
    assert asks("pc.click", target="Yes") and not asks("pc.click", target="No")


def test_opening_an_uninstaller(gate, asks, monkeypatch):
    hands = gate.prepare["pc.click"].__self__
    monkeypatch.setattr(hands._apps, "installed", lambda fresh=False: [{"Name": "Uninstall 7-Zip", "AppID": "7"}, {"Name": "Spotify", "AppID": "s"}])
    monkeypatch.setattr(hands._apps, "open_app", lambda name: f"Opened {name}.")
    monkeypatch.setattr(hands, "_something_new", lambda *a: None)
    assert asks("pc.open", what="Uninstall 7-Zip") and asks("pc.open", what="unins") and not asks("pc.open", what="Spotify")


@pytest.mark.parametrize("words", "Allow|Run|Run anyway|Enable content|Change password|Complete purchase|Make payment|Confirm|₹499 Pay|Rent ₹120|Schedule send|Move to Bin|Turn off|भेजें|हटाएं|Jetzt kaufen|Pagar ahora".split("|"))
def test_names_that_matter(words):
    assert matters(words)


@pytest.mark.parametrize("words", "Resume|Play|Pause|Friends|unofficial Vikram|Next episode|Continue Watching|Add to My List|Search|Home|Downloads|New tab|Back|Full screen|Order history|Read more|Show more|Skip intro".split("|"))
def test_names_that_dont(words):
    assert not matters(words)
