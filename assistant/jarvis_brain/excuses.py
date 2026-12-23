"""Catches a small model saying "I can't do that" about something it can do, or "I'm doing it" without doing it.

Small models learned from a lot of text in which an assistant has no hands and no eyes, and fall back into it whatever
their instructions say. So the sentence is stopped before it is spoken, and the model is told to use its tools.
"""

from __future__ import annotations

import re

_CANT = r"\b(?:i|we) (?:\w+ ){0,2}?(?:cant|cannot|can not|(?:am|m) (?:not able|unable) to|wont be able to|have no way (?:to|of))\b"
_DO = (r"(?:click\w*|navigat\w*|log\w*|sign\w*|control\w*|interact\w*|press\w*|typ(?:e|ing)|scroll\w*|open\w*|launch\w*|start\w*|see(?:ing)?|watch\w*|look\w*|access\w*|view\w*|hover\w*|float\w*|"
       r"sort\w*|play\w*|resum\w*|operat\w*|order\w*|plac(?:e|ing)|mov(?:e|ing)|read\w*|use|do (?:that|it|this|the)|pick\w*|select\w*|browse|run|perform|check)")
EXCUSE = re.compile("|".join((
    rf"{_CANT}(?: \w+){{0,6}}? {_DO}\b",
    r"\bi (?:do not|dont) (?:\w+ )?have (?:a |an |any |the )?(?:\w+ )?(?:mouse|hands?|browser|way|ability|access|eyes|camera|screen|fingers|tools?)\b",
    r"\bi (?:do not|dont) (?:just |actually )?(?:watch|see|float|hover)\b",
    r"\byou(?:ll| will)? (?:still |just |first )?(?:need|have|got) to (?:be (?:the one|logged|signed)|log|sign|click|open|do (?:it|that|the|this)|select|choose|pick|press|navigate|go to|start|tell me (?:the|which|what)|take)\b",
    r"\byou(?:re| are) going to have to\b", r"\byou(?:re| are) the (?:only )?one who\b", r"\b(?:only you can|something only you|thats something you)\b", r"\bonce youre (?:logged|signed) in\b",
    r"\b(?:requires?|needs?|without) your (?:password|login|credentials)\b",
    r"\b(?:share|send|upload|take|show|give)(?: me)? (?:a |an |the |your )?(?:\w+ )?(?:screenshot|recording|screen recording)\b", r"\btell me (?:the|which) (?:exact )?file ?name\b")))
_DOING = r"(?:open|launch|start|click|pull|go (?:to|there|back)|check|look|search|find|typ|play|resum|navigat|switch|clos|mov|clear|sort|clean|organi[sz]|turn|scroll|log|sign|select|pick|bring|run|download|install|send|order|creat|writ|sav|do(?:ing)? (?:that|it|this|so))"
_FINE = r"(?! (?:good|fine|great|well|smooth|on your|right here|locally|at|forward|by|with))"  # "I'm running fine" and "I'm looking at your chart" aren't promises
PROMISE = re.compile("|".join((
    rf"\b(?:im|i am|ill|i will|let me|im going to|i am going to|allow me to) (?:now |just |quickly |try to |try |go ahead and |get |on it )*{_DOING}\w*\b{_FINE}",
    r"\b(?:on it|working on it|right away|give me a (?:second|moment|sec)|one moment)\b",
    r"\bi(?:ve| have| just)? (?:just |now |already )*(?:opened|launched|started|clicked|pulled|switched|closed|moved|cleared|sorted|cleaned|played|resumed|selected|picked|typed|searched|sent)\b",
    r"\bshould be (?:open|playing|running|up|on (?:your|the) screen) (?:now|by now)\b")))
_ASKS = re.compile(r"\b(?:want me to|shall i|should i|do you want|would you like|if you)\b")

TOOLS = ("(From the gatekeeper; the owner doesn't see this.) Stop. You were about to say “{said}”, and that's wrong. You do run this PC, with your tools: {tools}. "
         "Don't assume, look first, then do what the owner asked, step by step, until it's done. Say nothing about this note.")
DO_IT = ("(From the gatekeeper; the owner doesn't see this.) You said you would do it, or that it's done, but you didn't use any tool, so nothing has happened. "
         "Use your tools now and do it. Say nothing about this note.")


def plain(text: str) -> str:
    return " ".join(re.sub(r"[^\w ]+", " ", re.sub(r"['’]", "", text)).casefold().split())


def excuse(sentence: str) -> bool:
    return bool(EXCUSE.search(plain(sentence)))


def promise(text: str) -> bool:
    """It says it is acting. Asking whether it should isn't that."""
    words = plain(text)
    return len(words.split()) < 45 and bool(PROMISE.search(words)) and not _ASKS.search(words)
