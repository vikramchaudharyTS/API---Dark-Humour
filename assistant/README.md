# Jarvis: a personal assistant that has to ask you first

Two separate programs:

| | Gate (`jarvis_gate`) | Brain (`jarvis_brain`) |
|---|---|---|
| Job | Holds your logins, does every action, asks you | Thinks, plans, talks |
| Runs as | You | Its own restricted user, `_jarvis` |
| Can change the rules | No, the code belongs to root | No |

The brain can only send requests to the gate. There is no "approve" command on that connection.

## What it can do

| Area | Automatic | Asks you first |
|---|---|---|
| Telegram | Read and summarise unread chats | Send as you |
| YouTube | Stats and analytics | Upload, schedule, edit titles (one approval per batch) |
| Video | Transcribe, even out sound, cut silence, make captioned Shorts | |
| Files | Read allowed folders, write in its workspace | Everything else, and moving to trash |
| Computer | | Apps, links, Shortcuts, AppleScript, commands, mouse and keyboard |
| Android | | See the screen, tap, type, open apps |
| iPhone | | Only through Apple Shortcuts you've made |
| Web | Search, open found pages | Open any other address |

It also takes messages by voice, by dashboard and through your own Telegram bot, remembers facts, watches Telegram and runs daily tasks.
The complete rule list is `jarvis_gate/policy.py`. Anything not on it is refused.

## Try it in 10 minutes (pretend accounts)

macOS: `brew install python@3.13 ffmpeg-full`. Then, in this folder:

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

For the default `hybrid` mode, install [Ollama](https://ollama.com) and `ollama pull qwen3.5:27b`, or a smaller
[model with tool support](https://ollama.com/search?c=tools) if you have less than about 32 GB. Without a local model, set `mode = "cloud"` in `brain.toml`.

| Mode | Who thinks | Where Telegram and file contents go |
|---|---|---|
| `hybrid` | Claude, plus the local model for private things | Stay on your computer |
| `cloud` | Claude | Anthropic |
| `local` | The local model | Stay on your computer |

Screenshots during screen or phone control, video transcripts and the output of commands you approve go to the main model in every mode.
Screen control needs Claude, so it isn't available in `local` mode.

## Connect your real accounts

Settings are in `~/Library/Application Support/JarvisGate/gate.toml`. Restart the gate without `--demo` afterwards.

**Phone remote.** Message @BotFather, `/newbot`, put the token under `[bot]`. Set `owner_id` to your Telegram id (the next step prints it). Send your bot `/start`.

**Telegram.** Get `api_id` and `api_hash` at https://my.telegram.org, fill in `[telegram]`, set `enabled = true`, run `python -m jarvis_gate login-telegram`.
Automating a personal account can get it limited or banned if it behaves like spam.

**YouTube.** In Google Cloud: new project, enable *YouTube Data API v3* and *YouTube Analytics API*, create an OAuth client of type *Desktop app*,
save it as `client_secret.json` next to `gate.toml`, set `enabled = true`, run `python -m jarvis_gate login-youtube`.
- YouTube locks API uploads as **private** until your project passes Google's [audit](https://developers.google.com/youtube/v3/guides/quota_and_compliance_audits), so scheduling won't work yet. Until then, let Jarvis make the Shorts and upload the files yourself in YouTube Studio. After the audit, set `audited = true`.
- There is a daily upload limit per project; see *Quotas* in Google Cloud. If a batch hits it, Jarvis tells you which videos didn't go up.
- While the consent screen is in "Testing", Google ends the login after 7 days.

**Screen.** `[screen] enabled = true`, then allow Python under System Settings > Privacy & Security > Accessibility and Screen Recording. Throw the mouse into a corner to abort.

**Android.** `brew install android-platform-tools`, turn on USB debugging, `[phone] enabled = true`.

**Voice.** `pip install -r requirements-voice.txt`, then `python -m jarvis_voice`. It can't approve anything by voice.

## Switch on the real lock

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
- **Screen control is the riskiest switch.** During it, Jarvis can press anything on screen, including in apps where you're logged in. Keep it short.
- **Don't save the PIN in a browser.** Autofill would fill it in for Jarvis too.
- **Messages can try to trick it.** Treat a strange request as a warning sign, even if Jarvis explains it nicely.

`Stop everything` in the dashboard or `/stop` to the bot refuses all requests and removes all standing permissions. Resuming needs the PIN.

## Tests

```bash
pip install pytest && python -m pytest tests
```
