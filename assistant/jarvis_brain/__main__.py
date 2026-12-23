"""python -m jarvis_brain [--home FOLDER]"""

import argparse
import os
import sys
import time

from .config import load
from .gate_client import GateClient, GateDown
from .service import Service


def _keys(home) -> None:
    env = home / "brain.env"
    if env.exists():
        for line in env.read_text(encoding="utf-8").splitlines():
            name, _, value = line.partition("=")
            if value and not name.strip().startswith("#"):
                os.environ[name.strip()] = value.strip().strip("\"'")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--home", default="", help="folder with brain.toml, memory and log")
    home = parser.parse_args().home
    config = load(home)
    if sys.stdout is None:  # started in the background on Windows
        log = config.home / "brain.log"
        sys.stdout = sys.stderr = open(log, "w" if log.exists() and log.stat().st_size > 2_000_000 else "a", encoding="utf-8", buffering=1)

    files = [config.home / "brain.toml", config.home / "brain.env"]
    stamp = lambda: [f.stat().st_mtime if f.exists() else 0 for f in files]
    problem = ""
    while True:  # once per gate start or change of settings, because either can change what Jarvis can do
        before = stamp()
        try:
            config, problem = load(home), ""
        except (SystemExit, ValueError, TypeError) as err:
            problem = f"I'm still using my old settings, because the new ones have a mistake: {err}"
        _keys(config.home)
        try:
            service = Service(config)
            print(f"{config.name} is awake ({config.mode} mode).")
            if problem:
                service.gate.call("say", text=problem)
            service.forever(lambda: stamp() != before)
        except GateDown as err:
            print(f"{err}; waiting for the gate")
            while stamp() == before:
                time.sleep(5)
                try:
                    GateClient(config.gate, config.gate_token_file).call("manifest")
                    break
                except GateDown:
                    pass


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
