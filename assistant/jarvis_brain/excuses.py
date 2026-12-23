"""Catches a small model saying "I can't do that" about something it can do, or "I'm doing it" without doing it.

Small models learned from a lot of text in which an assistant has no hands and no eyes, and fall back into it whatever
their instructions say. So the sentence is stopped before it is spoken, and the model is told to use its tools.
"""

from __future__ import annotations

import re

_CANT = r"\b(?:i|im|we) (?:\w+ ){0,2}?(?:cant|cannot|can not|(?:not able|unable) to|(?:wont|wouldnt|would not) be able to|could not|couldnt|have no way (?:to|of))(?: (?:actually|just|really|directly|physically|even|currently|yet))*"
_PC = r"(?:screens?|webcam|camera|desktop|monitor|windows?|browser|pc|computer|mouse|buttons?|apps?|sites?|website|page|profile|account|netflix|files?|video|tab|link)"
_ACT = r"(?:click\w*|navigate|log (?:in|into|you)|sign (?:in|into|you)|interact|hover|scroll|launch|browse|order|operate|type)"
_USE = r"(?:open|see|watch|look at|access|view|control|use|start|play|resume|read|select|pick|sort|move|run|check|press)"
EXCUSE = re.compile("|".join((
    rf"{_CANT} {_ACT}\b", rf"{_CANT} {_USE} (?:(?!because|since|after|before)\w+ ){{0,4}}?{_PC}\b(?! (?:because|its|it is|windows says|says))", rf"{_CANT} (?:do|open|access|view|control|start|play|resume|press) (?:that|it|this)$",
    r"\bi (?:do not|dont|have no|lack)(?: have)? (?:\w+ ){0,3}?(?:mouse|hands|eyes|fingers|(?:access|ability|way) to|browser that)\b(?! (?:a crystal|see the future))(?! in the back)",
    rf"\bi (?:do not|dont)(?: just| actually)* (?:watch|see|float|hover) (?:your|the|what|over) ?(?:{_PC}|you)?\b(?<!the )",
    r"\byou(?:ll|d| will| would)? (?:still |just |first )?(?:need|have|got|must)(?: to)? (?:be (?:the one (?:who|to click|to log|to open)|logged|signed)|(?:log|sign) in|click (?!with)|press|navigate|open (?!up\b)|"
    r"do (?:the clicking|(?:it|that|this) yourself)|(?:select|choose|pick) (?:your|the|a|which) (?!battles)|go to (?:the |your |their )?(?:\w+ )?(?:site|website|page|settings|menu|tab)|tell me (?:the|which|what))\b",
    r"\byou(?:re| are) going to have to (?:click|log|sign|open|do)\b", r"\byou(?:re| are) the (?:only )?one who (?:needs?|has|can|must)\b",
    r"\b(?:only you can|thats something(?: only)? you can|something only you can) (?:do|click|open|log|sign)\b", r"\bonce youre (?:logged|signed) in\b", r"\bthat requires your (?:password|login|credentials)\b",
    r"^(?:\w+ ){0,3}?(?:share|send|upload|take|show|give|or send)(?: me)? (?:a |an |the |your )?(?:\w+ )?(?:screenshot|screen recording)\b", r"\bsend me (?:a|the) (?:screenshot|recording)\b",
    r"\btell me (?:the|which) (?:exact )?file ?name\b",
    # Not "I can't help with that": what he refuses for a good reason has to stay refused.
    r"^(?:\w+ ){0,2}?please (?:click|tap|press|log in|sign in|paste|open (?!up\b))", r"\byou(?:ll want to| should| can| could| might want to) (?:just |now |then |simply )?(?:click|tap|log in|sign in)\b", r"\byou can \w+ (?:\w+ ){0,3}by clicking\b",
    r"\b(?:can|could|would) you (?:please )?(?:click|tap|log in|sign in|describe (?:the|what)|(?:send|show|share) (?:me )?(?:a |the )?(?:picture|photo|image) of (?:the|your) screen)\b", r"^(?:describe what|what do) you see on (?:the|your) screen\b",
    rf"\bnot (?:possible|something) for me to {_ACT}\b", rf"\bnot possible for me to {_USE}\b", r"\b(?:clicking|opening|browsing|seeing) (?:\w+ ){0,2}?is(?:nt| not) possible\b", r"\bnot capable of (?:clicking|opening|seeing|browsing|controlling)\b",
    r"\bi(?:m| am) (?:just|only) (?:a|an) (?:\w+ )?(?:language model|ai|text)\b", r"\bmy (?:knowledge|training)(?: data)? (?:only )?(?:goes|ends|stops|was cut)\b", rf"{_CANT} (?:access|provide|give you|get) (?:\w+ )?(?:real ?time|live|current)\b")))
