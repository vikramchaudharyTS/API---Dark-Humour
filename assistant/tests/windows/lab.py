import hashlib,urllib.request
P="https://huggingface.co/istupakov/parakeet-tdt-0.6b-v3-onnx/resolve/14bad591109f9512ad41f964d38c55b3c5d4a67e/"; K="https://huggingface.co/kyutai/pocket-tts-without-voice-cloning/resolve/"
for u in (P+"vocab.txt",P+"config.json",K+"0fc18535ef60b43603130f82832a2b6dbbe6b04b/languages/english/tokenizer.json",K+"00eac05ed3d16bdc3f6b5d598874019c34a89214/languages/english/tokenizer.json",
          K+"a7056f505a4a8ca72d8b5fb1440071d6f1a35739/languages/english/model.safetensors"):
    d=urllib.request.urlopen(urllib.request.Request(u,headers={"User-Agent":"Jarvis"}),timeout=60).read(); print(len(d),hashlib.sha256(d).hexdigest(),u.split("/resolve/")[1])
