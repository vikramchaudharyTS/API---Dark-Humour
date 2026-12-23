"""Jarvis's hands: he looks at what is in front, clicks, types and scrolls, and sees what came of it.

Every step answers with what the screen shows afterwards, so he works from what is really there. And before a step that
matters (paying, sending, deleting, running a command) the gate asks the owner again, whatever was allowed before:
prepare_* finds out which thing on the screen is meant and whether it is one of those. That goes by the real name of the
button under the mouse, not by what the AI says about it.
"""

from __future__ import annotations

import os
import re
import socket
import time
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

from ..eyes import _gist, differs, jpeg
from .computer import pick_app
from .desk import BROWSERS, Folder, Thing, Window

PROGRAMS = {program.removesuffix(".exe"): name for name, program in BROWSERS.items()}  # "msedge": "edge"
BROWSER_NAMES = {*PROGRAMS, *PROGRAMS.values(), "google chrome", "microsoft edge", "browser"}
LONGEST = 1280  # pixels of a picture, enough to read a page
MAX_THINGS, MAX_TEXT = 90, 6500

# A button that starts like this does something that is hard to take back.
_FIRST = r"(?:(?:yes|ok|okay|please|now|and|confirm|continue|agree|accept|proceed|go|to|&|,|-|–|i|ill|slide|swipe|tap|click|review)\W+)*"
IMPORTANT = re.compile(rf"\W*{_FIRST}(?:buy|pay|purchase|order(?! (?:book|history|status|details|summary|by|again)\b)|place (?:\w+ ){{0,2}}order|book(?:$| (?:now|it|a|an|the|tickets?|seats?|ride|appointment))|"
                       r"subscribe (?:now|for|and)|start (?:\w+ )?(?:membership|subscription|trial)|donate|tip|bid|invest|trade now|sell|(?:go |open )?(?:long|short)$|(?:exit|close|modify|convert|reverse|square off|cancel) (?:\w+ ){0,2}(?:positions?|trades?|orders?)$|square off|market close|flatten|execute|"
                       r"withdraw|deposit|transfer|top up|recharge|add (?:money|funds)|cash ?out|redeem|refund|claim(?:$| (?:now|reward))|reserve(?:$| (?:now|a|the|table|room))|request (?:\w+ )?(?:ride|uber|cab|trip|payout|refund|money)|check ?out and pay|"
                       r"send|submit|post$|post (?:now|it|comment|reply|tweet|all)|publish|upload|tweet$|share (?:now|post)|go live|call$|(?:voice|video|start) call|dial|"
                       r"delete|remove|erase|wipe|format (?:disk|drive|card|usb|this|partition)|clear (?:all|data|history|browsing)|empty|discard|dont save|reset (?:pc|this pc|password|everything|all|account|settings|to factory|device|windows)|factory|uninstall|install|run as|"
                       r"deactivate|close (?:my )?account|cancel (?:my )?(?:order|subscription|membership|plan|account)|sign (?:contract|document)|authori[sz]e|grant|approve|"
                       r"overwrite|replace all|(?:squash and |rebase and )?merge(?:$| (?:pull|branch|into))|commit (?:changes|to|and)|force push|unfriend|(?:leave|exit) (?:\w+ )?(?:group|server|channel|team|workspace|community)|"
                       r"add (?:to (?:chrome|edge|firefox|brave|opera)|extension)|enable extension|get (?:app|in store app)|"
                       r"shut ?down|restart (?:now|pc|computer|windows|anyway|and)|turn off (?:defender|protection|firewall|security)|disable (?:defender|protection|firewall|security))\b", re.IGNORECASE)
# Places where a small button moves real money.
TRADING = re.compile(r"\b(?:zerodha|kite|groww|upstox|angel ?one|dhan|fyers|5paisa|binance|bybit|okx|coinbase|kraken|kucoin|bitget|delta exchange|coindcx|etoro|exness|oanda|robinhood|webull|ibkr|interactive brokers|"
                     r"tradovate|ninjatrader|topstep|ftmo|metatrader|mt[45]|ctrader|terminal64|tws)\b", re.IGNORECASE)
TRADES = re.compile(r"(?:place|exit|modify|execute|convert|submit|reverse|flatten|partial|close \w+)\b")
# A page where paying is the next step: by its title, or by its address. "Bank Nifty" or "How UPI works" aren't.
MONEY = re.compile(r"\b(?:check ?out|(?:secure |make |your )?payment$|payment (?:options|method|details|page|gateway)|place your order|complete your (?:order|purchase|payment)|net ?banking)\b", re.IGNORECASE)
MONEY_AT = re.compile(r"(?:^|[./?=&_-])(?:check-?out|payments?|pay|billing|netbanking|paypal|razorpay|stripe|paytm|phonepe|\w*bank)(?=[./?=&_-]|$)", re.IGNORECASE)
GOES_ON = re.compile(r"(?:continue|next|proceed|confirm|done|ok|okay|yes|complete|finish|agree|accept|use this|place|review|start|go|verify|authenticate|make)\b|.*(?:\d|\b(?:pay|order|buy|purchase|book|subscribe|donate)\b)")  # on such a page, a button like this may be the last one before the money goes
MESSAGE = re.compile(r"\b(?:message|reply|comment|post|tweet|whats happening|mail|chat|say something|send)\b", re.IGNORECASE)
COMMANDS = {"cmd", "powershell", "pwsh", "powershell_ise", "windowsterminal", "wt", "openconsole", "conhost", "wsl", "bash", "mintty", "regedit", "putty", "taskschd", "mmc"}
COMMAND = re.compile(r"\b(?:powershell|pwsh|cmd(?:\.exe)?(?: |$)|mshta|wscript|cscript|rundll32|regsvr32|certutil|bitsadmin|msiexec|javascript:|reg (?:add|delete))", re.IGNORECASE)
# Files that only show or play something. Opening anything else may run it, so that asks.
QUIET = {".pdf", ".txt", ".md", ".csv", ".log", ".docx", ".xlsx", ".pptx", ".odt", ".ods", ".odp", ".epub", ".png", ".jpg", ".jpeg", ".gif", ".bmp", ".webp", ".jfif", ".heic", ".avif", ".tif", ".tiff",
         ".mp4", ".mov", ".mkv", ".avi", ".webm", ".m4v", ".mp3", ".wav", ".m4a", ".flac", ".ogg", ".aac", ".psd", ".aep", ".prproj", ".zip",
         ".xls", ".doc", ".ppt", ".rtf", ".html", ".htm", ".json", ".xml", ".srt", ".vtt", ".svg", ".ico", ".rar", ".7z", ".3gp", ".wmv", ".wma", ".opus", ".flv", ".mpg", ".mpeg", ".ts", ".ai", ".indd", ".fig", ".blend", ".ics", ".vcf"}
