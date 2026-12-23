import sys, winreg, sounddevice as sd
sys.coinit_flags = 0
base = r"SOFTWARE\Microsoft\Windows\CurrentVersion\CapabilityAccessManager\ConsentStore\microphone"
for root, n in ((winreg.HKEY_LOCAL_MACHINE, "HKLM"), (winreg.HKEY_CURRENT_USER, "HKCU")):
    for sub in ("", r"\NonPackaged"):
        try:
            with winreg.OpenKey(root, base + sub) as k: print(n, sub, winreg.QueryValueEx(k, "Value"))
        except OSError as e: print(n, sub, e)
for i, api in enumerate(sd.query_hostapis()):
    for which, kind in (("input", sd.InputStream), ("output", sd.OutputStream)):
        d = api[f"default_{which}_device"]
        if d < 0: continue
        info = sd.query_devices(d)
        for rate, ch in ((16000 if which == "input" else 48000, 1 if which == "input" else 2), (int(info["default_samplerate"]), info[f"max_{which}_channels"])):
            for extra in ([None, sd.WasapiSettings(auto_convert=True)] if "WASAPI" in api["name"] else [None]):
                try:
                    s = kind(device=d, samplerate=rate, channels=ch, extra_settings=extra); s.start(); s.close(); r = "OK"
                except Exception as e: r = str(e)[:150]
                print(api["name"], which, info["name"][:20], rate, ch, bool(extra), r)
