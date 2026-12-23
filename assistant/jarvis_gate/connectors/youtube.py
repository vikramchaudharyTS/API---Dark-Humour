"""The owner's YouTube channel: official Data API and Analytics API."""

from __future__ import annotations

import json
import mimetypes
import threading
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

SCOPES = ["https://www.googleapis.com/auth/youtube", "https://www.googleapis.com/auth/yt-analytics.readonly"]


def parse_publish_at(text: str) -> str:
    when = datetime.fromisoformat(text)
    if when.tzinfo is None:
        raise ValueError("publish_at needs a timezone, e.g. 2027-01-05T18:00:00+05:30")
    if when <= datetime.now(timezone.utc) + timedelta(minutes=5):
        raise ValueError(f"publish_at is not in the future: {text}")
    return when.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def upload_body(video: dict) -> dict:
    status = {"privacyStatus": video["privacy"], "selfDeclaredMadeForKids": video["made_for_kids"],
              "containsSyntheticMedia": video["contains_synthetic_media"]}
    if video.get("publish_at"):
        if video["privacy"] != "private":
            raise ValueError("a scheduled video must have privacy 'private'; YouTube makes it public at publish_at")
        status["publishAt"] = parse_publish_at(video["publish_at"])
    return {"snippet": {"title": video["title"], "description": video["description"], "tags": video.get("tags", []), "categoryId": "22"},
            "status": status}


UNAUDITED = "Your Google API project isn't marked as audited, so YouTube will lock these as private and they won't go public, even on schedule."


def upload_preview(videos: list[dict], audited: bool = True) -> str:
    lines = [f"Upload {len(videos)} video(s) to your YouTube channel:", *([] if audited else ["", UNAUDITED])]
    for number, video in enumerate(videos, 1):
        when = f"goes public {video['publish_at']}" if video.get("publish_at") else video["privacy"].upper() + " now"
        flags = [name for name, on in (("made for kids", video["made_for_kids"]), ("AI-generated/altered", video["contains_synthetic_media"])) if on]
        lines += ["", f"{number}. {video['title']}", f"   {when}" + (f" · {', '.join(flags)}" if flags else ""), f"   file: {video['file']}"]
        lines += [f"   description: {video['description']}"] if video["description"] else []
        lines += [f"   tags: {', '.join(video['tags'])}"] if video.get("tags") else []
    return "\n".join(lines)


def login(config) -> None:
    from google_auth_oauthlib.flow import InstalledAppFlow

    secret = config.data_dir / "client_secret.json"
    if not secret.exists():
        raise SystemExit(f"Put your Google OAuth desktop client file at {secret} first (see README).")
    credentials = InstalledAppFlow.from_client_secrets_file(str(secret), SCOPES).run_local_server(port=0)
    target = config.data_dir / "youtube_token.json"
    target.touch(mode=0o600)
    target.write_text(credentials.to_json(), encoding="utf-8")


class YouTube:
    def __init__(self, config):
        self._cfg, self._local = config, threading.local()  # googleapiclient isn't thread-safe

    def _credentials(self):
        from google.auth.transport.requests import Request
        from google.oauth2.credentials import Credentials

        path: Path = self._cfg.data_dir / "youtube_token.json"
        if not path.exists():
            raise RuntimeError("YouTube isn't connected. Run: python -m jarvis_gate login-youtube")
        credentials = Credentials.from_authorized_user_info(json.loads(path.read_text(encoding="utf-8")), SCOPES)
        if not credentials.valid:
            credentials.refresh(Request())
            path.write_text(credentials.to_json(), encoding="utf-8")
        return credentials

    def _api(self, name: str = "youtube", version: str = "v3"):
        from googleapiclient.discovery import build

        return build(name, version, credentials=self._credentials(), cache_discovery=False)

    def channel(self) -> dict:
        item = self._api().channels().list(part="snippet,statistics", mine=True).execute()["items"][0]
        return {"title": item["snippet"]["title"], **item["statistics"]}

    def videos(self, limit: int = 20) -> list[dict]:
        api = self._api()
        channel = api.channels().list(part="contentDetails", mine=True).execute()["items"][0]
        uploads = channel["contentDetails"]["relatedPlaylists"]["uploads"]
        items = api.playlistItems().list(part="contentDetails", playlistId=uploads, maxResults=limit).execute().get("items", [])
        ids = ",".join(i["contentDetails"]["videoId"] for i in items)
        if not ids:
            return []
        found = api.videos().list(part="snippet,statistics,contentDetails,status", id=ids).execute()["items"]
        return [{"video_id": v["id"], "title": v["snippet"]["title"], "published": v["snippet"]["publishedAt"],
                 "duration": v["contentDetails"]["duration"], "privacy": v["status"]["privacyStatus"],
                 "publish_at": v["status"].get("publishAt"), **v["statistics"]} for v in found]

    def analytics(self, days: int, limit: int = 25) -> list[dict]:
        end = date.today()
        report = self._api("youtubeAnalytics", "v2").reports().query(
            ids="channel==MINE", startDate=str(end - timedelta(days=days)), endDate=str(end), dimensions="video",
            metrics="views,estimatedMinutesWatched,averageViewDuration,averageViewPercentage,likes,subscribersGained",
            sort="-views", maxResults=limit).execute()
        names = [column["name"] for column in report["columnHeaders"]]
        return [dict(zip(names, row)) for row in report.get("rows", [])]

    def upload(self, videos: list[dict]) -> list[dict]:
        from googleapiclient.http import MediaFileUpload

        bodies = [upload_body(v) for v in videos]  # fail before uploading anything, not halfway
        api, results = self._api(), []
        for video, body in zip(videos, bodies):
            try:
                kind = mimetypes.guess_type(video["file"])[0] or "video/*"
                media = MediaFileUpload(video["file"], mimetype=kind, chunksize=8 * 1024 * 1024, resumable=True)
                call, response = api.videos().insert(part="snippet,status", body=body, media_body=media), None
                while response is None:
                    _, response = call.next_chunk(num_retries=5)
                results.append({"file": video["file"], "video_id": response["id"], "privacy": response["status"]["privacyStatus"]})
            except Exception as err:  # one failure (often the daily quota) must not hide what did go up
                results.append({"file": video["file"], "error": f"{type(err).__name__}: {err}"[:500]})
                if "quota" in str(err).lower() or "uploadLimitExceeded" in str(err):
                    done = len(results)
                    results += [{"file": v["file"], "error": "not attempted: daily YouTube limit reached"} for v in videos[done:]]
                    break
        return results if self._cfg.youtube_audited else [*results, {"note": UNAUDITED}]

    def update(self, video_id: str, **changes) -> str:
        api = self._api()
        items = api.videos().list(part="snippet", id=video_id).execute()["items"]
        if not items:
            raise ValueError("no such video on this channel")
        snippet = {k: v for k, v in items[0]["snippet"].items() if k in ("title", "description", "tags", "categoryId", "defaultLanguage")}
        api.videos().update(part="snippet", body={"id": video_id, "snippet": {**snippet, **changes}}).execute()
        return "updated"