_ENDINGS = QUIET - {".md", ".mov", ".zip", ".ai", ".ts", ".fig", ".ico"} | {".xls", ".xlsm", ".doc", ".docm", ".ppt", ".rtf", ".jfif", ".rar", ".7z", ".exe", ".msi", ".html", ".json"}  # those are also endings of websites
A_FILE = re.compile(rf"(?:[a-z]:[\\/]|[~.]?[\\/]).*|[^/:]+(?:{'|'.join(re.escape(e) for e in _ENDINGS)})", re.IGNORECASE)
SETTINGS = {"bluetooth": "bluetooth", "wi ?fi|internet": "network-wifi", "vpn": "network-vpn", "night": "nightlight", "bright|display|screen|resolution|monitor": "display", "dark|light|color|colour|theme": "colors",
            "sound|audio|speaker|microphone": "sound", "storage|disk": "storagesense", "update": "windowsupdate", "battery|power|sleep": "powersleep", "notif": "notifications", "printer": "printers",
            "startup": "startupapps", "app": "appsfeatures", "mouse|touchpad": "mousetouchpad"}
BIN = re.compile(r"\b(?:recycle bin|bin|trash|rubbish|garbage)\b", re.IGNORECASE)
ADDRESS = re.compile(r"(?:https?://)?(?:[\w-]+\.)+[a-z]{2,24}(?::\d+)?(?:[/?#]\S*)?|https?://\S+", re.IGNORECASE)
PLACE = re.compile(r"\W*(\d{1,4})\s*[,;/ ]\s*(\d{1,4})\W*")
SAFETY = re.compile(r"\b(?:security|verification|two.?(?:step|factor)|2.?(?:step|factor|sv|fa)|passwords?|passkeys?|sign.?in|log.?in|protection|firewall|antivirus|recovery)\b", re.IGNORECASE)
MAIL = {"mail.google.com", "outlook.live.com", "outlook.office.com", "outlook.office365.com", "mail.yahoo.com", "mail.proton.me", "outlook", "olk", "thunderbird"}  # there, enter only starts a new line; Send and ctrl+enter are what sends
MAIL_BODY = re.compile(r"\W*(?:message body|body|(?:add a )?subject|(?:to|cc|bcc)(?: recipients)?\W*$)", re.IGNORECASE)
FORM = re.compile(r"\b(?:e-?mail|phone|user ?name|password|code|otp|name|title|link|url|address|emoji|gif|go to|jump to|find|filter)\b", re.IGNORECASE)
AI = {"chatgpt.com", "chat.openai.com", "claude.ai", "gemini.google.com", "copilot.microsoft.com", "www.perplexity.ai", "perplexity.ai", "grok.com", "chat.deepseek.com"}  # nobody gets a message there
NEW_FILE = re.compile(r"^\W*(?:untitled|new |document ?\d|book ?\d|presentation ?\d|unbenannt|sans titre|sin título)", re.IGNORECASE)
# Where enter starts whatever was typed, places with a command line inside another app, and apps where enter (or alt+s) sends.
STARTERS = {"explorer", "searchhost", "searchapp", "searchui", "startmenuexperiencehost", "shellexperiencehost"}
MENUS = STARTERS - {"explorer", "shellexperiencehost"}  # the start menu; pc_open starts apps without it
EDITORS = {"code", "cursor", "windsurf", "devenv", "idea64", "pycharm64", "webstorm64"}
CONSOLE = re.compile(r"\b(?:console|terminal|command)\b", re.IGNORECASE)
CHATS = re.compile(r"\b(?:gmail|outlook|mail|inbox|whatsapp|telegram|slack|discord|teams|messenger|signal|instagram|messages?|chat|linkedin)\b", re.IGNORECASE)
CONTROL = re.compile(r"\W*(?:windows security|control panel|user accounts?|local (?:security|group) policy|services|device manager|registry)\b", re.IGNORECASE)
RISKY_SETTING = re.compile(r"\b(?:remote|real ?time|protection|firewall|defender|tamper|developer|sign ?in|passwords?|pin|accounts?|reset|recovery|administrator|permissions?|sharing|proxy|encryption|bitlocker|uninstall)\b")
ANSWER = re.compile(r"(?:yes(?: to all)?|ok|okay|continue|proceed|allow|next|replace\b.*|merge)")  # says little by itself; what matters is what the window asks
WARNS = re.compile(r"\b(?:delete|permanently|recycle|remove|erase|format|overwrite|replace|uninstall|install|pay|purchase|restart|shut down|reset|registry|changes to (?:your|this) (?:device|computer|pc))\b", re.IGNORECASE)
FOREIGN = re.compile(r"भुगतान|खरीद|भेज|हटा|मिटा|ऑर्डर|\b(?:kaufen|bezahlen|senden|löschen|bestellen|pagar|comprar|enviar|eliminar|borrar|acheter|payer|envoyer|supprimer|acquista|paga|invia|elimina)\b", re.IGNORECASE)
PROGRAM_FILE = re.compile(r"\.(?:exe|msi|msix|appx|bat|cmd|ps1|vbs|vbe|wsf|hta|scr|pif|cpl|reg|jar|lnk|iso|img|docm|xlsm|pptm)\b", re.IGNORECASE)
MORE = re.compile(r"(?:allow(?: access| once| this)?|confirm(?: \w+){0,3}|get|run|run anyway|paste anyway|enable (?:content|macros)|save (?:changes|settings)|change password|(?:complete|confirm|make) (?:purchase|order|payment)|"
                  r"schedule send|move to (?:trash|bin|recycle bin)|(?:rs |inr )?[\d ]+ (?:pay|buy|rent)|rent(?: [\d ]+)?)", re.IGNORECASE)
ALIAS = {"control": "ctrl", "windows": "win", "super": "win", "cmd": "win", "return": "enter", "del": "delete"}
SAYS = "This one matters, so I ask every time: "


def _plain(text: str) -> str:
    text = "".join(c for c in unicodedata.normalize("NFKC", text) if unicodedata.category(c) != "Cf")
    return " ".join(re.sub(r"[^\w ]+", " ", text.replace("'", "").replace("’", "")).casefold().split())


def _short(words: str, longest: int = 90) -> str:
    return words if len(words) <= longest else words[:longest].rstrip() + "…"


