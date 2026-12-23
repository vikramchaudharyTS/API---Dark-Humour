import pytest

from jarvis_brain.excuses import excuse, look_up, needless, promise, searched


@pytest.mark.parametrize("said", [  # all of these he really said
    "I can open Netflix, but I can't log into your",
    "I can open the site, but I can't log into your Netflix account or access your unofficial profiles—that requires your password.",
    "Once you're logged in, you can tell me which episode you want to resume.",
    "Netflix is open. You'll need to log in to find Friends.",
    "I can see the homepage, but I can't actually click around or log into your unofficial profile—that's something only you can do since it's your account.",
    "I can't log in, click buttons, or navigate your Netflix account.",
    "I don’t have a browser that can interact with sites the way you do.",
    "You need to do the clicking.",
    "You’re the one who needs to open that window and pick your profile.",
    "Because I don't have a physical mouse or a brain that can actually click buttons inside your browser window.",
    "I can't access your webcam directly for privacy and security reasons.",
    "I can't see live video from your webcam.",
    "I can't just hover over your window and read it like that.",
    "I don't just watch your screen without you opening something for me to look at.",
    "I can't sort the files by date in my head just by looking at the names.",
    "Just tell me the name of the chart, or send me a screenshot.",
    "I cannot order cigarettes or other regulated items for you.",
])
def test_excuses_are_caught(said):
    assert excuse(said)


@pytest.mark.parametrize("said", [
    "Friends is playing now, season three, episode two.", "I can't believe they were on a break.", "I don't think that's a good trade.", "You need to see this, it's hilarious.", "I couldn't find Friends on the first page, so I searched for it.",
    "Your card ends in four two.", "I can see you're on the chart, and the last candle is a hammer.", "Yes, I can click that for you.", "I don't have a favourite, but the pilot is great.",
])
def test_normal_talk_is_left_alone(said):
    assert not excuse(said)


@pytest.mark.parametrize("said,yes", [
    ("I am launching Chrome for you now. Give me a second while I get it open.", True), ("Alright, let me try opening Nasdaq directly.", True), ("Chrome should be open now.", True), ("I opened it for you right away.", True), ("I will open Telegram for you now.", True),
    ("I can open an app called Chrome for you. You want me to launch it now?", False), ("Python is a programming language.", False), ("I love how that episode ends.", False), ("Shall I open it?", False),
    ("I'll go by your words.", False), ("I'm running good. Ready when you are.", False), ("I'm doing great, thanks!", False), ("I'm looking at your chart, and that last candle is a hammer.", False), ("I'll do that now.", True), ("Let me check that for you.", True),
])
def test_promises_without_doing(said, yes):
    assert promise(said) is yes


@pytest.mark.parametrize("question,yes", [
    ("What is the newest version of Python?", True), ("Could you tell me some interesting facts about Red Bull?", True), ("Tell me an interesting story about Red Bull", True), ("Who won the match yesterday?", True), ("What's the price of Bitcoin?", True),
    ("What's the latest file I downloaded?", False), ("How are you?", False), ("Open Netflix in Chrome", False), ("Tell me about yourself", False), ("What is this on my screen?", False), ("Which is the newest chart in my downloads folder?", False), ("What day is it today?", False),
])
def test_questions_to_look_up(question, yes):
    assert bool(look_up(question)) is yes


@pytest.mark.parametrize("sentence,asked,yes", [
    ("Want me to open it for you?", "What's the latest thing I downloaded? Have a look at it.", True), ("Do you want me to start it playing?", "resume my Friends episode", True), ("Shall I search for something?", "Open Chrome", False),
    ("Want me to say something in the channel?", "Open Slack.", False), ("Would you like me to close it?", "open Notepad", False), ("I opened it.", "open it", False),
])
def test_asking_whether_to_do_what_was_just_asked(sentence, asked, yes):
    assert needless(sentence, asked) is yes


