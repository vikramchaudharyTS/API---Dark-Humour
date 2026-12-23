"""Understands when you want Jarvis to look at something: "watch my second screen", "how's my outfit, look through the webcam".

Done here and not left to the language model, because a small one sometimes answers that it can't see.
"""

from __future__ import annotations

import re

_SOFT = (r"(?:(?:ok|okay|alright|all right|well|and|so|now|then|please|hey|jarvis|yes|yeah|no|just|also|can you|could you|will you|would you|can|i want you to|i need you to|"
         r"id like you to|you can|you should|go ahead and|lets|start|keep|constantly|always|actually|bro|man) )*")
_WHICH = r"(?P<which>primary|main|first|1st|laptop|secondary|second|2nd|other|external|big)"
_SCREEN = rf"(?:(?:my|the|this|that|your) )?(?:{_WHICH} )?(?:computer |pc |laptop |desktop |whole |entire |live )*(?:screen|monitor|display)"
_WEBCAM = r"(?:(?:my|the|your) )?(?:web ?cam(?:era)?|camera)"
_LATER = r"(?: (?:now|live|right now|please|for me|with me|constantly|all the time|in real time|and (?:see|watch|tell me) what im doing|while i work|jarvis|one|instead|again|on|bro|man))*"
_LOOK = (r"(?:watch(?:ing)?|look(?:ing)? (?:at|on|over)|see(?:ing)?|check(?: out)?|view|monitor|follow|observe|hover over|analy[sz]e|keep an eye on|keep your eyes? on|"
         r"(?:go|switch|move|come|jump|change|hop)(?: over| back)? (?:to|on|onto))")

SCREEN = re.compile(rf"{_SOFT}{_LOOK} {_SCREEN}{_LATER}")
SCREEN_NAMED = re.compile(rf"{_SOFT}(?:(?:its|it is|thats|i mean|i meant|on|not that one) )*(?:my|the|a) {_WHICH} (?:screen|monitor|display|(?P<one>one)){_LATER}")
WEBCAM = re.compile(rf"{_SOFT}(?:(?:open|turn on|switch on|start|use|access|activate|look through|see through|watch through|watch|check|(?:go|switch)(?: over| back)? to) {_WEBCAM}"
                    rf"|(?:turn|switch) {_WEBCAM} on|(?:look at|watch|see) me(?: (?:through|on|with|in|over|from) {_WEBCAM})?){_LATER}")
STOP = re.compile(rf"{_SOFT}(?:(?:stop|quit|dont|do not) (?:watch(?:ing)?|look(?:ing)?|see(?:ing)?|spy(?:ing)?|monitor(?:ing)?|record(?:ing)?)(?: (?:at|on|through|over))?(?: (?:me|it|{_SCREEN}|{_WEBCAM}))?"
                  rf"|(?:turn|switch|shut) off {_WEBCAM}|(?:turn|switch|shut) {_WEBCAM} off|close {_WEBCAM}|close your eyes|(?:(?:stop|end|close)|(?:turn|switch|shut) off) (?:the |your |my )?(?:eyes|(?:live |screen )?(?:view|feed))){_LATER}")

# In a longer sentence, only when it's clearly something for Jarvis to do.
IN_SCREEN = re.compile(rf"\b(?:look at|watch|see|check|analy[sz]e|read|whats(?: this| that)?(?: \w+)? on|what is(?: this| that)?(?: \w+)? on|what do you (?:see|think)(?: \w+){{0,4}} on) {_SCREEN}\b"
                       r"|\b(?:can|do) you see what im (?:doing|working on|looking at)|\bwhat am i (?:doing|looking at)\b|\blook at what im doing")
IN_WEBCAM = re.compile(rf"\b(?:look|see|check|watch)(?: at)?(?: me)?(?: \w+){{0,3}} (?:through|with|on|in|from) {_WEBCAM}|\b(?:open|turn on|use|start) {_WEBCAM}\b"
                       r"|\b(?:hows|how is|how does|how do|what do you think (?:of|about)|look at|check(?: out)?|rate) (?:my|this) (?:\w+ )?(?:outfit|fit|clothes|shirt|jacket|hair|haircut|shoes|look)\b|\bhow do i look\b|\bwhat am i (?:wearing|holding)\b|\b(?:can|do) you see me\b")
_NOT_FOR_HIM = {"i", "ive", "we", "they", "he", "she", "it", "who", "didnt", "never", "dont", "not"}

SECOND = {"secondary", "second", "2nd", "other", "external", "big"}


def wanted(words: str, watching: bool = False) -> tuple[str, bool]:
    """(source, nothing else was asked). words: lower case without punctuation. source: "primary", "secondary", "camera",
    "screen" (whichever: you didn't say), "off", or "" when it isn't about looking. watching: he already is, so
    "the second one" means a screen."""
    if STOP.fullmatch(words):
        return "off", True
    if WEBCAM.fullmatch(words):
        return "camera", True
    found = SCREEN.fullmatch(words) or SCREEN_NAMED.fullmatch(words)
    if found and (watching or not found.groupdict().get("one")):
        return _which(found), True
    for pattern in (IN_SCREEN, IN_WEBCAM):
        for found in pattern.finditer(words):
            before = words[:found.start()].split()[-3:]
            if "you" in before or not _NOT_FOR_HIM & set(before):
                return "camera" if pattern is IN_WEBCAM else _which(found), False
    return "", False


def _which(found: re.Match) -> str:
    name = found.groupdict().get("which")
    return "screen" if not name else "secondary" if name in SECOND else "primary"
