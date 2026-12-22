"""Owner's commands: python -m jarvis_gate <command>"""

from __future__ import annotations

import argparse
import asyncio
import getpass
import os
import shutil
import signal
import sys
import threading
from dataclasses import replace
from pathlib import Path

from . import config as settings
from .pin import Pin
from .store import Store


def _new_pin(store: Store) -> None:
    while True:
        first = getpass.getpass("Choose a PIN or passphrase (6+ characters): ")
        if first == getpass.getpass("Again: "):
            try:
                return Pin(store).set(first)
            except ValueError as err:
                print(err)
        else:
            print("Those didn't match.")


def _open_store(cfg) -> Store:
    cfg.data_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(cfg.data_dir, 0o700)
    return Store(cfg.data_dir / "gate.db")


def init(cfg, args) -> None:
    store = _open_store(cfg)
    target = cfg.data_dir / "gate.toml"
    if not target.exists():
        shutil.copy(Path(__file__).parent.parent / "config/gate.example.toml", target)
        target.chmod(0o600)
    if not Pin(store).is_set():
        _new_pin(store)
    print(f"Ready. Your settings: {target}\nNext: python -m jarvis_gate run --demo")


def run(cfg, args) -> None:
    from .app import build
    from .bot import Bot
    from .dashboard import Dashboard
    from .rpc import Rpc

    if args.demo:
        cfg = replace(cfg, demo=True)
    problems = settings.lock_problems(cfg)
    if cfg.mode == "locked" and problems:
        raise SystemExit("Refusing to start, because the lock would not hold:\n  - " + "\n  - ".join(problems))
    store = _open_store(cfg)
    if not Pin(store).is_set():
        raise SystemExit("Set a PIN first: python -m jarvis_gate init")
    count, bad = store.verify_audit()
    if bad is not None:
        print(f"WARNING: the activity log was altered at entry {bad}.")
    gate = build(cfg, store)
    for start in gate.starters:
        start()
    if cfg.bot_token and cfg.owner_telegram_id:
        Bot(gate).start()
    store.audit("started", mode=cfg.mode, demo=cfg.demo)
    Rpc(gate).start()
    Dashboard(gate, ["test mode, Jarvis runs as your own user"] if cfg.mode == "dev" else []).start()
    print(f"Gate running ({cfg.mode} mode{', demo accounts' if cfg.demo else ''}).\nDashboard: http://127.0.0.1:{cfg.dashboard_port}\nCtrl+C to quit.")
    done = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_: done.set())
    try:
        while not done.wait(1):
            gate.expire()
    except KeyboardInterrupt:
        pass


def login_telegram(cfg, args) -> None:
    from .connectors.telegram_user import TelegramUser

    if not cfg.telegram_api_id or not cfg.telegram_api_hash:
        raise SystemExit("Fill in [telegram] api_id and api_hash in gate.toml first (from https://my.telegram.org).")

    async def go():
        client = TelegramUser.make_client(cfg, asyncio.get_running_loop())
        await client.start()  # asks for phone number, code and 2FA password right here
        me = await client.get_me()
        print(f"Logged in as {me.first_name}. Your Telegram id is {me.id}.")
        await client.disconnect()

    os.umask(0o077)
    asyncio.run(go())


def login_youtube(cfg, args) -> None:
    from .connectors.youtube import login

    login(cfg)
    print("YouTube connected.")


def set_pin(cfg, args) -> None:
    store = _open_store(cfg)
    if Pin(store).is_set() and not Pin(store).check(getpass.getpass("Current PIN: ")):
        raise SystemExit("Wrong PIN.")
    _new_pin(store)


def verify_log(cfg, args) -> None:
    count, bad = _open_store(cfg).verify_audit()
    print(f"{count} entries, " + ("none altered." if bad is None else f"ALTERED at entry {bad}."))
    sys.exit(bad is not None)


def check_lock(cfg, args) -> None:
    problems = settings.lock_problems(cfg)
    print("The lock holds." if not problems else "The lock would NOT hold:\n  - " + "\n  - ".join(problems))
    sys.exit(bool(problems))


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m jarvis_gate")
    commands = parser.add_subparsers(dest="command", required=True)
    for name, function, text in (
        ("init", init, "create your settings and PIN"), ("run", run, "start the gate"),
        ("login-telegram", login_telegram, "connect your Telegram account"), ("login-youtube", login_youtube, "connect your YouTube channel"),
        ("set-pin", set_pin, "change your PIN"), ("verify-log", verify_log, "check the activity log wasn't altered"),
        ("check-lock", check_lock, "check the AI really can't change the gate"),
    ):
        sub = commands.add_parser(name, help=text)
        sub.set_defaults(function=function)
        if name == "run":
            sub.add_argument("--demo", action="store_true", help="pretend Telegram and YouTube accounts")
    args = parser.parse_args()
    args.function(settings.load(), args)


if __name__ == "__main__":
    main()
