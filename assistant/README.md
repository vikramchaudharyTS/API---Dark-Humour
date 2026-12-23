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
| Files | Read allowed folders, write in its workspace | Everything else, and moving to trash |
| Computer | | Apps, links, Shortcuts, AppleScript, commands, mouse and keyboard |
| Android | | See the screen, tap, type, open apps |
| iPhone | | Only through Apple Shortcuts you've made |
| Web | Search, open found pages | Open any other address |

It also takes messages by voice, by dashboard and through your own Telegram bot, remembers facts, watches Telegram and runs daily tasks.
The complete rule list is `jarvis_gate/policy.py`. Anything not on it is refused.

## Windows: install it and say "Hey Jarvis"

1. Run `JarvisSetup.exe`. To get it, open the newest green *Jarvis* run under this repository's **Actions** tab and download *JarvisSetup* under Artifacts, or build it with `deploy/windows/build.sh`.
   Windows warns about an unknown publisher, because the file isn't signed. Choose *More info*, then *Run anyway*.
2. Choose a PIN in the window that opens.
3. Wait for the downloads. The window shows the progress: speech recognition (about 500 MB), Ollama, and a language model that fits your graphics card.
4. Say **"Hey Jarvis"**, wait for the two notes or just keep talking: *"Hey Jarvis, what's in my Videos folder?"*

It starts with Windows and sits near the clock (maybe behind the ^ arrow). Click the icon to open it; right-click for *Talk now*, microphone off, and *Stop everything*.

| Say | What happens |
|---|---|
| "Hey Jarvis" + anything | It does it, or asks for your PIN on screen if it's important |
| "Hey Jarvis, never mind" | It stops talking or forgets the question |
| "Hey Jarvis, stop everything" | Everything is refused until you type your PIN |

Good to know:
- **A sleeping laptop can't hear you.** While plugged in, Jarvis stops it from falling asleep by itself, but closing the lid still does. Change that under *Control Panel > Power Options > Choose what closing the lid does*.
- **Anyone in the room can talk to it**, also while the PC is locked. They can't approve anything, but they could have it read something out. Set `when_locked = false` to prevent that.
- **Games:** the language model uses the graphics card's memory while it answers and for five minutes after. Listening itself uses only a little of the processor.
- Until it hears "Hey Jarvis", sound stays in memory for about a second and is then gone. Nothing is recorded or sent anywhere.
- For video work, also run `winget install Gyan.FFmpeg`.

| Settings | File |
|---|---|
| Accounts, folders, voice, screen control | `%LOCALAPPDATA%\JarvisGate\gate.toml` (quit and reopen Jarvis afterwards) |
| Model, personality, daily tasks, Claude or local | `C:\ProgramData\Jarvis\brain\brain.toml` (picked up by itself) |

Too slow? Set `local_model = "qwen3.5:4b"`. To use Claude for the hard thinking, set `mode = "hybrid"` and put `ANTHROPIC_API_KEY=...` in `brain.env` next to `brain.toml`.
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
- **Screen control is the riskiest switch.** During it, Jarvis can press anything on screen, including in apps where you're logged in. Keep it short.
- **Don't save the PIN in a browser.** Autofill would fill it in for Jarvis too.
- **Messages can try to trick it.** Treat a strange request as a warning sign, even if Jarvis explains it nicely.

`Stop everything` in the dashboard or `/stop` to the bot refuses all requests and removes all standing permissions. Resuming needs the PIN.

## Licences

The "Hey Jarvis" model comes from [openWakeWord](https://github.com/dscripka/openWakeWord) under CC BY-NC-SA 4.0: fine for yourself, not for a product you sell.

## Tests

```bash
pip install pytest && python -m pytest tests
```

On every push, GitHub also builds the installer, installs it on a real Windows machine, attacks the lock from the AI's account, and has a spoken conversation with it (`tests/windows/`).
