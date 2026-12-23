# Jarvis: a personal assistant that has to ask you first

Two separate programs:

| | Gate (`jarvis_gate`) | Brain (`jarvis_brain`) |
|---|---|---|
| Job | Holds your logins, does every action, asks you | Thinks, plans, talks |
| Runs as | You | A restricted account: `LOCAL SERVICE` on Windows, `_jarvis` on a Mac |
| Can change the rules | No, the code belongs to the administrator | No |

The brain can only send requests to the gate. There is no "approve" command on that connection.

## What it can do

| Area | Automatic | Asks you first |
|---|---|---|
| Telegram | Read and summarise unread chats | Send as you |
| YouTube | Stats and analytics | Upload, schedule, edit titles (one approval per batch) |
| Video | Transcribe, even out sound, cut silence, make captioned Shorts | |
| Files | Read your files, make new text files | Change, move, rename or delete files, open files with passwords or keys in their name |
| Computer | Watch a screen or the webcam live, click, type, scroll and open things in any app, look up how the PC is doing | Pay, order, send, post, delete, save over an existing file, install, security settings, commands, Shortcuts, AppleScript |
| Android | See the screen, open apps | Tap, swipe and type (one PIN for up to 8 hours) |
| iPhone | | Only through Apple Shortcuts you've made |
| Web | Search, weather, open pages | Open a very long address that could take something private along |

It also takes messages by voice, by dashboard and through your own Telegram bot, remembers facts, watches Telegram and runs daily tasks.
The complete rule list is `jarvis_gate/policy.py`. Anything not on it is refused.

## Windows: install it and talk

