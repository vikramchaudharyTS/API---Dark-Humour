#!/bin/bash
# Builds JarvisSetup.exe on Linux. Needs: makensis (apt install nsis), python3 with pip, numpy and pillow, curl, unzip.
#   build.sh            -> dist/JarvisSetup.exe
#   build.sh --update   also refreshes the locked package versions first (needs uv)
set -euo pipefail
cd "$(dirname "$0")"
PYTHON_VERSION=3.13.17
PYTHON_SHA256=dce409744b088f94c6e37ba41f8100c384c27e029e843237364c602d30d475e5
PLATFORM=(--platform win_amd64 --python-version 3.13 --implementation cp --no-deps)
OUT="$(cd ../.. && pwd)/dist"
WORK="$(mktemp -d)"; trap 'rm -rf "$WORK"' EXIT

if [[ "${1:-}" == --update ]]; then
  uv pip compile requirements.in --python-platform windows --python-version 3.13 --generate-hashes --no-header --no-annotate -q -o "$WORK/all.lock"
  # A few packages only exist as source. Those are turned into wheels here and shipped inside
  # the installer, so nothing has to be compiled (or run as administrator) on the PC.
  python3 - "$WORK/all.lock" <<'PY'
import re, subprocess, sys, tempfile
from concurrent.futures import ThreadPoolExecutor
blocks = re.findall(r"^\S.*?(?=^\S|\Z)", open(sys.argv[1]).read(), re.M | re.S)
blocks = [b for b in blocks if not b.startswith("mouseinfo")]  # never loaded, see connectors/computer.py
def has_wheel(block):
    with tempfile.TemporaryDirectory() as folder:
        return subprocess.run([sys.executable, "-m", "pip", "download", "-q", "-d", folder, "--platform", "win_amd64", "--python-version", "3.13", "--implementation", "cp",
                               "--no-deps", "--only-binary=:all:", block.split()[0]], capture_output=True).returncode == 0
with ThreadPoolExecutor(8) as pool:
    ready = list(pool.map(has_wheel, blocks))
open("requirements.lock", "w").write("".join(b for b, ok in zip(blocks, ready) if ok))
open("bundled.lock", "w").write("".join(b for b, ok in zip(blocks, ready) if not ok)
    + "openwakeword==0.4.0 \\\n    --hash=sha256:" + subprocess.run("curl -fsSL https://pypi.org/pypi/openwakeword/0.4.0/json | python3 -c \"import json,sys; print([u['digests']['sha256'] for u in json.load(sys.stdin)['urls'] if u['packagetype']=='bdist_wheel'][0])\"",
      shell=True, capture_output=True, text=True, check=True).stdout)
PY
fi

mkdir -p "$WORK/files/wheels" "$OUT"
curl -fsSL -o "$WORK/python.zip" "https://api.nuget.org/v3-flatcontainer/python/$PYTHON_VERSION/python.$PYTHON_VERSION.nupkg"
echo "$PYTHON_SHA256  $WORK/python.zip" | sha256sum -c -
unzip -q "$WORK/python.zip" 'tools/*' -d "$WORK"
mv "$WORK/tools" "$WORK/files/python"
rm -rf "$WORK/files/python/"{include,libs}
python3 -m pip wheel -q --no-deps --require-hashes -r bundled.lock -w "$WORK/files/wheels"
cp requirements.lock "$WORK/files/"
grep -oE "^[A-Za-z0-9._-]+==[^ ]+" bundled.lock > "$WORK/files/bundled.txt"
mkdir "$WORK/files/app"
(cd ../.. && cp -r jarvis_common jarvis_gate jarvis_brain jarvis_voice jarvis_windows config licences README.md "$WORK/files/app/")
(cd ../.. && python3 -m jarvis_voice.pocket "$WORK/files/app/bin")  # Jarvis's voice
(cd ../.. && python3 -m jarvis_windows.model "$WORK/files/app/bin")  # the engine that runs Jarvis's brain
find "$WORK/files" -name __pycache__ -prune -exec rm -rf {} +
# -I keeps Python from looking anywhere but its own folder, so tell it here where the app is
echo '..\..\..\app' > "$WORK/files/python/Lib/site-packages/jarvis.pth"
(cd ../.. && python3 -c "
import sys
from jarvis_windows.picture import picture
picture('#ff8a3c', 256).save(sys.argv[1], sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (256, 256)])" "$WORK/files/jarvis.ico")
makensis -V2 -DFILES="$WORK/files" -DOUT="$OUT/JarvisSetup.exe" installer.nsi
sha256sum "$OUT/JarvisSetup.exe"; du -h "$OUT/JarvisSetup.exe" | cut -f1
