"""The part of the installer that needs administrator rights.

Gives the AI its own place and its own account (LOCAL SERVICE), and a key that proves
to the gate that it is calling. python -m jarvis_windows.setup install|remove
"""

from __future__ import annotations

import argparse
import ctypes
import hashlib
import secrets
import subprocess
import sys
import tempfile
from pathlib import Path
from xml.sax.saxutils import escape

from jarvis_common.system import NO_WINDOW, brain_home
from jarvis_gate.config import Config
from jarvis_gate.winlock import AI_ACCOUNT

TASK = r"Jarvis\Brain"
SYSTEM, ADMINS = "S-1-5-18", "S-1-5-32-544"


def choose_model(graphics_memory_mb: int) -> tuple[str, int]:
    """(model, how much conversation it can keep in view), by what fits on the graphics card."""
    for at_least, model, context in ((22_000, "qwen3.5-27b", 32768), (11_000, "qwen3.5-9b", 32768), (7_000, "qwen3.5-4b", 32768)):
        if graphics_memory_mb >= at_least:
            return model, context
    return "qwen3.5-4b", 16384


def graphics_memory() -> int:
    try:
        done = subprocess.run(["nvidia-smi", "--query-gpu=memory.total", "--format=csv,noheader,nounits"], capture_output=True, text=True, creationflags=NO_WINDOW, timeout=30)
        return max((int(line) for line in done.stdout.split() if line.isdigit()), default=0)
    except (OSError, subprocess.SubprocessError):
        return 0


def brain_toml(model: str, context: int, home: Path) -> str:
    return f"""# How Jarvis thinks. Restart the PC, or end and run the task "Jarvis\\Brain", after changing it.

[brain]
name = "Jarvis"
personality = "Direct, quick and dry-witted. Talk like a capable friend, not a help desk."
mode = "local"                 # local: everything stays on this PC. The README explains "hybrid" and "cloud", which use Claude
local_model = "{model}"   # the largest he may use: qwen3.5-4b, qwen3.5-9b or qwen3.5-27b. He takes a smaller one if this doesn't fit or is slow
local_context = {context}
local_thinking = false         # true: thinks before it answers, slower
gate_token_file = '{home / "gate.key"}'
gate = "tcp:127.0.0.1:8764"

[telegram]
watch = "off"                  # off, notify (tell me about new messages), reply (may answer some chats; still asks you)
reply_to = []
about = ""

# [[schedule]]
# at = "09:05"
# days = ["mon", "tue", "wed", "thu", "fri"]
# prompt = "Good morning. Summarise my unread Telegram messages."
"""


def task_xml(python: Path, home: Path, code: Path) -> str:
    return f"""<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.3" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <RegistrationInfo><Description>The thinking part of Jarvis. It runs as an account that can't open your files.</Description></RegistrationInfo>
  <Triggers><BootTrigger><Enabled>true</Enabled></BootTrigger></Triggers>
  <Principals><Principal id="Author">
    <UserId>{AI_ACCOUNT}</UserId>
    <RunLevel>LeastPrivilege</RunLevel>
    <RequiredPrivileges><Privilege>SeChangeNotifyPrivilege</Privilege></RequiredPrivileges>
  </Principal></Principals>
  <Settings>
    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>
    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <StartWhenAvailable>true</StartWhenAvailable>
    <ExecutionTimeLimit>PT0S</ExecutionTimeLimit>
    <RestartOnFailure><Interval>PT1M</Interval><Count>999</Count></RestartOnFailure>
  </Settings>
  <Actions Context="Author"><Exec>
    <Command>{escape(str(python))}</Command>
    <Arguments>-I -X utf8 -m jarvis_brain --home "{escape(str(home))}"</Arguments>
    <WorkingDirectory>{escape(str(code))}</WorkingDirectory>
  </Exec></Actions>
</Task>
"""


def run(*command: str) -> None:
    done = subprocess.run(command, capture_output=True, text=True, errors="replace", creationflags=NO_WINDOW)
    if done.returncode:
        raise SystemExit(f"{' '.join(command)}\n{done.stdout}{done.stderr}")