1. [Download JarvisSetup.exe](https://github.com/vikramchaudharyTS/API---Dark-Humour/raw/claude/focused-allen-7lr3gv/download/JarvisSetup.exe) and run it. Windows warns about an unknown publisher, because the file isn't signed. Choose *More info*, then *Run anyway*. Installing over an older version keeps your PIN and settings.
2. Choose a PIN in the window that opens.
3. Wait for the downloads. The window shows how far they are: the voice (0.2 GB), the hearing (0.7 GB) and his brain — a language model that fits your graphics card (3 to 17 GB). The engine that runs it comes with the installer, so there's nothing else to set up. Jarvis says hello when it is ready.
4. Talk.

You say **"Hey Jarvis"** only to start. After that you just talk, like on the phone. It waits when you pause to think, and stops when you talk over it. A cough, noise or "yeah, okay" doesn't stop it. After 30 quiet seconds (two minutes with the window open) it goes back to waiting for its name. Tapping the microphone in the window also starts a conversation.

| Say | What happens |
|---|---|
| anything | It answers or does it, and asks for your PIN on screen if it's important |
| "Stop", "never mind" | It stops what it's saying |
| "Shut up", "be quiet" | It goes silent and stays silent until you say "go ahead" |
| "That's all", "goodbye" | It goes back to sleep |
| "Stop everything" | Everything is refused until you type your PIN |

The cross only hides the window. The icon near the clock (maybe behind the ^ arrow) opens it again; right-click it to quit. Under the two lines at the top right you find the conversation, everything Jarvis did, and the settings: eleven voices to try, "Hey Jarvis" on or off, speaking on or off, and whether he may speak up on his own when you're nearby and it's quiet.

### His eyes and hands

| Say | What happens |
|---|---|
| "Watch my main screen", "watch my second screen" | He sees it live, until you say "stop watching". A small orb in the top right corner of that screen shows it, and the picture he gets is in his window |
| "Turn on the webcam", "how's my outfit?" | The same, through the webcam |
| "Open Netflix in Chrome, pick my profile and resume Friends" | He opens it, looks what's there, clicks, and goes on until it plays. If it's already open in a tab, he goes to that tab |
| "What's the latest thing I downloaded?", "sort this folder, newest first" | He looks in the folder, or in the File Explorer window you have open, in the order you see it |
| "Open that PDF", "what does it say?" | He opens it on your screen and reads it at the same time: PDF, Word, Excel, PowerPoint, pictures and text |
| "Put the PDFs in one folder", "throw away the old installers" | He shows you the full list of files first. Your PIN approves the whole list once. What he throws away goes to a dated folder you can get it back from |
| "Close the Slack tab", "open the Bluetooth settings", "what's using my memory?" | He closes only that tab, opens that page of Windows Settings, and tells you which programs use the most |

He just does everyday things: opening, looking, clicking, typing, searching. He asks for your PIN every time before he pays, orders, sends, posts, deletes, moves or renames files, saves over a file you already have, installs something, runs a command or changes a security setting. He goes by the real name of the button under the mouse. While the PC is locked he uses nothing on it without you.

Anyone in the room can ask him to open or look at something while the PC is unlocked. If you want to be asked for more, add it to `always_ask` in `gate.toml`, for example `always_ask = ["eyes.camera", "pc.open"]`.

 It can't recognise every button in every language, so keep an eye on him the first few times on a page about money. Turn it all off with `[screen]` and `[camera]` in `gate.toml`.

What he can't do: see a film in a protected player (Windows gives him a black picture there; the buttons work), or control programs that run as administrator.

Good to know:
- **A sleeping laptop can't hear you.** While plugged in, Jarvis stops it from falling asleep by itself, but closing the lid still does. Change that under *Control Panel > Power Options > Choose what closing the lid does*.
- **Anyone in the room can talk to it**, also while the PC is locked. They can't approve anything, but they could have it read something out. Set `when_locked = false` to prevent that.
- **Speed:** he measures how fast his brain is on your graphics card and takes a smaller one if it doesn't fit or is slow. *Settings > This PC* shows which one it is and how fast. *Copy report* there gives you what went wrong, if something did.
- **Games:** the language model stays in the graphics card's memory. Quit Jarvis if a game needs all of it. Voice and hearing use the processor.
- Until it hears "Hey Jarvis", sound stays in memory for about a second and is then gone. Nothing is recorded. What it hears never leaves the PC; only what it looks up goes to the search engines.
- **Languages:** it speaks English. It understands 25 European languages; for others, such as Hindi, set `language = "hi"` under `[voice]`.
- **Internet search** asks several public search engines at once, without an account. If they all refuse for a while, Wikipedia and the news are left; a [Brave Search key](https://brave.com/search/api/) in `gate.toml` makes it more reliable.
- For video work, also run `winget install Gyan.FFmpeg`.

| Settings | File |
|---|---|
| Accounts, folders, voice, screen control | `%LOCALAPPDATA%\JarvisGate\gate.toml` (quit and reopen Jarvis afterwards) |
| Model, personality, daily tasks, Claude or local | `C:\ProgramData\Jarvis\brain\brain.toml` (picked up by itself) |

Too slow? Set `local_model = "qwen3.5-4b"`. To use Claude for the hard thinking, set `mode = "hybrid"` and put `ANTHROPIC_API_KEY=...` in `brain.env` next to `brain.toml`.
Where this page says `python -m ...`, use `& "C:\Program Files\Jarvis\python\python.exe" -I -X utf8 -m ...` in PowerShell. The lock is on from the start, so you can skip "Switch on the real lock".

**Is it safe because it's local?** Local means *private*: what you say and your files don't leave the PC. It doesn't by itself mean *safe*, because a local model can also misunderstand you or be tricked by a text it reads. That's what the lock is for.

## Mac: try it in 10 minutes (pretend accounts)

`brew install python@3.13 ffmpeg-full`. Then, in this folder:

```bash
python3.13 -m venv .venv && source .venv/bin/activate
pip install -r requirements-gate.txt -r requirements-brain.txt
python -m jarvis_gate init            # choose a PIN
python -m jarvis_gate run --demo      # leave this open
```

In a second terminal:

```bash
source .venv/bin/activate
mkdir -p ~/.jarvis-brain && cp config/brain.example.toml ~/.jarvis-brain/brain.toml
ant auth login   # or set ANTHROPIC_API_KEY, ant CLI: https://platform.claude.com/docs/en/cli-sdks-libraries/cli/quickstart
python -m jarvis_brain
```

Open http://127.0.0.1:8765 and ask: "What's new on Telegram? Tell Ali I'll be there in 5 minutes."

For `hybrid` (the default) or `local` mode, get the engine once with `python -m jarvis_windows.model bin`; it downloads the model itself on first run (`local_model` picks the size: `qwen3.5-4b`, `qwen3.5-9b` or `qwen3.5-27b`). Without a local model, set `mode = "cloud"` in `brain.toml`.

| Mode | Who thinks | Where Telegram and file contents go |
|---|---|---|
| `hybrid` | Claude, plus the local model for private things | Stay on your computer |
| `cloud` | Claude | Anthropic |
| `local` | The local model | Stay on your computer |

Screenshots during screen or phone control, video transcripts and the output of commands you approve go to the main model in every mode.

## Connect your real accounts

On a Mac, settings are in `~/Library/Application Support/JarvisGate/gate.toml`; for Windows see above. Restart the gate without `--demo` afterwards.

**Phone remote.** Message @BotFather, `/newbot`, put the token under `[bot]`. Set `owner_id` to your Telegram id (the next step prints it). Send your bot `/start`.

**Telegram.** Get `api_id` and `api_hash` at https://my.telegram.org, fill in `[telegram]`, set `enabled = true`, run `python -m jarvis_gate login-telegram`.
Automating a personal account can get it limited or banned if it behaves like spam.

**YouTube.** In Google Cloud: new project, enable *YouTube Data API v3* and *YouTube Analytics API*, create an OAuth client of type *Desktop app*,
save it as `client_secret.json` next to `gate.toml`, set `enabled = true`, run `python -m jarvis_gate login-youtube`.
- YouTube locks API uploads as **private** until your project passes Google's [audit](https://developers.google.com/youtube/v3/guides/quota_and_compliance_audits), so scheduling won't work yet. Until then, let Jarvis make the Shorts and upload the files yourself in YouTube Studio. After the audit, set `audited = true`.
- There is a daily upload limit per project; see *Quotas* in Google Cloud. If a batch hits it, Jarvis tells you which videos didn't go up.
- While the consent screen is in "Testing", Google ends the login after 7 days.

**Screen.** `[screen] enabled = true`. On a Mac, also allow Python under System Settings > Privacy & Security > Accessibility and Screen Recording. Throw the mouse into a corner to abort.

**Android.** `brew install android-platform-tools` (Windows: `winget install Google.PlatformTools`), turn on USB debugging, `[phone] enabled = true`.

**Voice on a Mac.** `pip install -r requirements-voice.txt && pip install --no-deps openwakeword==0.4.0`, then `python -m jarvis_voice`. Say "Hey Jarvis". It can't approve anything by voice.

## Switch on the real lock (Mac)

Until now Jarvis ran as *your* user (`mode = "dev"`), so nothing technical stops it from changing the gate. The dashboard shows a red warning. For the real thing:

```bash
./deploy/install_macos.sh
```

It creates the restricted user, makes the code root-owned, starts both programs automatically, and the gate refuses to start if the lock wouldn't hold.
After it, brain settings are in `/var/jarvis`. Run it again to update the code. Check any time with `python -m jarvis_gate check-lock`.

## What the lock does and doesn't protect

It does: Jarvis can't approve its own requests, change what you saw before running it, swap a file after you approve, read Telegram login codes,
see its approval bot, or read your keys. One-tap approval turns itself off when Jarvis may have been controlling a screen, because it could tap the button.

It doesn't:
- **A yes is a yes.** An approved command, script or screen session can do whatever you can do. Read before approving, and don't approve what you don't understand.
- **On Windows, an approved command can also reach the gate's own data**: your settings, logins and the stored permissions. It still can't change the code. On a Mac a sandbox blocks this. So never approve a command that mentions `JarvisGate`.
- **Screen control is the riskiest switch.** It is always on. Jarvis can press anything on screen, including in apps where you're logged in. Buttons that pay, send or delete ask again, but he goes by their names, and a badly named button can slip through.
- **Don't save the PIN in a browser.** Autofill would fill it in for Jarvis too.
- **Messages and web pages can try to trick it.** He reads your files and opens pages without asking, so a page that fools him could learn small pieces of what he read. Treat a strange request as a warning sign, even if Jarvis explains it nicely.

`Stop everything` in the dashboard or `/stop` to the bot refuses all requests and removes all standing permissions. Resuming needs the PIN.

## Licences

| Part | From | Licence |
|---|---|---|
| "Hey Jarvis" | [openWakeWord](https://github.com/dscripka/openWakeWord) | CC BY-NC-SA 4.0: fine for yourself, not for a product you sell |
| Voice | [Pocket TTS](https://github.com/kyutai-labs/pocket-tts) by Kyutai | Program MIT, model and voices CC BY 4.0 |
| Hearing | [Parakeet TDT 0.6b v3](https://huggingface.co/nvidia/parakeet-tdt-0.6b-v3) by NVIDIA, converted by [istupakov](https://huggingface.co/istupakov/parakeet-tdt-0.6b-v3-onnx) | CC BY 4.0 |
| Noticing that you're finished | [Smart Turn](https://github.com/pipecat-ai/smart-turn) by Daily, code from [Pipecat](https://github.com/pipecat-ai/pipecat) | BSD 2-Clause (`licences/`) |
| Echo canceller | WebRTC, through [LiveKit](https://github.com/livekit/python-sdks) | BSD 3-Clause and Apache 2.0 |
| Weather | [Open-Meteo](https://open-meteo.com) | CC BY 4.0, free for non-commercial use |

## Tests

```bash
pip install pytest && python -m pytest tests
```

On every push, GitHub also builds the installer, installs it on a real Windows machine, attacks the lock from the AI's account, and talks with it through a virtual sound card (`tests/windows/`).
