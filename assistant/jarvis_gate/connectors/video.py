"""Local video work with ffmpeg and Whisper. Originals are never modified; output goes to the workspace."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from jarvis_common.system import NO_WINDOW, WINDOWS

MAX_SHORT_SECONDS = 180  # YouTube's limit for a Short
_ENCODE = ["-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-movflags", "+faststart"]
_LOUDNESS = "loudnorm=I=-14:TP=-1.5:LRA=11,aresample=48000"  # -14 LUFS is what YouTube normalises to


# Homebrew keeps the full build (the one that can draw captions) outside the normal path,
# and a running program doesn't notice what winget has just installed.
_FULL_BUILDS = ("/opt/homebrew/opt/ffmpeg-full/bin", "/usr/local/opt/ffmpeg-full/bin", os.path.expandvars(r"%LOCALAPPDATA%\Microsoft\WinGet\Links"))
_INSTALL = "winget install Gyan.FFmpeg" if WINDOWS else "brew install ffmpeg-full"


def _run(args: list[str], cwd: str | None = None) -> str:
    program = shutil.which(args[0], path=os.pathsep.join([*_FULL_BUILDS, os.environ.get("PATH", "")]))
    if not program:
        raise RuntimeError(f"{args[0]} is not installed ({_INSTALL})")
    done = subprocess.run([program, *args[1:]], cwd=cwd, capture_output=True, text=True, errors="replace", stdin=subprocess.DEVNULL, creationflags=NO_WINDOW)
    if done.returncode:
        raise RuntimeError(f"{args[0]} failed: {done.stderr.strip()[-600:]}")
    return done.stdout + done.stderr


def _input(path: str) -> list[str]:
    # file-only: a crafted playlist file must not make ffmpeg open network addresses
    return ["-protocol_whitelist", "file,pipe,crypto,data", "-i", f"file:{path}"]


def _slug(text: str) -> str:
    return re.sub(r"[^\w-]+", "-", text, flags=re.UNICODE).strip("-_")[:60] or "clip"


def _ass_time(seconds: float) -> str:
    cs = max(0, round(seconds * 100))
    return f"{cs // 360000}:{cs // 6000 % 60:02d}:{cs // 100 % 60:02d}.{cs % 100:02d}"


def caption_groups(words: list[dict], start: float, end: float) -> list[tuple[float, float, str]]:
    """Short punchy caption chunks (up to 3 words) timed relative to the clip start."""
    inside = [w for w in words if w["end"] > start and w["start"] < end]
    chunks: list[list[dict]] = []
    for word in inside:
        last = chunks[-1] if chunks else None
        if last and len(last) < 3 and len(" ".join(w["word"] for w in last)) + len(word["word"]) < 20 and word["start"] - last[-1]["end"] < 0.6:
            last.append(word)
        else:
            chunks.append([word])
    groups = []
    for index, chunk in enumerate(chunks):
        finish = chunk[-1]["end"]
        if index + 1 < len(chunks) and chunks[index + 1][0]["start"] - finish < 0.4:
            finish = chunks[index + 1][0]["start"]  # no flicker between chunks
        groups.append((max(chunk[0]["start"], start) - start, min(finish, end) - start, " ".join(w["word"] for w in chunk)))
    return groups


def ass_file(groups: list[tuple[float, float, str]]) -> str:
    head = (
        "[Script Info]\nScriptType: v4.00+\nPlayResX: 1080\nPlayResY: 1920\nWrapStyle: 0\n\n[V4+ Styles]\n"
        "Format: Name, Fontname, Fontsize, PrimaryColour, OutlineColour, BackColour, Bold, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV\n"
        "Style: Cap,Arial,92,&H00FFFFFF,&H00000000,&H80000000,-1,1,7,2,2,80,80,520\n\n[Events]\n"
        "Format: Layer, Start, End, Style, Text\n"
    )
    clean = lambda text: re.sub(r"[{}\\\r\n]", "", text)  # these would be read as styling commands
    return head + "".join(f"Dialogue: 0,{_ass_time(a)},{_ass_time(b)},Cap,{clean(t)}\n" for a, b, t in groups)


class Video:
    def __init__(self, config, transcriber=None):
        self._cfg = config
        self._transcriber = transcriber or self._whisper
        self._model = None

    # --- reading ------------------------------------------------------------------
    def probe(self, file: str) -> dict:
        raw = json.loads(_run(["ffprobe", "-v", "error", "-print_format", "json", "-show_format", "-show_streams", *_input(file)]))
        video = next((s for s in raw["streams"] if s["codec_type"] == "video"), None)
        audio = any(s["codec_type"] == "audio" for s in raw["streams"])
        info = {"seconds": round(float(raw["format"].get("duration", 0)), 2), "megabytes": round(int(raw["format"]["size"]) / 1e6, 1), "has_audio": audio}
        if video:
            top, bottom = video.get("avg_frame_rate", "0/1").split("/")
            info |= {"width": video["width"], "height": video["height"], "fps": round(int(top) / int(bottom), 2) if int(bottom) else 0}
        return info

    def _transcript_path(self, file: str) -> Path:
        stat = Path(file).stat()
        key = hashlib.sha256(f"{file}|{stat.st_size}|{stat.st_mtime_ns}".encode()).hexdigest()[:12]
        return self._cfg.workspace / "transcripts" / f"{_slug(Path(file).stem)}-{key}.json"

    def _whisper(self, file: str, language: str | None) -> list[dict]:
        from faster_whisper import WhisperModel

        if self._model is None:
            self._model = WhisperModel(self._cfg.whisper_model, device="auto", compute_type="int8")
        segments, _ = self._model.transcribe(file, language=language or None, word_timestamps=True, vad_filter=True)
        return [{"start": s.start, "end": s.end, "text": s.text.strip(),
                 "words": [{"start": w.start, "end": w.end, "word": w.word.strip()} for w in s.words or []]} for s in segments]

    def transcribe(self, file: str, language: str = "") -> dict:
        path = self._transcript_path(file)
        if not path.exists():
            segments = self._transcriber(file, language)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(segments, ensure_ascii=False), encoding="utf-8")
        segments = json.loads(path.read_text(encoding="utf-8"))
        return {"saved": str(path), "lines": [f"[{s['start']:.1f}-{s['end']:.1f}] {s['text']}" for s in segments]}

    # --- improving -----------------------------------------------------------------
    def _speech_parts(self, file: str, total: float) -> list[tuple[float, float]]:
        listen = lambda filters: _run(["ffmpeg", "-hide_banner", "-nostdin", *_input(file), "-vn", "-af", filters, "-f", "null", "-"])
        # Relative to the recording's own peak, so a quietly recorded voice isn't mistaken for silence.
        peak = re.search(r"max_volume: (-?[\d.]+) dB", listen("volumedetect"))
        log = listen(f"silencedetect=noise={(float(peak[1]) if peak else 0) - 32:.1f}dB:d=0.8")
        starts = [float(x) for x in re.findall(r"silence_start: (-?[\d.]+)", log)]
        ends = [float(x) for x in re.findall(r"silence_end: (-?[\d.]+)", log)] + [total]
        gaps = [(max(0, a) + 0.2, b - 0.2) for a, b in zip(starts, ends)]  # keep a breath around speech
        gaps = [(0.0 if a <= 0.2 else a, total if b >= total - 0.2 else b) for a, b in gaps if b - a > 0.2]
        gaps = sorted(sorted(gaps, key=lambda g: g[0] - g[1])[:300])  # at most the 300 longest
        parts, position = [], 0.0
        for a, b in gaps:
            if a - position > 0.1:
                parts.append((position, a))
            position = b
        if total - position > 0.1:
            parts.append((position, total))
        return parts

    def improve(self, file: str, denoise: bool = False, cut_silence: bool = False) -> dict:
        info = self.probe(file)
        if "width" not in info or not info["has_audio"]:
            raise ValueError("this needs a video with sound")
        audio = ("afftdn=nf=-25," if denoise else "") + _LOUDNESS
        parts = self._speech_parts(file, info["seconds"]) if cut_silence else []
        if parts and parts != [(0.0, info["seconds"])]:
            n = len(parts)
            graph = f"[0:v]split={n}" + "".join(f"[v{i}]" for i in range(n)) + f";[0:a]asplit={n}" + "".join(f"[a{i}]" for i in range(n)) + ";"
            for i, (a, b) in enumerate(parts):
                graph += f"[v{i}]trim={a:.3f}:{b:.3f},setpts=PTS-STARTPTS[x{i}];[a{i}]atrim={a:.3f}:{b:.3f},asetpts=PTS-STARTPTS[y{i}];"
            graph += "".join(f"[x{i}][y{i}]" for i in range(n)) + f"concat=n={n}:v=1:a=1[v][m];[m]{audio}[a]"
        elif cut_silence and not parts:
            raise ValueError("the whole video is silent, nothing would be left")
        else:
            graph = f"[0:v]null[v];[0:a]{audio}[a]"
        out = self._cfg.workspace / "improved" / f"{_slug(Path(file).stem)}.mp4"
        out.parent.mkdir(parents=True, exist_ok=True)
        _run(["ffmpeg", "-hide_banner", "-nostdin", "-y", *_input(file), "-filter_complex", graph, "-map", "[v]", "-map", "[a]", *_ENCODE, str(out)])
        return {"file": str(out), "seconds_before": info["seconds"], "seconds_after": self.probe(str(out))["seconds"]}

    # --- shorts ----------------------------------------------------------------------
    def make_shorts(self, file: str, clips: list[dict], captions: bool = True, layout: str = "blur") -> list[dict]:
        info = self.probe(file)
        if "width" not in info:
            raise ValueError("that file has no picture")
        for clip in clips:
            length = clip["end"] - clip["start"]
            if not 1 <= length <= MAX_SHORT_SECONDS or clip["end"] > info["seconds"] + 0.5:
                raise ValueError(f"clip '{clip['title']}' must be 1-{MAX_SHORT_SECONDS} s long and end before {info['seconds']} s")
        words = []
        if captions:
            transcript = self._transcript_path(file)
            if not transcript.exists():
                raise ValueError("run video.transcribe on this file first, or set captions to false")
            words = [w for s in json.loads(transcript.read_text(encoding="utf-8")) for w in s["words"]]
            if not re.search(r"^ *\S+ +ass ", _run(["ffmpeg", "-hide_banner", "-filters"]), re.M):
                raise RuntimeError(f"this ffmpeg build can't draw captions; install one with libass ({_INSTALL})")
        folder = self._cfg.workspace / "shorts" / _slug(Path(file).stem)
        folder.mkdir(parents=True, exist_ok=True)

        def render(job):
            number, clip = job
            out = folder / f"{number:02d}-{_slug(clip['title'])}.mp4"
            if layout == "crop":
                graph = "[0:v]scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920"
            else:  # blur a tiny copy: looks the same, renders several times faster
                graph = ("[0:v]split=2[a][b];[a]scale=270:480:force_original_aspect_ratio=increase,crop=270:480,boxblur=8:2,scale=1080:1920[bg];"
                         "[b]scale=1080:1920:force_original_aspect_ratio=decrease:force_divisible_by=2[fg];[bg][fg]overlay=(W-w)/2:(H-h)/2")
            with tempfile.TemporaryDirectory() as temp:
                if captions:
                    Path(temp, "captions.ass").write_text(ass_file(caption_groups(words, clip["start"], clip["end"])), encoding="utf-8")
                    graph += ",ass=captions.ass"
                sound = ["-map", "0:a:0", "-af", _LOUDNESS] if info["has_audio"] else []
                _run(["ffmpeg", "-hide_banner", "-nostdin", "-y", "-ss", f"{clip['start']:.3f}", *_input(file), "-t", f"{clip['end'] - clip['start']:.3f}",
                      "-filter_complex", graph + ",setsar=1[v]", "-map", "[v]", *sound, *_ENCODE, str(out)], cwd=temp)
            return {"file": str(out), "title": clip["title"], "seconds": round(clip["end"] - clip["start"], 1)}

        with ThreadPoolExecutor(2) as pool:
            return list(pool.map(render, enumerate(clips, 1)))
