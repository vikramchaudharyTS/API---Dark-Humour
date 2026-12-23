"""The owner, 2026-12-23: "it's asking for permission on almost everything. Only ask on important things like deleting or editing."
What he does without a word, next to what looks like it and still asks."""

import pytest

from test_hands import Window, allowed, desk, gate, thing  # noqa: F401  (fixtures)
from test_wall import app, asks, page  # noqa: F401  (fixtures)
from jarvis_gate.connectors.desk import File, Folder
from jarvis_gate.connectors.hands import matters


@pytest.mark.parametrize("words", "Forward|Reply|Comment|Format|Trade|Reset|Reset chart view|Subscribe|Share|Checkout|Turn on captions|Turn off|Restart|Invite|Order book|Orders|Sort by|New folder|Bank Nifty|Submissions|Paste|Copy|Undo|Long position|Leave|Exit full screen|Close menu|Save|Merge & Center|Reserved|Claims|Get started|Executive|Follow|Like|Add to cart|Alert|Create".split("|"))
def test_words_that_only_sound_important(words):
    assert not matters(words)


@pytest.mark.parametrize("words", "Buy|Sell|Pay now|Pay|Place order|Subscribe now|Start free trial|Delete|Remove|Empty Recycle Bin|Send|Post|Publish|Upload|Install|Uninstall|Reset this PC|Reset password|Format disk|Restart now|Shut down|Voice call|Don't save|Discard|Transfer|Withdraw|Deactivate|Clear history|Close position|Close all positions|Exit position|Square off|Modify order|Open long|Convert position|Confirm ride|Request ride|Reserve|Redeem|Add funds|Checkout and pay|"
                         "Merge pull request|Confirm merge|Squash and merge|Commit changes|Force push|Overwrite|Replace all|Leave group|Unfriend|Add to Chrome|Add extension|Get".split("|"))
def test_words_that_are(words):
    assert matters(words)


def test_reply_opens_a_box_or_sends_what_is_in_it(page, asks, allowed):
    page("Some video - YouTube", thing("button", "Reply", 1), thing("field", "Add a reply...", 2), thing("button", "Comment", 3))
    assert not asks("pc.click", target="Reply")
    assert allowed("pc.type", text="nice one", into="Add a reply...")["status"] == "done"
    assert asks("pc.click", target="Reply") and asks("pc.click", target="Comment")
    page("Another - YouTube", thing("button", "Reply", 1), thing("field", "Add a reply...", 2, value="nice one"))
    assert asks("pc.click", target="Reply")


def test_a_page_about_paying(page, asks):
    page("Checkout - Shop", thing("button", "Continue", 1), thing("button", "₹499", 2), thing("button", "", 3), thing("button", "Back", 4), thing("link", "Help", 5), thing("choice", "Card", 6), thing("button", "Close", 7))
    assert all(asks("pc.click", target=target) for target in ("Continue", "₹499", "200,320"))
    assert not any(asks("pc.click", target=target) for target in ("Help", "Card", "Close"))
    page("Bank Nifty Chart - TradingView", thing("button", "Continue", 1), thing("button", "15m", 2), thing("button", "", 3))
    assert not any(asks("pc.click", target=target) for target in ("Continue", "15m", "200,320"))
    page("How UPI payments work - Wikipedia", thing("button", "Next", 1))
    assert not asks("pc.click", target="Next")


def test_forms_and_ai_chats(page, asks):
    page("Sign in - Slack", thing("field", "Email address", 1), thing("field", "Password", 2))
    assert not asks("pc.type", text="me", into="Email address", enter=True)
    page("New chat - Claude", thing("field", "Address and search bar", 1, value="claude.ai/new", page=False), thing("field", "Write your message", 2))
    assert not asks("pc.type", text="explain candles", into="Write your message", enter=True)
    page("New chat - Friends", thing("field", "Address and search bar", 1, value="chat.example/new", page=False), thing("field", "Write your message", 2))
    assert asks("pc.type", text="explain candles", into="Write your message", enter=True)


def test_writing_a_mail_is_free_sending_it_is_not(page, asks):
    page("Compose - Gmail", thing("field", "Address and search bar", 1, value="mail.google.com/mail/u/0", page=False), thing("field", "Message Body", 2), thing("field", "Subject", 3), thing("button", "Send", 4), thing("field", "Message to Ali", 5))
    assert not asks("pc.type", text="Hi Ali,\nsee you", into="Message Body") and not asks("pc.type", text="Lunch", into="Subject", enter=True)
    assert asks("pc.click", target="Send") and asks("pc.key", keys="ctrl+enter") and asks("pc.type", text="hi", into="Message to Ali", enter=True)


def test_saving(app, asks):
    app("budget.xlsx - Excel", "excel", thing("button", "Save", 1))
    assert asks("pc.key", keys="ctrl+s") and asks("pc.click", target="Save")


@pytest.mark.parametrize("title", ["Untitled - Notepad", "*Untitled - Notepad", "Document1 - Word", "Book1 - Excel", "Untitled-1 @ 100% (RGB/8) - Photoshop"])
def test_saving_something_new(app, asks, title):
    app(title, "word", thing("button", "Save", 1))
    assert not asks("pc.key", keys="ctrl+s") and not asks("pc.click", target="Save")


