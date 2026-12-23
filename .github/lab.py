"""Temporary: confirm the model files download whole and their sha256 matches HuggingFace's oid."""
import hashlib, urllib.request
def head(url):
    r = urllib.request.Request(url, method="GET", headers={"User-Agent": "lab", "Range": "bytes=0-0"})
    with urllib.request.urlopen(r, timeout=60) as a:
        return a.headers.get("Content-Range", "?"), a.status
def whole(url):
    h = hashlib.sha256()
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "lab"}), timeout=300) as a:
        while block := a.read(1 << 20): h.update(block)
    return h.hexdigest()
R = "https://huggingface.co/{repo}/resolve/{rev}/{name}"
PIN = {  # repo, rev
  "4b": ("unsloth/Qwen3.5-4B-GGUF", "e87f176479d0855a907a41277aca2f8ee7a09523"),
  "9b": ("unsloth/Qwen3.5-9B-GGUF", "3885219b6810b007914f3a7950a8d1b469d598a5"),
  "27b": ("unsloth/Qwen3.5-27B-GGUF", "3221f178a6b842d04f1fb42f1c413534adcc0a6a"),
}
CHECK = [  # tier, filename, expected size, expected sha256 (=HF lfs oid)
  ("4b", "Qwen3.5-4B-UD-Q4_K_XL.gguf", 2912109728, "b252c5610a42ca82d20fe2a12813e9d069eed89292907e26c783eeb0bc961bc7"),
  ("4b", "mmproj-F16.gguf", 672423616, "cd88edcf8d031894960bb0c9c5b9b7e1fea6ebee02b9f7ce925a00d12891f864"),
  ("9b", "Qwen3.5-9B-UD-Q4_K_XL.gguf", 5966095584, "6f5d30666c2d8ae16a306e616d95341dcf3cc46810df84d7e6f5a7d1e4c1b293"),
  ("9b", "mmproj-F16.gguf", 918166080, "f70dc3509053962b0d0d3ee8a7eacebf5d60aa560cad78254ae8698516ae029f"),
  ("27b", "Qwen3.5-27B-UD-Q4_K_XL.gguf", 17621125024, "13cb6228344898afa50d963c02ae0d991ae25094eea8837db8d0e452e91c5888"),
  ("27b", "mmproj-F16.gguf", 927607040, "458bc46d8f275866fde5d88c9c554d9d462a6e8e3a028090d9850e17ab6a1217"),
]
for tier, name, size, oid in CHECK:
    repo, rev = PIN[tier]
    url = R.format(repo=repo, rev=rev, name=name)
    rng, status = head(url)
    total = rng.split("/")[-1]
    print(f"{tier:3} {name:30} size {size} vs {total}  reachable {status}")
# Only the small one is fully hashed, to confirm oid == sha256 for these repos.
repo, rev = PIN["4b"]
got = whole(R.format(repo=repo, rev=rev, name="mmproj-F16.gguf"))
print("4b mmproj sha256:", got, "MATCH" if got == "cd88edcf8d031894960bb0c9c5b9b7e1fea6ebee02b9f7ce925a00d12891f864" else "DIFFERENT")
print("END")