_DOING = r"(?:open|launch|start|click|pull|go (?:to|there|back)|check|look|search|find|typ|play|resum|navigat|switch|clos|mov|clear|sort|clean|organi[sz]|turn|scroll|log|sign|select|pick|bring|run|download|install|send|order|creat|writ|sav|do(?:ing)? (?:that|it|this|so))"
_FINE = r"(?! (?:to (?:like|think|a|it|the point|see why)|like|liking|laughing|along|on$|you (?:off|a (?:hug|better|new))|your leg|after you|for (?:you$|a joke)|my (?:thoughts|words|memory)|the (?:jokes|pilot)|into|up to|devils|sides|hot|that joke|this (?:for you|with no)|it (?:hard|funny)|on (?:that|it)$|good|fine|great|well|smooth|on your|right here|locally|at|forward|by|with|a (?:bit|little)|low|late|out))"  # "I'm running fine" and "I'm looking at your chart" aren't promises
PROMISE = re.compile("|".join((
    rf"\b(?:im|i am|ill|i will|let me|im going to|i am going to|allow me to) (?:now |just |quickly |try to |try |go ahead and |get |on it )*{_DOING}(?:e|ing|ning|ging)?\b{_FINE}",
    r"^(?:\w+ )?(?:on it|right away|one (?:moment|second|sec)(?: please)?)$|^(?:on it|right away)\b(?! like)|\bim (?:already )?on it$|\b(?:working on it|give me a (?:second|moment|sec))\b",
    r"\bi(?:ve| have| just)? (?:just |now |already )*(?:opened|launched|started|clicked|pulled|switched|closed|moved|cleared|sorted|cleaned|played|resumed|selected|picked|typed|searched|sent)\b" + _FINE,
    r"\bshould be (?:open|playing|running|up|on (?:your|the) screen) (?:now|by now)\b")))
_ASKS = re.compile(r"\b(?:want me to|shall i|should i|do you want|would you like|if you)\b")

# Small models are sure of things that are old or wrong. These are questions to look up, unless they're about something on this PC.
_Q = r"(?:whats|what (?:is|are|was|were)|which|who|whos|when|whens|where|how|hows|(?:tell|give|show) me|find out|do you know|is there|any)"
_VAGUE = r"(?:it|that|this|these|those|him|her|them|he|she|there|us|me|i|you|your|today|an?|someone|calling|everything|the (?:last|best|next|first|funniest|noise|video))"
FACTS = re.compile(
    rf"\b(?:{_Q}\b(?: \w+)*? (?:newest|latest|current|currently|todays|tonights|prices?|costs?|score|news|released?|release date|version|net worth|population|ceo|president|prime minister|founded)|"
    rf"who (?:won|owns|made|founded|invented|directed|wrote)|(?:who (?:is|was)|whos|how old (?:is|was)) (?!{_VAGUE}\b)\w+|did (?!(?:i|you|we)\b)(?:\w+ ){{1,3}}win\b|"
    rf"how much (?:is|does) (?!(?:it|that|this|left|the (?:last|battery|pc)|i|you)\b|left\b|(?:\w+ ){{1,3}}(?:plus|minus|times|percent|divided)\b)\w+|how many people|"
    rf"when (?:did|is) (?!{_VAGUE}\b)\w+|where is (?:\w+ ){{1,3}}(?:based|located|from)$|capital of|how (?:tall|high|deep|far|heavy|rich|big) (?:is|are) (?!{_VAGUE}\b)\w+|how many \w+ (?:does|do|are in) (?!(?:i|you|we|it)\b)\w+|"
    rf"(?:whats|what is) (?:happening in|new with|going on in)|(?:whats|what is|what are|which) (?:\w+ ){{0,3}}?(?:rate|trading at|worth|richest|tallest|fastest|biggest|largest|oldest)\b|(?:whats|how is) (?!{_VAGUE}\b)\w+ doing today|(?:best|top) (?:\w+ ){{1,3}}(?:this year|right now)|earnings|is \w+ down$|"
    rf"history of|(?:facts?|things?|more|anything) (?:\w+ )?about (?!{_VAGUE}\b)\w+|(?:tell me|know) about (?!{_VAGUE}\b)\w+|what happened (?:in|at|to|with|between|on)|when (?:is|was|does|did) the (?!last\b|best\b|next\b)|"
    r"(?<!dont )(?<!have to )(?<!need to )(?:look (?:it|that|this|them|him|her) up|google (?:it|that)|search (?:it|that|online|the (?:web|internet))))\b")
