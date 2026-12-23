"""Temporary: what is available, looked up from a machine that can reach it."""
import json, os, sys, urllib.request, urllib.error, urllib.parse
def get(url, **h):
    r = urllib.request.Request(url, headers={"User-Agent": "lab", **h})
    with urllib.request.urlopen(r, timeout=30) as a:
        return json.load(a)
auth = {"Authorization": "Bearer " + os.environ["GH"]}
rel = get("https://api.github.com/repos/ggml-org/llama.cpp/releases/latest", **auth)
print("RELEASE", rel["tag_name"], rel["published_at"], rel.get("prerelease"))
for a in rel["assets"]:
    print("  ", a["name"], a["size"], a.get("digest"))
hf = "https://huggingface.co/api/models"
for q in ("gemma-4 GGUF", "gemma-4 12b it GGUF", "Qwen3.5 GGUF", "Qwen3.6 GGUF", "Mistral small 2026 GGUF", "Ministral GGUF"):
    print("SEARCH", q)
    for m in get(f"{hf}?search={urllib.parse.quote(q)}&sort=downloads&limit=14"):
        print("  ", m["id"], m.get("downloads"), m.get("likes"), m.get("createdAt", "")[:10])
for repo in ("unsloth/Qwen3.5-4B-GGUF", "unsloth/Qwen3.5-9B-GGUF", "unsloth/Qwen3.5-27B-GGUF", "unsloth/gemma-4-12b-it-GGUF", "unsloth/gemma-4-E4B-it-GGUF", "unsloth/gemma-4-26B-A4B-it-GGUF",
             "ggml-org/gemma-4-12B-it-GGUF", "ggml-org/gemma-4-E4B-it-GGUF", "google/gemma-4-12B-it-qat-q4_0-gguf"):
    try:
        info = get(f"{hf}/{repo}")
        print("REPO", repo, info["sha"], (info.get("cardData") or {}).get("license"), (info.get("cardData") or {}).get("base_model"), "gated", info.get("gated"))
        for f in get(f"{hf}/{repo}/tree/main?recursive=1"):
            if f["path"].endswith(".gguf") and any(k in f["path"] for k in ("Q4_K_M", "Q4_K_XL", "Q5_K_M", "mmproj", "q4_0", "Q4_0", "QAT", "qat")):
                print("  ", f["path"], f["size"], (f.get("lfs") or {}).get("oid"))
    except urllib.error.HTTPError as err:
        print("REPO", repo, err)