def permissions(path: Path, *grants: tuple[str, str]) -> None:
    """Exactly these accounts and nobody else."""
    run("icacls", str(path), "/inheritance:r", "/grant:r", *(f"*{account}:{rights}" for account, rights in grants), "/Q")


def account_id(name: str) -> str:
    """The SID of an account name."""
    advapi, kernel = ctypes.WinDLL("advapi32", use_last_error=True), ctypes.WinDLL("kernel32")
    sid, domain = ctypes.create_string_buffer(256), ctypes.create_unicode_buffer(256)
    sid_size, domain_size, kind, text = ctypes.c_uint32(256), ctypes.c_uint32(256), ctypes.c_int(), ctypes.c_wchar_p()
    if not advapi.LookupAccountNameW(None, name, sid, ctypes.byref(sid_size), domain, ctypes.byref(domain_size), ctypes.byref(kind)) \
            or not advapi.ConvertSidToStringSidW(sid, ctypes.byref(text)):
        raise ctypes.WinError(ctypes.get_last_error())
    value = text.value
    kernel.LocalFree.argtypes = [ctypes.c_void_p]
    kernel.LocalFree(ctypes.cast(text, ctypes.c_void_p))
    return value


def signed_in_user() -> str:
    """Who is using the PC, even if somebody else typed the administrator password."""
    wts, parts = ctypes.WinDLL("wtsapi32", use_last_error=True), []
    for what in (7, 5):  # domain, user name
        text, size = ctypes.c_wchar_p(), ctypes.c_uint32()
        if not wts.WTSQuerySessionInformationW(None, 0xFFFFFFFF, what, ctypes.byref(text), ctypes.byref(size)):
            raise ctypes.WinError(ctypes.get_last_error())
        parts.append(text.value)
    return "\\".join(parts)


def install(owner: str) -> None:
    home, code = brain_home(), Config(data_dir=Path()).code_dir
    home.mkdir(parents=True, exist_ok=True)
    everyone_else = ((SYSTEM, "(OI)(CI)F"), (ADMINS, "(OI)(CI)F"))
    permissions(home.parent, *everyone_else, (AI_ACCOUNT, "(OI)(CI)RX"), (account_id(owner), "(OI)(CI)RX"))
    permissions(home, *everyone_else, (AI_ACCOUNT, "(OI)(CI)M"), (account_id(owner), "(OI)(CI)M"))
    settings = home / "brain.toml"
    if not settings.exists():
        settings.write_text(brain_toml(*choose_model(graphics_memory()), home), encoding="utf-8")

    stop()
    key, key_file = secrets.token_hex(32), home / "gate.key"
    key_file.unlink(missing_ok=True)
    key_file.touch()
    permissions(key_file, (SYSTEM, "F"), (ADMINS, "F"), (AI_ACCOUNT, "R"))
    key_file.write_text(key, encoding="utf-8")
    Config(data_dir=Path(), code_dir=code).key_hash_file.write_text(hashlib.sha256(key.encode()).hexdigest(), encoding="utf-8")

    with tempfile.TemporaryDirectory() as folder:
        xml = Path(folder, "task.xml")
        xml.write_text(task_xml(Path(sys.executable).with_name("pythonw.exe"), home, code), encoding="utf-16")
        run("schtasks", "/Create", "/TN", TASK, "/XML", str(xml), "/F")
    run("schtasks", "/Run", "/TN", TASK)


def stop() -> None:
    subprocess.run(["schtasks", "/End", "/TN", TASK], capture_output=True, creationflags=NO_WINDOW)


def remove() -> None:
    stop()
    subprocess.run(["schtasks", "/Delete", "/TN", TASK, "/F"], capture_output=True, creationflags=NO_WINDOW)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("what", choices=["install", "remove"])
    parser.add_argument("--owner", default="", help="account that uses Jarvis (default: whoever is signed in)")
    args = parser.parse_args()
    install(args.owner or signed_in_user()) if args.what == "install" else remove()
