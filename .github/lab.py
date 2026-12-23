"""Temporary: which engine files exist and what is in them."""
import json, os, subprocess, sys, urllib.request, urllib.parse, zipfile, hashlib, pathlib
def get(url, raw=False, **h):
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "lab", **h}), timeout=60) as a:
        return a.read() if raw else json.load(a)
auth = {"Authorization": "Bearer " + os.environ["GH"]}
api = "https://api.github.com/repos/ggml-org/llama.cpp/releases"
rel = get(api + "/latest", **auth)
tag = get(rel["assets"][0]["browser_download_url"], raw=True).decode().strip()
print("STABLE", rel["tag_name"], "NIGHTLY", tag)
print(rel["body"][:1500])
rel = get(f"{api}/tags/{tag}", **auth)
want = {}
for a in rel["assets"]:
    print("  ", a["name"], a["size"], a.get("digest"))
    want[a["name"]] = a["browser_download_url"]
for name, url in want.items():
    if ("win-vulkan-x64" in name or "win-cpu-x64" in name) and name.endswith(".zip"):
        pathlib.Path(name).write_bytes(get(url, raw=True))
        folder = pathlib.Path(name[:-4]); zipfile.ZipFile(name).extractall(folder)
        print("IN", name)
        for f in sorted(folder.rglob("*")):
            if f.is_file(): print("    ", f.relative_to(folder), f.stat().st_size)
        exe = next(folder.rglob("llama-server.exe"))
        for args in (["--version"], ["--list-devices"]):
            r = subprocess.run([str(exe), *args], capture_output=True, text=True, errors="replace", timeout=60)
            print(args, r.returncode, (r.stdout + r.stderr)[-1200:])
hf = "https://huggingface.co/api/models"
for repo in ("google/gemma-4-E4B-it-qat-q4_0-gguf", "ggml-org/gemma-4-12B-it-qat-GGUF", "unsloth/gemma-4-12B-it-qat-GGUF", "unsloth/gemma-4-E4B-it-qat-GGUF", "google/gemma-4-26B-A4B-it-qat-q4_0-gguf", "unsloth/Ministral-3-8B-Instruct-2512-GGUF"):
    try:
        info = get(f"{hf}/{repo}")
        print("REPO", repo, info["sha"], (info.get("cardData") or {}).get("license"), "gated", info.get("gated"))
        for f in get(f"{hf}/{repo}/tree/main?recursive=1"):
            if f["path"].endswith(".gguf") and ("Q4" in f["path"] or "q4" in f["path"] or "mmproj" in f["path"]):
                print("  ", f["path"], f["size"], (f.get("lfs") or {}).get("oid"))
    except Exception as err:
        print("REPO", repo, err)
print("END")