def _parts(title: str) -> list[str]:
    """"(2) general - Acme | Slack" is made of "2 general", "acme" and "slack"."""
    return [plain for part in re.split(r"\s[-–—|·•:]\s|\|", re.sub(r"^\W*\(\d+\+?\)\s*", "", title)) if (plain := _plain(part))] or [""]


def site_name(what: str) -> str:
    """What the tab of this page is called: "slack" for https://app.slack.com, "netflix" for Netflix. "" for one particular page."""
    if not ADDRESS.fullmatch(what):
        return _plain(what) if len(_plain(what)) > 2 else ""
    host, _, page = re.sub(r"^\w+://", "", what.casefold()).partition("/")
    if len(page.strip("/")) > 12 or host.startswith(("localhost", "127.")):
        return ""
    if host.endswith(".google.com") and not host.startswith("www."):  # otherwise any search on Google would count as your mail
        return {"mail": "gmail", "meet": "meet"}.get(host.split(".")[0], "google " + host.split(".")[0])
    parts = [p for p in host.split(":")[0].split(".") if p not in ("www", "app", "web", "m", "co", "in", "uk")]
    return parts[-2] if len(parts) > 1 else parts[0] if parts else ""


def matters(words: str, kind: str = "button") -> bool:
    """Is this the name of something that shouldn't be pressed without asking? A long text is a title, not a button."""
    plain = _plain(words)
    longest = {"button": 40, "menu item": 40, "text": 4}.get(kind, 7)
    return len(plain.split()) <= longest and bool(IMPORTANT.match(plain) or MORE.fullmatch(plain) or FOREIGN.search(words) and len(words.split()) <= 7)


def _searching(where: Thing | None) -> bool:
    """A search box, and not "Message #research" or "Message to Search team"."""
    return bool(where and re.search(r"\bsearch\b", where.words, re.IGNORECASE) and not re.match(r"\W*(?:message|reply|type|write|send)\b", where.words, re.IGNORECASE))


def best(words: str, things: list[Thing]) -> list[Thing]:
    """The things that fit these words best. More than one if there is no telling them apart."""
    wanted = _plain(words)
    if not wanted:
        return []
    for fits in (lambda name: name == wanted, lambda name: name.startswith(wanted + " ") or name.startswith(wanted), lambda name: wanted in name,
                 lambda name: set(wanted.split()) <= set(name.split()), lambda name: len(name) > 3 and f" {name} " in f" {wanted} "):
        found = [t for t in things if fits(_plain(t.words or t.value))]
        for better in (lambda t: t.kind != "text", lambda t: t.page, lambda t: t.note != "greyed out"):
            found = [t for t in found if better(t)] or found
        if found:
            return found
    return []


# what the owner may ask for -> how File Explorer writes it; a minus means the other way round
SORTS = {"newest": "prop:-System.DateModified;", "oldest": "prop:System.DateModified;", "name": "prop:System.ItemNameDisplay;", "largest": "prop:-System.Size;", "smallest": "prop:System.Size;", "type": "prop:System.ItemTypeText;"}


def _tail(path: str) -> str:
    return "/".join(path.replace("\\", "/").casefold().rstrip("/").split("/")[-2:])


def _natural(name: str) -> list:
    """The way File Explorer sorts names: "chart 9" before "chart 10"."""
    return [(0, int(part), "") if part.isdigit() else (1, 0, part) for part in re.split(r"(\d+)", name.casefold()) if part]


def _listed(folder: Folder) -> tuple[list[str], str]:
    """Its files in the order File Explorer shows them, and what that order is called."""
    match = re.search(r"([-+]?)System\.(\w+)", folder.order)
    backwards, column = (match[1] == "-", match[2]) if match else (False, "ItemNameDisplay")
    keys = {"DateModified": (lambda f: f.changed, "date modified"), "DateCreated": (lambda f: f.created, "date created"), "DateAccessed": (lambda f: f.changed, "date used"),
            "Size": (lambda f: f.size, "size"), "ItemTypeText": (lambda f: f.name.rpartition(".")[2].casefold(), "type")}
    key, called = keys.get(column, (None, "name"))
    files = sorted(folder.files, key=lambda f: _natural(f.name))
    if key:
        files.sort(key=key, reverse=backwards)
    elif backwards:
        files.reverse()
    if column.startswith("Date"):
        called += ", the newest first" if backwards else ", the oldest first"
    else:
        called += ", the largest first" if column == "Size" and backwards else ", backwards" if backwards else ""
        files.sort(key=lambda f: f.folder is backwards)  # folders first, or last when it's turned round
    size = lambda f: "folder" if f.folder else f"{f.size / 1e6:.1f} MB" if f.size > 1e6 else f"{max(1, f.size // 1000)} kB"
    return [f"{f.name}  ({datetime.fromtimestamp(f.changed):%d %b %Y %H:%M}, {size(f)})" for f in files], called