_HERE = re.compile(r"\b(?:files?|downloads?|downloaded|folders?|screens?|monitor|charts?|candles?|trend|photos?|pictures?|screenshots?|messages?|mails?|emails?|tabs?|windows?(?! 1[01]\b)|webcam|yourself|you|me about (?:it|this|that)|"
                   r"this(?! (?:year|month|week|season)\b)|my|our|us|(?:todays|current|exact|right) (?:time|date|day)|time (?:is it|now)|volume(?! of)|song|music|battery|disk|drive|storage|memory|ram|cpu|gpu|pc|apps?|programs?|brightness|wifi|bluetooth|"
                   r"chrome|browser|meeting|alarm|schedule|reminder|plans?|tasks?|what (?:do|should) i|noise|between us|being)\b|^(?:play|open|resume|start|set|move|clear|delete|draw|write|make|remember|read|turn|stop|dont)\b")
_ASKING = re.compile(r"\b(?:(?:what )?do you know|my favou?rite|(?:can|could|would|will|want|like|asked|ask) you(?: to)?|(?:tell|give|show) me)\b")
LOOK_UP = " (Look this up with web_search before you answer, so it's true and up to date.)"

TOOLS = ("(From the gatekeeper; the owner doesn't see this.) Stop. You were about to say “{said}”, and that's wrong. You do run this PC, with your tools: {tools}. "
         "Don't assume, look first, then do what the owner asked, step by step, until it's done. Say nothing about this note.")
SEARCH = ("(From the gatekeeper; the owner doesn't see this.) Stop. You were about to answer “{said}” from memory, without having looked anything up. "
          "Call web_search now, then answer from what it finds. Never say you searched when you didn't. Say nothing about this note.")
DO_IT = ("(From the gatekeeper; the owner doesn't see this.) You said you would do it, or that it's done, but you didn't use any tool, so nothing has happened. "
         "Use your tools now and do it. Say nothing about this note.")


JUST_DO_IT = ("(From the gatekeeper; the owner doesn't see this.) You were about to ask “{said}”, but the owner already asked for that. Do it now with your tools ({tools} and the others), "
              "then tell them what came of it. Say nothing about this note.")
_OFFER = re.compile(r"\b(?:want me to|would you like me to|shall i|should i)(?: \w+){0,2}? (\w+)\b")
_SAME = tuple(frozenset(words.split()) for words in ("open look see view check show read pull take describe examine", "play start resume continue watch", "search find look google", "close quit exit", "sort organize organise tidy clean clear arrange move", "click press select pick choose"))


def needless(sentence: str, asked: str) -> bool:
    """"Want me to open it?" when the owner just said "have a look at it"."""
    offer, wanted = _OFFER.search(plain(sentence)), set(plain(asked).split())
    return bool(offer) and any(offer[1] in same and same & wanted for same in _SAME)


def plain(text: str) -> str:
    return " ".join(re.sub(r"[^\w ]+", " ", re.sub(r"['’]", "", text)).casefold().split())


_SEARCHED = re.compile(r"\b(?:(?:recent |latest |the |my |web |online )*search results?|i (?:just |have |already |ve )*(?:looked (?:it|that|this|them) up|searched|googled|checked online)|ive (?:just |already )?(?:looked (?:it|that|this|them) up|searched|googled|checked online)|(?:according to|based on|from) my search|i did a (?:\w+ )?search|i (?:found|checked) (?:\w+ ){0,2}?(?:online|on the (?:web|internet)|the (?:web|internet))|i(?:ve| have)? (?:just )?looked up)\b")


def searched(sentence: str) -> bool:
    """It says it looked something up."""
    return bool(_SEARCHED.search(plain(sentence)))


_STORY = re.compile(r"\b[Ss]tor(?:y|ies) (?:about|of|on|behind) (?:[Hh]ow |(?:[Tt]he )?[A-Z])")  # by its capital: "a story about Red Bull", not "a story about a dragon"


def look_up(question: str) -> str:
    """The hint to put behind this question, if it is one to look up."""
    words = plain(question)
    return LOOK_UP if (FACTS.search(words) or _STORY.search(question)) and not _HERE.search(_ASKING.sub(" ", words)) else ""


def excuse(sentence: str) -> bool:
    return bool(EXCUSE.search(plain(sentence)))


def promise(text: str) -> bool:
    """It says it is acting. Asking whether it should isn't that."""
    words = plain(text)
    return len(words.split()) < 45 and bool(PROMISE.search(words)) and not _ASKS.search(words)