@pytest.mark.parametrize("sentence,yes", [
    ("I found that information in recent search results showing it was released earlier this year.", True), ("I looked it up and it's 3.14.", True), ("I've searched for it.", True), ("According to my search, it's 3.14.", True),
    ("Want me to look it up?", False), ("Let me look that up.", False), ("You could search the results page.", False), ("I found it in your Downloads.", False),
])
def test_saying_it_searched(sentence, yes):
    assert searched(sentence) is yes


def test_being_told_to_look_it_up():
    assert look_up("What about the weather on Mars, look it up.") and look_up("Can you google that?") and not look_up("Look at my screen.")


@pytest.mark.parametrize("question", [
    "how are you", "what's the current time", "What's the current date?", "tell me a joke", "tell me about yourself", "tell me a story", "Tell me a story about a dragon", "I have good news", "play the latest episode of Friends",
    "how much is 12 times 12", "what happened", "don't look it up", "what do you think about my chart", "What's currently using the most memory?", "which apps are open right now", "what's the current volume", "how much is left on the C drive", "who are you",
])
def test_ordinary_talk_isnt_looked_up(question):
    assert not look_up(question)


@pytest.mark.parametrize("question", ["Who won the World Cup?", "how old is Elon Musk", "what's the price of bitcoin", "who is the current prime minister of India", "did India win yesterday", "Tell me the story of how the pyramids were built", "tell me about Red Bull", "what's the volume of Bitcoin today, look it up"])
def test_facts_are_looked_up(question):
    assert look_up(question)


@pytest.mark.parametrize("sentence", [
    "You need to take a break.", "I can't wait to watch it with you.", "I don't see why not.", "Only you can decide that.", "I can't pick a favourite.", "Netflix needs your password, what is it?", "I don't see any support below that level.",
    "I'm running a bit hot today.", "You have to see this one.",
])
def test_normal_answers_are_left_alone(sentence):
    assert not excuse(sentence) and not promise(sentence)


@pytest.mark.parametrize("question", "when did Red Bull start|where is Red Bull based|what is the capital of Australia|is Netflix down|when is Diwali|how tall is the Eiffel Tower|how many employees does Apple have|what do you know about Red Bull|"
                         "give me some interesting story on Red Bull|What's new with OpenAI|what are the best laptops this year|what's Nvidia trading at|tell me about my favourite company Red Bull".split("|"))
def test_more_facts_are_looked_up(question):
    assert look_up(question)


@pytest.mark.parametrize("sentence", "Please click on your profile.|You should click on your profile.|You'll want to click the profile.|You can open it by clicking the icon.|Can you click on your profile for me?|Could you send me a picture of the screen?|"
                         "What do you see on the screen?|I'm not capable of clicking.|It's not possible for me to open apps.|My knowledge only goes up to 2023.|I can't directly access real-time data.|I'm just a language model, so no clicking for me.".split("|"))
def test_more_excuses_are_caught(sentence):
    assert excuse(sentence)


@pytest.mark.parametrize("sentence", ["I can't help with that.", "I won't do that.", "That's not something I can do.", "I can't open it because the file is damaged.", "I can't access that folder; Windows says permission denied."])
def test_a_real_no_stays_a_no(sentence):
    """He is only pushed to use his hands and eyes, never to do what he refuses."""
    assert not excuse(sentence)


@pytest.mark.parametrize("sentence", "I'll find you a better joke next time.|I just started liking that show.|I'm sorting my thoughts.|I'm looking for a joke that lands.|I'll look after you.|I'm pulling your leg.|I'd buy it right away.|One moment you're up, the next you're down.|I'm sold on it.".split("|"))
def test_a_way_of_speaking_isnt_a_promise(sentence):
    assert not promise(sentence)


@pytest.mark.parametrize("sentence", "On it.|Right away.|One moment.|I'm on it.|I'll open Netflix now.|I'm looking for the file.|I've opened Chrome.|Let me check that.|I'm searching the web.|Give me a second.|I'll find it.|I'm sorting your downloads.".split("|"))
def test_a_promise_is_a_promise(sentence):
    assert promise(sentence)