class Hands:
    def __init__(self, apps, desk, read=lambda path: ""):
        self._apps, self._desk, self._read = apps, desk, read  # apps: starts programs by name, see computer.py. read: what is in a file, see files.py
        self._window: Window | None = None
        self._things: list[Thing] = []
        self._area, self._seen = (0, 0, 1, 1), 0.0
        self._draft = None  # the page where he typed something that isn't sent yet

    # --- seeing ----------------------------------------------------------------------------
    def _front(self, title: str = "") -> Window:
        windows = self._desk.windows()
        if not windows:
            raise RuntimeError("no window is open right now")
        if not title:
            return windows[0]
        wanted = _plain(title)
        for fits in (lambda w: _plain(w.title) == wanted, lambda w: wanted in _plain(w.title), lambda w: wanted in w.program or w.program in wanted.split(), lambda w: set(wanted.split()) & set(_plain(w.title).split())):
            if found := [w for w in windows if fits(w)]:
                return found[0]
        raise ValueError(f"no open window is called {title}. Open are: " + ", ".join(_short(w.title, 50) for w in windows[:12]))

    def _look(self, window: Window) -> list[Thing]:
        """Read the window, and give everything that can be used a number."""
        things = self._desk.things(window)
        window = next((w for w in self._desk.windows() if w.handle == window.handle), window)  # its title often comes a moment later
        useful = [t for t in things if t.kind not in ("text", "heading")]
        kept, known = [], set()
        for thing in things:
            key = (thing.kind, thing.words, thing.box[0] // 8, thing.box[1] // 8)
            inside = lambda t: t.box[0] - 3 <= thing.box[0] and t.box[1] - 3 <= thing.box[1] and thing.box[2] <= t.box[2] + 3 and thing.box[3] <= t.box[3] + 3
            if key in known or thing.kind in ("text", "heading") and any(inside(t) and _plain(thing.words) in _plain(t.words) for t in useful):
                continue  # the words on a button are listed as the button
            known.add(key)
            kept.append(thing)
        kept.sort(key=lambda t: (not t.page, t.middle[1] // 24, t.box[0]))
        for number, thing in enumerate((t for t in kept if t.kind not in ("text", "heading")), 1):
            thing.number = number
        self._window, self._things, self._seen = window, kept, time.monotonic()
        return kept

    @staticmethod
    def _address(window: Window, things: list[Thing]) -> str:
        if window.program not in PROGRAMS:
            return ""
        return next((t.value for t in things if t.kind == "field" and not t.page and t.value and " " not in t.value), "")

    def _describe(self, find: str = "") -> str:
        window, things = self._window, self._things
        lines = [f"In front: {_short(window.title, 120)} ({window.program})"]
        if address := self._address(window, things):
            lines.append(f"Address: {_short(address, 150)}")
        others = [_short(w.title, 60) for w in self._desk.windows() if w.handle != window.handle][:8]
        if others:
            lines.append("Also open: " + " | ".join(others))
        if find:
            words = set(_plain(find).split())
            things = [t for t in things if words & set(_plain(f"{t.words} {t.value}").split())]
        lines.append("What's on it (use the numbers or the words to click):" if things else "I can't read any words or buttons in it; go by the picture." if not find else f"Nothing on it says {find}. Scroll, or look somewhere else.")
        size, count = 0, 0
        for thing in things:
            count += thing.number > 0
            line = f"{thing.number}. {thing.kind}: " if thing.number else "- "
            line += _short(thing.words or "(no name)") + (f" = {_short(thing.value, 80)}" if thing.value and thing.value != thing.words else "") + (f" ({thing.note})" if thing.note else "")
            size += len(line)
            if size > MAX_TEXT or count > MAX_THINGS:
                lines.append("… and more. Use pc_look with find to search for something.")
                break
            lines.append(line)
        return "\n".join(lines)

    def _picture(self) -> dict:
        image, self._area = self._desk.picture(self._window.box)
        return jpeg(image, LONGEST, 80)

    def _report(self, note: str, picture: bool | None = None, find: str = "") -> dict:
        """What happened and what is on the screen now. With a picture when the words alone say too little."""
        page = [t for t in self._things if t.page or not any(x.page for x in self._things)]
        wants = len(page) < 8 if picture is None else picture
        try:
            image = self._picture() if wants else {}
        except (OSError, RuntimeError):
            image = {}
        if any(t.kind == "button" and _plain(t.words).startswith("pause") for t in self._things):
            note += " It is playing right now, it isn't paused: the button says Pause because pressing it would pause it."
        return {"note": note, "text": self._describe(find), **image}

    def _settle(self, longest: float = 2.5, still: float = 0.35) -> None:
        """Wait until the window stops changing."""
        began, quiet, before = time.monotonic(), time.monotonic(), None
        while time.monotonic() - began < longest:
            try:
                now = _gist(self._desk.picture(self._front().box)[0])
            except (OSError, RuntimeError):
                now = None
            if before is None or now is None or differs(before, now):
                quiet = time.monotonic()
            elif time.monotonic() - quiet >= still:
                return
            before = now
            time.sleep(0.12)

    def _after(self, note: str, longest: float = 2.5, still: float = 0.35) -> dict:
        self._settle(longest, still)
        self._look(self._front())
        return self._report(note)

    def look(self, window: str = "", find: str = "") -> dict:
        chosen = self._front(window)
        if window:
            self._desk.activate(chosen)
            self._settle(1.0, 0.2)
        self._look(self._front(window))
        return self._report("This is what's on the screen now.", picture=not find, find=find)

    # --- which thing is meant, and does it matter? The gate calls these before anything happens ----------
    def _find(self, target: str) -> Thing:
        target = target.strip().strip("\"'“”")
        if self._window is None or time.monotonic() - self._seen > 600:
            self._look(self._front())
        if re.fullmatch(r"\W*\d{1,3}\W*", target):
            number = int(re.sub(r"\D", "", target))
            if thing := next((t for t in self._things if t.number == number), None):
                return thing
        if place := PLACE.fullmatch(target):
            x, y = (min(int(v), 1000) / 1000 for v in place.groups())
            left, top, right, bottom = self._area if self._area != (0, 0, 1, 1) else self._window.box
            x, y = round(left + x * (right - left)), round(top + y * (bottom - top))
            thing = self._desk.at(x, y) or Thing("thing", "", (x, y, x, y))
            return Thing(thing.kind, thing.words, (x, y, x, y))
        words = re.sub(r"^\d{1,3}\.\s*(?=\S)", "", target)
        words = re.sub(r"^(?:button|link|field|item|tab|menu item|checkbox|text): ", "", words)
        found = best(words, self._things)
        if len(found) != 1:  # look again: the screen may have changed, or he hasn't looked yet
            self._look(self._front())
            found = best(words, self._things) or found
        if not found:
            raise ValueError(f"nothing on the screen is called “{target}”. This is what's there:\n{self._describe()}")
        if len(found) > 1 and len({t.middle for t in found}) > 1:
            if len({_plain(t.words) for t in found}) > 1 or len(found) > 3:
                raise ValueError(f"several things fit “{target}”, so use a number: " + "; ".join(f"{t.number}. {t.kind} “{_short(t.words, 60)}”" for t in found[:12]))
        return found[0]

    def _why(self, thing: Thing | None, pressing: bool = True) -> str:
        window = self._window
        if thing and pressing and matters(thing.words, thing.kind):
            return SAYS + f"“{_short(thing.words, 60)}”."
        words = _plain(thing.words) if thing and pressing else ""
        if pressing and (thing is None or not words or GOES_ON.match(words) and thing.kind in ("button", "link", "thing", "text", "menu item")) and self._paying():
            return SAYS + "this page is about paying."
        if words and thing.kind != "field" and TRADES.match(words) and TRADING.search(f"{window.title} {window.program} {self._address(window, self._things)}") and not re.match(r"close (?:menu|dialog|window|tab|chart|panel|sidebar|popup)", words):
            return SAYS + "this can move money in a trade."
        if words in ("bin", "trash", "rubbish") and thing.kind == "button":
            return SAYS + "this deletes something."
        if words in ("save", "update", "update profile") and thing.kind == "button" and window.program in PROGRAMS and any(t.kind == "field" and t.page and t.value and not _searching(t) for t in self._things):
            return SAYS + "this saves changes."
        if words in ("reply", "comment", "forward", "reply all", "add comment") and thing.kind != "field" and (
                self._draft == (window.handle, _parts(window.title)) or any(t.kind == "field" and t.value and MESSAGE.search(t.words) for t in self._things)):
            return SAYS + "this sends what is typed there."
        if words == "restart" and window.program not in PROGRAMS or words in ("sign out", "log off", "hibernate") and window.program in STARTERS:
            return SAYS + "this closes everything on your PC."
        if words == "cut" and window.program == "explorer":
            return SAYS + "this is the start of moving a file."
        if re.match(r"(?:turn|switch) (?:on|off)|disable|enable", words) and SAFETY.search(window.title):
            return SAYS + "this changes how safe your account is."
        if words in ("save", "save all", "save file") and self._changes_a_file():
            return SAYS + "this writes your changes over the file you already have."
        if words and thing.kind in ("button", "checkbox", "choice", "dropdown", "slider") and words not in ("back", "close", "minimize", "maximize", "restore") \
                and (CONTROL.match(window.title) or re.match(r"\W*settings\b", window.title, re.IGNORECASE) and RISKY_SETTING.search(words)):
            return SAYS + "this changes how safe your PC is."
        if ANSWER.fullmatch(words):
            return self._warning()
        return ""

    def _paying(self) -> bool:
        address = re.sub(r"^\w+://", "", self._address(self._window, self._things))
        host, slash, page = address.partition("/")
        return bool(MONEY.search(_parts(self._window.title)[0]) or MONEY.search(self._window.title) or MONEY_AT.search(host + slash + page.partition("?")[0]))

    def _changes_a_file(self) -> bool:
        """Saving in a program that shows a file which exists already. In a browser, and for something new, saving changes nothing."""
        window = self._window
        return window.program not in PROGRAMS and window.kind != "#32770" and window.program not in STARTERS and not NEW_FILE.search(window.title)

    def _an_app(self, words: str) -> bool:
        """Is this the name of one installed program, and not of something that was just downloaded?"""
        words = re.sub(r"[,.]? *(?:app|desktop app|system|shortcut|pinned|recommended|run command)\W*$", "", words.strip(), flags=re.IGNORECASE)
        try:
            name = pick_app(words, self._apps.installed())["Name"]
        except (ValueError, OSError, RuntimeError):
            return False
        # Only from its start: "setup" fits "Printer Setup", but Windows may as well start the setup that was just downloaded.
        return len(words) > 2 and _plain(name).startswith(_plain(words)) and not matters(name) and not COMMAND.search(name) and _plain(name) not in ("command prompt", "terminal", "run", "registry editor") and "powershell" not in name.casefold()

    def _warning(self) -> str:
        """Yes, OK and Continue say little. What matters is what the window asks."""
        asks = self._window.kind == "#32770" and WARNS.search(" ".join([self._window.title, *(t.words for t in self._things)]))
        return SAYS + "this window warns about something that's hard to undo." if asks else ""

    def _typing(self, text: str, enter: bool, where: Thing | None) -> str:
        """Why typing this needs the owner, or ""."""
        window, enter = self._window, enter or "\n" in text or "\r" in text
        there = next((t.value for t in self._things if where and t.kind == "field" and t.box == where.box), "")  # typed in two halves is still one command
        if window.program in COMMANDS or window.kind == "#32770" and window.program == "explorer" or any(COMMAND.search(t) for t in (text, there, there + text)) or where and CONSOLE.search(where.words) \
                or enter and window.program in EDITORS and (where is None or not where.words):
            return SAYS + "this can run a command on your PC."
        field = where is None or where.kind in ("field", "thing")
        if text and not enter and window.program == "explorer" and where and where.kind == "field" and not _searching(where) and "address" not in where.words.casefold() \
                and not re.match(r"new (?:folder|text document)", there, re.IGNORECASE):
            return SAYS + "this gives something another name."
        if enter and field and window.program in STARTERS and re.match(r"new folder", there, re.IGNORECASE) and window.program == "explorer":
            return ""
        # Typing also works with a file or a search result selected: it goes to the one with that name, and enter starts it.
        if enter and (field or text) and window.program in STARTERS and not (window.program == "explorer" and _searching(where)):
            typed = (there + text).strip()
            if not (self._an_app(text or there) if window.program in MENUS else where and "address" in where.words.casefold() and self._a_folder(typed, text)):
                return SAYS + "this can start a program on your PC, or give something another name."
            return ""
        if enter and re.match(r"\s*(?:[\\/]{2}|file:)", there + text, re.IGNORECASE):
            return SAYS + "this connects to another computer."
        if enter and "\t" in text and window.program != "excel":
            return SAYS + "this goes to another field or button and presses enter there."
        if enter and field and not _searching(where) and self._sends(where):
            return SAYS + "this sends what I typed."
        return self._why(where, pressing=False) or (self._why(None) if enter and not _searching(where) else "")

    def _sends(self, where: Thing | None) -> bool:
        """Does enter send it to someone?"""
        words, title, program = where.words if where else "", self._window.title, self._window.program
        host = re.sub(r"^\w+://", "", self._address(self._window, self._things)).partition("/")[0].casefold()
        if program in PROGRAMS and host in AI:
            return False
        if (host in MAIL if program in PROGRAMS else program in MAIL) and MAIL_BODY.match(words):
            return False
        return bool(MESSAGE.search(words) or CHATS.search(f"{title} {program}") and not FORM.search(words))

    @staticmethod
    def _a_folder(*typed: str) -> bool:
        """An address in File Explorer that is a folder, so nothing starts."""
        for path in typed:
            path = os.path.expandvars(path.strip().strip('"'))
            if path.casefold() in ("downloads", "documents", "desktop", "pictures", "music", "videos", "this pc", "home") or re.match(r"[a-z]:[\\/]", path, re.IGNORECASE) and os.path.isdir(path):
                return True
        return False

    def _opens(self, thing: Thing | None, twice: bool) -> str:
        """Does this open something that can run? File Explorer often hides the ending, so look in the folder itself."""
        risky = bool(thing and (PROGRAM_FILE.search(thing.words) or self._window.program in MENUS and thing.kind != "field" and not self._an_app(thing.words)
                                and not re.fullmatch(r"(?:show )?all(?: apps)?|back|power|sleep|lock|more|search|close|apps|pinned|recommended", _plain(thing.words))))
        if thing and twice and not risky and self._window.program == "explorer" and thing.kind == "item":
            files = [f for folder in self._desk.folders() if folder.handle == self._window.handle for f in folder.files if thing.words in (f.name, Path(f.name).stem)]
            risky = any(not f.folder and Path(f.name).suffix.casefold() not in QUIET for f in files) if files else not self._on_the_desktop(thing.words)
        return SAYS + "opening this can run something on your PC." if risky else ""

    def _on_the_desktop(self, words: str) -> bool:
        """A folder, a file that only shows something, or the shortcut of an installed app. By its real name: "invoice.pdf" may be invoice.pdf.exe."""
        home, kinds = Path.home(), set()
        for folder in (home / "Desktop", home / "OneDrive/Desktop", Path("C:/Users/Public/Desktop")):
            try:
                kinds |= {"folder" if f.is_dir() else f.suffix.casefold() for f in folder.iterdir() if words in (f.name, f.stem)}
            except OSError:
                pass
        return bool(kinds) and all(kind == "folder" or kind in QUIET or kind == ".lnk" and self._an_app(words) for kind in kinds)

    def _now(self, thing: Thing) -> tuple[Thing, Thing | None]:
        """The page may have changed since the last look. Judge what is there now, not what was."""
        front = self._front()
        if (front.handle, front.title) != (self._window.handle, self._window.title):
            self._look(front)
            same = [t for t in self._things if t.words == thing.words and t.kind == thing.kind]
            if not same and thing.words:
                raise ValueError(f"the screen changed. This is what's there now:\n{self._describe()}")
            thing = min(same, key=lambda t: abs(t.middle[0] - thing.middle[0]) + abs(t.middle[1] - thing.middle[1]), default=thing)
        return thing, self._desk.at(*thing.middle)

    def _pin_down(self, thing: Thing) -> dict:
        return {"target": thing.words, "kind": thing.kind, "at": list(thing.middle), "window": self._window.title}

    def prepare_click(self, target: str, how: str = "left", what: str = "") -> tuple[dict, str]:
        thing, live = self._now(self._find(target))
        if how == "right":
            why = SAYS + "a right click pastes, and that can run a command." if self._window.program in COMMANDS else ""
        else:
            why = self._why(thing) or (self._why(live) if live else "") or self._opens(thing, how == "double")
        if not why and not thing.words and matters(what):
            why = SAYS + f"“{_short(what, 60)}”."
        return {**self._pin_down(thing), "how": how, **({"what": what} if what else {})}, why

    def prepare_type(self, text: str, into: str = "", enter: bool = False) -> tuple[dict, str]:
        if into:
            thing, _ = self._now(self._find(into))
            return {"text": text, "enter": enter, "into": self._pin_down(thing)}, self._typing(text, enter, thing)
        self._look(self._front())  # the owner may have gone to another window since
        return {"text": text, "enter": enter, "into": {"window": self._window.title}}, self._typing(text, enter, self._desk.focused())

    def prepare_key(self, keys: str, times: int = 1) -> tuple[dict, str]:
        self._look(self._front())
        names, focused = self._names(keys), self._desk.focused()
        why, pressed, program = "", {ALIAS.get(n, n) for n in names}, self._window.program
        if program in COMMANDS and "win" not in pressed and pressed not in ({"ctrl", "c"}, {"alt", "tab"}, {"alt", "f4"}):
            why = SAYS + "this can run a command on your PC."
        elif pressed == {"win", "x"} or program in PROGRAMS and (pressed == {"f12"} or {"ctrl", "shift"} < pressed and pressed & set("ijck")):
            why = SAYS + "this opens a place for commands."
        elif pressed == {"ctrl", "d"} and program in ("explorer", "outlook", "olk"):
            why = SAYS + "this can delete something."
        elif CHATS.search(f"{self._window.title} {program}") and pressed in ({"alt", "s"}, {"ctrl", "enter"}):
            why = SAYS + "this sends what I typed."
        elif pressed == {"ctrl", "s"} and self._changes_a_file():
            why = SAYS + "this writes your changes over the file you already have."
        elif pressed == {"ctrl", "x"} and program == "explorer" and not (focused and focused.kind == "field"):
            why = SAYS + "this is the start of moving a file."
        elif "enter" in pressed:
            why = self._typing("", True, focused) or self._why(focused) or self._opens(focused, True)
            if not why and not (focused and re.fullmatch(r"no|cancel|close|back|dont \w+", _plain(focused.words))):
                why = self._warning()
        elif "space" in names and focused and focused.kind != "field":
            why = self._why(focused)
        elif {"delete", "del"} & set(names) and not (focused and focused.kind == "field"):
            why = SAYS + "this can delete something."
        return {"keys": "+".join(names), "times": times, "window": self._window.title}, why

    def prepare_drag(self, start: str, end: str) -> tuple[dict, str]:
        """"Slide to pay", or a file onto the bin: dragging can matter just as much as pressing."""
        first, second = self._now(self._find(start))[0], self._now(self._find(end))[0]
        why = self._why(first) or self._why(second)
        if slide := next((t for t in (first, second) if not why and matters(t.words)), None):  # on a slider the words are often plain text
            why = SAYS + f"“{_short(slide.words, 60)}”."
        elif not why and BIN.search(second.words):
            why = SAYS + "this deletes something."
        elif not why and self._window.program == "explorer" and first.kind == "item" and second.words != first.words:
            why = SAYS + "this moves a file."
        return {"start": self._pin_down(first), "end": self._pin_down(second)}, why

    def prepare_open(self, what: str, browser: str = "") -> tuple[dict, str]:
        name = what
        if not browser and not ADDRESS.fullmatch(what.strip()):
            try:
                name = pick_app(what, self._apps.installed())["Name"]  # "unins" may be "Uninstall 7-Zip"
            except (ValueError, OSError, RuntimeError):
                pass
        why = SAYS + f"“{_short(name, 60)}”." if name != what and matters(name) or not browser and matters(what) else ""
        return {"what": what, **({"browser": browser} if browser else {})}, why

    def prepare_file(self, path: str) -> tuple[dict, str]:
        if os.path.isdir(path):
            raise ValueError("that's a folder; pc_folder shows it")
        if not os.path.isfile(path):
            raise ValueError(f"there is no {path}; files_list shows what there is")
        return {"path": path}, "" if Path(path).suffix.casefold() in QUIET else SAYS + "opening this kind of file can run something on your PC."

    @staticmethod
    def _names(keys: str) -> list[str]:
        keys = keys.strip().casefold()
        return [k.strip().replace(" ", "") or "plus" for k in keys.split("+")] if keys != "+" else ["plus"]

    # --- doing ---------------------------------------------------------------------------------------
    def _go(self, title: str) -> None:
        """Bring the right window to the front. The owner may have just typed the PIN in Jarvis's window."""
        window = next((w for w in self._desk.windows() if _parts(w.title) == _parts(title)), None)
        if window is None:
            raise ValueError(f"“{title}” isn't there any more, so I did nothing. Look again.")
        self._desk.activate(window)

    def _where_now(self, thing: dict) -> tuple[int, int]:
        """The place to click. If it was a while ago, it may have moved."""
        if time.monotonic() - self._seen < 6 or not thing["target"]:
            return tuple(thing["at"])
        self._settle(1.0, 0.2)
        self._look(self._front(thing["window"]))
        same = [t for t in self._things if t.words == thing["target"] and t.kind == thing["kind"]]
        if not same:
            raise ValueError(f"“{thing['target']}” isn't there any more. This is what's there now:\n{self._describe()}")
        x, y = thing["at"]
        return min((t.middle for t in same), key=lambda m: (m[0] - x) ** 2 + (m[1] - y) ** 2)

    def click(self, target: str, kind: str, at: list[int], window: str, how: str = "left", what: str = "") -> dict:
        self._go(window)
        x, y = self._where_now({"target": target, "kind": kind, "at": at, "window": window})
        self._desk.click(x, y, how)
        verb = {"double": "Double-clicked", "right": "Right-clicked"}.get(how, "Clicked")
        return self._after(f"{verb} the {kind} “{_short(target or what, 80)}”. Check below if that did what you wanted.")

    def type(self, text: str, into: dict, enter: bool = False) -> dict:
        self._go(into["window"])
        if "target" in into:
            x, y = self._where_now(into)
            self._desk.click(x, y)
            time.sleep(0.15)
            field = next((t for t in self._things if t.kind == "field" and t.box[0] <= x <= t.box[2] and t.box[1] <= y <= t.box[3]), None)
            if field and field.value and field.box[3] - field.box[1] < 90:  # one line that already says something: replace it
                self._desk.keys(["ctrl", "a"])
        self._desk.type(text)
        self._draft = None if enter else (self._window.handle, _parts(self._window.title))
        if enter:
            time.sleep(0.1)
            self._desk.keys(["enter"])
        return self._after("Typed it" + (" and pressed enter." if enter else "."), *((5, 0.6) if enter else ()))

    def key(self, keys: str, times: int = 1, window: str = "") -> dict:
        self._go(window)
        for _ in range(times):
            self._desk.keys(self._names(keys))
            time.sleep(0.05)
        return self._after(f"Pressed {keys}" + (f" {times} times." if times > 1 else "."))

    def scroll(self, direction: str = "down", pages: int = 1, over: str = "") -> dict:
        window = self._front()
        self._desk.activate(window)
        if over:
            x, y = self._find(over).middle
        else:
            x, y = (window.box[0] + window.box[2]) // 2, (window.box[1] + window.box[3]) * 11 // 20
        self._desk.scroll(x, y, direction, 6 * pages)
        return self._after(f"Scrolled {direction}.")

    def drag(self, start: dict, end: dict) -> dict:
        self._go(start["window"])
        self._desk.drag(self._where_now(start), self._where_now(end))
        return self._after("Dragged it.")

    def _close_tab(self, title: str) -> dict | None:
        """In a browser, "close Slack" means the tab. Closing the window would take all the others with it."""
        wanted = _plain(title)
        if wanted in BROWSER_NAMES:
            return None
        for window in self._desk.windows():
            if window.program not in PROGRAMS:
                if not wanted or wanted in _plain(window.title) or wanted == window.program:
                    return None
                continue
            tabs = self._desk.tabs(window)
            fits = [t for t in tabs if wanted in _plain(t.words) or len(_plain(t.words)) > 3 and _plain(t.words) in wanted] if wanted else [t for t in tabs if t.note == "selected"]
            if fits:
                tab = next((t for t in fits if t.note == "selected"), fits[0])
                self._desk.activate(window)
                if tab.note != "selected":
                    self._desk.click(*tab.middle)
                    time.sleep(0.2)
                self._desk.keys(["ctrl", "w"])
                return self._after(f"Closed the tab “{_short(tab.words, 80)}”. The other tabs are still open.")
        return None

    def window(self, title: str = "", do: str = "front") -> dict:
        if re.fullmatch(r"(?:(?:this|the|current|active) )?(?:window|tab|page|one|it)?|this", _plain(title)):
            title = ""
        title = re.sub(r"^(?:the|my|that) (?=\S)|(?<=\S) (?:tab|page|window)$", "", title.strip(), flags=re.IGNORECASE)
        if do == "close" and (closed := self._close_tab(title)):
            return closed
        window = self._front(title)
        if do == "close" and window.program in PROGRAMS and _plain(title) not in BROWSER_NAMES and len(tabs := self._desk.tabs(window)) > 1:
            raise ValueError(f"closing that window would close all its {len(tabs)} tabs. Which one? " + " | ".join(_short(t.words, 50) for t in tabs[:12]))
        screen = {"main screen": "primary", "second screen": "secondary"}.get(do, "")
        self._desk.arrange(window, do, screen)
        return self._after({"close": "Closed", "minimize": "Minimised", "maximize": "Maximised"}.get(do, "Moved" if screen else "Brought up") + f" {_short(window.title, 80)}" + (f" to the {do}." if screen else "."))

    def wait(self, seconds: int = 3) -> dict:
        time.sleep(min(seconds, 30))
        self._look(self._front())
        return self._report(f"Waited {seconds} seconds.")

    # --- folders, the way the owner sees them ---------------------------------------------------------------
    def folder(self, path: str = "", sort: str = "") -> dict:
        """The folder in File Explorer, sorted the way it is on the screen, or the way the owner wants it."""
        if path.strip().strip('"').replace("/", "\\").startswith("\\\\"):
            raise ValueError("folders on other computers aren't allowed")  # just looking sends that computer your Windows login
        open_now, wanted = self._desk.folders(), path.strip().strip('"').rstrip("\\/")
        front = {w.handle: n for n, w in enumerate(self._desk.windows())}
        fits = [f for f in open_now if not wanted or wanted.casefold() in (f.path.casefold(), f.name.casefold()) or "/" in wanted.replace("\\", "/") and _tail(wanted) == _tail(f.path)]
        if not fits and not wanted:
            raise ValueError("no folder is open in File Explorer; say which one, like Downloads")
        opened = not fits
        if opened:
            self._desk.explore(wanted)
            began = time.monotonic()
            while not fits and time.monotonic() - began < 12:
                time.sleep(0.25)
                known = {(f.handle, f.path) for f in open_now}
                fits = [f for f in self._desk.folders() if (f.handle, f.path) not in known]
            if not fits:
                raise ValueError(f"File Explorer didn't open {wanted}. Is that the right name?")
        found = min(fits, key=lambda f: front.get(f.handle, 99))
        if sort:
            self._desk.sort(found, SORTS[sort])
            found.order = SORTS[sort]
        if window := next((w for w in self._desk.windows() if w.handle == found.handle), None):
            self._desk.activate(window)
        rows, order = _listed(found)
        note = f"{'Opened ' if opened else ''}{found.name} in File Explorer, {'now ' if sort else ''}sorted by {order}. This is the order the owner sees."
        chosen = f"The owner selected: {', '.join(found.selected[:10])}\n" if found.selected else ""
        return {"note": note, "text": f"{found.path}\n{chosen}{len(rows)} things in it, from the top:\n" + "\n".join(f"{n}. {row}" for n, row in enumerate(rows[:60], 1)) + ("\n… and more" if len(rows) > 60 else "")}

    # --- opening an app or a page ------------------------------------------------------------------------
    def open(self, what: str, browser: str = "") -> dict:
        what = what.strip()
        if A_FILE.fullmatch(what):
            raise ValueError("that's a file; pc_file opens it. files_list shows where it is")
        if "settings" in _plain(what) and (page := next((page for words, page in SETTINGS.items() if re.search(rf"\b(?:{words})", _plain(what))), "")):
            before = {w.handle: w.title for w in self._desk.windows()}
            self._desk.start(f"ms-settings:{page}")
            self._something_new(before)
            return self._after("Opened that page of Windows Settings.", 5, 0.5)
        if there := self._running(what) if not browser and not ADDRESS.fullmatch(what) else None:
            return there
        if there := self._already(what, browser):
            return there
        # Windows' own idea of the usual browser is often wrong. The one that is open is the one the owner uses.
        used_now = browser or next((PROGRAMS[w.program] for w in self._desk.windows() if w.program in PROGRAMS), "")
        before = {w.handle: w.title for w in self._desk.windows()}
        if ADDRESS.fullmatch(what):
            url = what if "://" in what else f"https://{what}"
        elif browser:  # "Netflix" in Chrome
            url = self._site(what)
        else:
            try:
                note, url = self._apps.open_app(what), ""
            except ValueError as err:
                if "several" in str(err):
                    raise
                url = self._site(what)
        if url:
            used = self._desk.browse(url, used_now)
            note = f"Opened {url}" + (f" in {used}." if used else ".")
        self._something_new(before)
        return self._after(note + " Check below what's there, for example whether the owner is already signed in.", 9 if url else 5, 0.9 if url else 0.5)

    def _something_new(self, before: dict[int, str], name: str = "") -> bool:
        """Wait until a new window or page is in front. name: what may have been there already."""
        began = time.monotonic()
        while (passed := time.monotonic() - began) < 12:
            windows = self._desk.windows()
            if windows and (before.get(windows[0].handle) != windows[0].title or passed > 2 and name and name.casefold() in windows[0].title.casefold()):
                return True
            time.sleep(0.2)
        return False

    def file(self, path: str) -> dict:
        before = {w.handle: w.title for w in self._desk.windows()}
        pool = ThreadPoolExecutor(1)
        reading = pool.submit(self._read, path)  # in the meantime: "open it" nearly always means "and tell me what's in it"
        self._desk.start(path)
        opened = self._something_new(before, Path(path).stem)
        note = "Opened the file on the owner's screen." if opened else "Windows is still opening the file; it comes to the screen in a few seconds."
        try:
            inside = reading.result(4)
        except Exception:  # a song, a video, or something without words
            inside = ""
        pool.shutdown(wait=False)
        if not inside:
            return self._after(note + " Check below that it's there." * opened, 5, 0.5)
        self._look(self._front())
        where = f"File: {Path(path).name}\nIn front now: {_short(self._window.title, 120)}\n"
        if isinstance(inside, dict):
            return {**inside, "note": note + " This is the picture itself. Tell the owner what you see in it.", "text": where + inside.get("text", "")}
        return {"note": note + " Below is what it says.", "text": where + inside[:MAX_TEXT]}

    def _running(self, what: str) -> dict | None:
        """The window of that app, if it is open."""
        name = _plain(what)
        for window in self._desk.windows():
            if name in (window.program, PROGRAMS.get(window.program), f"google {PROGRAMS.get(window.program)}", f"microsoft {PROGRAMS.get(window.program)}") or window.program not in PROGRAMS and name == _parts(window.title)[-1]:
                self._desk.activate(window)
                return self._after(f"{_short(what, 40)} was already open, so I brought it to the front: “{_short(window.title, 80)}”.", 2, 0.3)
        return None

    def _already(self, what: str, browser: str) -> dict | None:
        """The tab that has it open, if there is one. The owner doesn't want everything twice."""
        name = site_name(what)
        if not name:
            return None
        found = []
        for window in self._desk.windows():
            if window.program in PROGRAMS and (not browser or PROGRAMS[window.program] == browser):
                for tab in self._desk.tabs(window):
                    if any((part.replace(" ", "") + " ").startswith(name.replace(" ", "")) or part.split()[-1:] == [name] for part in _parts(tab.words)):
                        found.append((window, tab))
        if not found:
            return None
        # The one that is being used rather than a front page: "general - Acme - Slack" says more than "Slack".
        window, tab = max(found, key=lambda pair: (_plain(pair[1].words).split()[-1:] == [name] and len(_plain(pair[1].words).split()) > 1, pair[1].note == "selected", len(pair[1].words)))
        self._desk.activate(window)
        if tab.note != "selected":
            same = [t for t in self._desk.tabs(window) if t.words == tab.words]
            self._desk.click(*(same or [tab])[0].middle)
        others = [_short(t.words, 60) for _, t in found if t is not tab]
        return self._after(f"It was already open in {PROGRAMS[window.program].title()}, so I went to that tab: “{_short(tab.words, 80)}”."
                           + (" Other tabs that fit: " + " | ".join(others[:6]) + ". Click one of those if it's the better one." if others else ""), 4, 0.5)

    @staticmethod
    def _site(name: str) -> str:
        """The website of that name if there is one, else a search for it."""
        from urllib.parse import quote_plus

        host = f"www.{re.sub(r'[^a-z0-9-]', '', name.casefold())}.com"
        if " " not in name and len(host) > 8:
            try:
                socket.getaddrinfo(host, 443)
                return f"https://{host}"
            except OSError:
                pass
        return f"https://www.google.com/search?q={quote_plus(name)}"