def test_saving_over_something(app, asks):
    app("Confirm Save As", "notepad", thing("text", "a.txt already exists. Do you want to replace it?", 1), thing("button", "Yes", 2), kind="#32770")
    assert asks("pc.click", target="Yes") and asks("pc.key", keys="enter")


def test_file_explorer(app, asks, desk, monkeypatch, tmp_path):
    from jarvis_gate.connectors import hands
    name, bar, new = thing("field", "Name", 1, value="invoice"), thing("field", "Address Bar", 2, page=False), thing("field", "Name of it", 3, value="New folder")
    app("Downloads", "explorer", name, bar, new, thing("item", "invoice", 4), thing("item", "Photos", 5), thing("menu item", "Cut", 6), thing("menu item", "Copy", 7))
    desk.folders = lambda: [Folder(9, "C:\\Downloads", "Downloads", "", [], [File("invoice.pdf", "", 0, 1, False), File("Photos", "", 0, 0, True)])]
    monkeypatch.setattr(hands.os.path, "isdir", lambda path: path == "D:\\Videos")
    assert asks("pc.type", text="bill", into="Name") and asks("pc.type", text="bill", into="Name", enter=True)
    assert not asks("pc.type", text="Holiday", into="Name of it", enter=True)
    assert not asks("pc.type", text="D:\\Videos", into="Address Bar", enter=True) and asks("pc.type", text="D:\\setup", into="Address Bar", enter=True)
    desk.focus = thing("item", "Photos", 5)
    assert asks("pc.type", text="setup", enter=True)  # goes to setup.exe and starts it
    assert asks("pc.drag", start="invoice", end="Photos") and asks("pc.key", keys="ctrl+x") and asks("pc.click", target="Cut") and asks("pc.key", keys="delete")
    assert not asks("pc.key", keys="ctrl+c") and not asks("pc.click", target="Copy") and not asks("pc.click", target="Photos", how="double")


@pytest.fixture
def start_menu(gate, monkeypatch):
    hands = gate.prepare["pc.click"].__self__
    monkeypatch.setattr(hands._apps, "installed", lambda fresh=False: [{"Name": n, "AppID": n} for n in ("Spotify", "Command Prompt", "Windows PowerShell", "Printer Setup", "Uninstall 7-Zip", "Adobe After Effects 2026")])


def test_the_start_menu(start_menu, app, asks):
    box = thing("field", "Search box", 1)
    app("Search", "searchhost", box, thing("item", "Spotify, App", 2), thing("item", "setup, App", 3), thing("item", "Command Prompt, App", 4), thing("item", "Uninstall 7-Zip", 5), thing("item", "Adobe After Effects 2026", 6), focus=box)
    assert not asks("pc.type", text="spotify", enter=True) and not asks("pc.click", target="Spotify, App") and not asks("pc.click", target="Adobe After Effects 2026")
    for words in ("setup", "printer", "cmd", "powershell", "command prompt", "uninstall", "sp", "spotify.exe", "C:\\spotify"):
        assert asks("pc.type", text=words, enter=True) or words == "printer", words  # whatever is selected
    assert all(asks("pc.click", target=target) for target in ("setup, App", "Command Prompt, App", "Uninstall 7-Zip"))


def test_account_security(page, asks):
    page("2-Step Verification - Google Account", thing("button", "Turn off", 1))
    assert asks("pc.click", target="Turn off")
    page("Captions - YouTube", thing("button", "Turn off", 1))
    assert not asks("pc.click", target="Turn off")


def test_trading(page, asks):
    page("Kite - Zerodha", thing("button", "Place", 1), thing("button", "Exit", 2), thing("tab", "Orders", 3), thing("button", "Close menu", 4), thing("button", "15m", 5))
    assert asks("pc.click", target="Place") and asks("pc.click", target="Exit") and not any(asks("pc.click", target=target) for target in ("Orders", "Close menu", "15m"))
    page("BTCUSD Chart - TradingView", thing("button", "Exit", 1), thing("button", "Indicators", 2), thing("button", "Replay", 3))
    assert not any(asks("pc.click", target=target) for target in ("Exit", "Indicators", "Replay"))


def test_changing_what_is_online(page, asks):
    page("Edit profile", thing("field", "Name", 1, value="Sam"), thing("button", "Save", 2))
    assert asks("pc.click", target="Save")
    page("Reel - Instagram", thing("field", "Search", 1, value="cats"), thing("button", "Save", 2))
    assert not asks("pc.click", target="Save")
    page("Photo - Google Photos", thing("button", "Bin", 1), thing("link", "Trash", 2))
    assert asks("pc.click", target="Bin") and not asks("pc.click", target="Trash")


def test_moving_around(page, asks):
    page("News", thing("button", "Forward", 1), thing("button", "Back", 2), thing("link", "Read more", 3))
    assert not any(asks("pc.click", target=target) for target in ("Forward", "Back", "Read more")) and not any(asks("pc.key", keys=keys) for keys in ("ctrl+t", "ctrl+w", "alt+left", "f5", "space", "pagedown", "ctrl+f", "escape"))
