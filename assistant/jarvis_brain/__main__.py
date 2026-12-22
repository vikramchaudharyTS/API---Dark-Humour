"""python -m jarvis_brain"""

import os
import time

from .config import load
from .gate_client import GateDown
from .service import Service


def main() -> None:
    config = load()
    env = config.home / "brain.env"
    if env.exists():
        for line in env.read_text().splitlines():
            name, _, value = line.partition("=")
            if value and not name.strip().startswith("#"):
                os.environ.setdefault(name.strip(), value.strip().strip("\"'"))
    while True:
        try:
            service = Service(config)
            break
        except GateDown as err:
            print(f"{err}; waiting for the gate")
            time.sleep(5)
    print(f"{config.name} is awake ({config.mode} mode).")
    service.forever()


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
