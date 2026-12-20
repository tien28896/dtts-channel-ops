from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

BASE_DIR = Path(__file__).resolve().parent
CONFIG_PATH = BASE_DIR / "config.json"
SCOPES = ["https://www.googleapis.com/auth/youtube.upload"]


def load_config() -> dict[str, Any]:
    with CONFIG_PATH.open("r", encoding="utf-8") as f:
        return json.load(f)


def resolve_path(base: Path, raw: str) -> Path:
    p = Path(raw)
    return p if p.is_absolute() else base / p


def find_latest_file(folder: Path, extensions: tuple[str, ...]) -> Path | None:
    if not folder.exists():
        return None
    candidates = [
        p for p in folder.iterdir() if p.is_file() and p.suffix.lower() in extensions
    ]
    if not candidates:
        return None
    return max(candidates, key=lambda p: p.stat().st_mtime)


def parse_tags(raw_tags: Any) -> list[str]:
    if isinstance(raw_tags, list):
        tags = [str(t).strip() for t in raw_tags if str(t).strip()]
    else:
        tags = [t.strip() for t in str(raw_tags or "").split(",") if t.strip()]
    # Keep total tags under YouTube's 500-char limit
    kept: list[str] = []
    total_len = 0
    for tag in tags:
        cost = len(tag) + (1 if kept else 0)
        if total_len + cost > 490:
            break
        kept.append(tag)
        total_len += cost
    return kept


def load_metadata_bundle(
    auto_video_dir: Path,
    meta_arg: str | None,
    video_arg: str | None,
    thumb_arg: str | None,
) -> dict[str, Any]:
    meta_path = Path(meta_arg) if meta_arg else auto_video_dir / "workspace" / "youtube_metadata.json"
    output_dir = auto_video_dir / "output"

    meta: dict[str, Any] = {}
    if meta_path.exists():
        meta = json.loads(meta_path.read_text(encoding="utf-8"))

    video_path: Path | None = Path(video_arg) if video_arg else None
    if video_path is None:
        seo_vid = str(meta.get("seo_video_name") or "").strip()
        if seo_vid and (output_dir / seo_vid).exists():
            video_path = output_dir / seo_vid
        else:
            video_path = find_latest_file(output_dir, (".mp4", ".mov", ".mkv"))

    thumb_path: Path | None = Path(thumb_arg) if thumb_arg else None
    if thumb_path is None:
        seo_thm = str(meta.get("seo_thumb_name") or "").strip()
        if seo_thm and (output_dir / seo_thm).exists():
            thumb_path = output_dir / seo_thm
        else:
            thumb_path = find_latest_file(output_dir, (".jpg", ".jpeg", ".png", ".webp"))

    return {
        "meta_path": meta_path,
        "meta_exists": meta_path.exists(),
        "title": str(meta.get("title") or "").strip()[:100],
        "description": str(meta.get("description") or "").strip()[:5000],
        "tags": parse_tags(meta.get("tags")),
        "engage_comment": str(meta.get("engage_comment") or "").strip(),
        "video_path": video_path,
        "thumb_path": thumb_path,
    }


def validate_bundle(bundle: dict[str, Any]) -> list[str]:
    issues: list[str] = []
    if not bundle["meta_exists"]:
        issues.append(f"Không tìm thấy metadata: {bundle['meta_path']} (hãy chạy Tab 6 trong Auto Video Studio).")
    if not bundle["title"]:
        issues.append("Thiếu tiêu đề (title) trong youtube_metadata.json.")
    if not bundle["video_path"] or not bundle["video_path"].exists():
        issues.append("Không tìm thấy file video (.mp4) trong output/.")
    if bundle["thumb_path"] and bundle["thumb_path"].exists():
        size_mb = bundle["thumb_path"].stat().st_size / (1024 * 1024)
        if size_mb >= 2.0:
            issues.append(f"Thumbnail nặng {size_mb:.2f} MB (YouTube yêu cầu < 2.0 MB).")
    return issues


def get_youtube_service(client_secret_path: Path, token_path: Path):
    try:
        from google.auth.transport.requests import Request  # type: ignore
        from google.oauth2.credentials import Credentials  # type: ignore
        from google_auth_oauthlib.flow import InstalledAppFlow  # type: ignore
        from googleapiclient.discovery import build  # type: ignore
    except ImportError as exc:
        raise SystemExit(
            "Thiếu thư viện Google API. Hãy cài bằng:\n"
            "  py -m pip install -r requirements.txt"
        ) from exc

    if not client_secret_path.exists():
        raise SystemExit(
            f"Chưa có file OAuth2: {client_secret_path}\n"
            "Xem hướng dẫn tạo client_secret.json trong README.md."
        )

    creds = None
    if token_path.exists():
        creds = Credentials.from_authorized_user_file(str(token_path), SCOPES)
    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        else:
            flow = InstalledAppFlow.from_client_secrets_file(str(client_secret_path), SCOPES)
            creds = flow.run_local_server(port=0)
        token_path.parent.mkdir(parents=True, exist_ok=True)
        token_path.write_text(creds.to_json(), encoding="utf-8")

    return build("youtube", "v3", credentials=creds)


def upload_video(
    youtube,
    bundle: dict[str, Any],
    privacy: str,
    publish_at: str | None,
    category_id: str,
    language: str,
    made_for_kids: bool,
) -> str:
    from googleapiclient.http import MediaFileUpload  # type: ignore

    status_body: dict[str, Any] = {
        "privacyStatus": "private" if publish_at else privacy,
        "selfDeclaredMadeForKids": made_for_kids,
    }
    if publish_at:
        status_body["publishAt"] = publish_at

    body = {
        "snippet": {
            "title": bundle["title"],
            "description": bundle["description"],
            "tags": bundle["tags"],
            "categoryId": category_id,
            "defaultLanguage": language,
            "defaultAudioLanguage": language,
        },
        "status": status_body,
    }

    media = MediaFileUpload(str(bundle["video_path"]), chunksize=8 * 1024 * 1024, resumable=True)
    request = youtube.videos().insert(part="snippet,status", body=body, media_body=media)

    print(f"Đang upload: {bundle['video_path'].name} ...")
    response = None
    while response is None:
        status, response = request.next_chunk()
        if status:
            print(f"  Tiến độ: {int(status.progress() * 100)}%")

    video_id = response["id"]
    print(f"Upload xong! Video ID: {video_id}")
    print(f"Link Studio: https://studio.youtube.com/video/{video_id}/edit")

    thumb_path: Path | None = bundle["thumb_path"]
    if thumb_path and thumb_path.exists():
        print(f"Đang gắn thumbnail: {thumb_path.name} ...")
        youtube.thumbnails().set(
            videoId=video_id,
            media_body=MediaFileUpload(str(thumb_path)),
        ).execute()
        print("Gắn thumbnail thành công!")

    return video_id


def main() -> int:
    parser = argparse.ArgumentParser(description="Upload Unlisted/Scheduled từ Auto Video lên YouTube.")
    parser.add_argument("--meta", help="Đường dẫn youtube_metadata.json")
    parser.add_argument("--video", help="Đường dẫn file video .mp4")
    parser.add_argument("--thumb", help="Đường dẫn file thumbnail")
    parser.add_argument("--privacy", choices=["unlisted", "private", "public"], help="Chế độ hiển thị")
    parser.add_argument("--publish-at", help="Lịch công khai ISO 8601 (vd: 2026-12-20T19:00:00+07:00)")
    parser.add_argument("--upload", action="store_true", help="Thực sự upload (mặc định là dry-run an toàn)")
    args = parser.parse_args()

    cfg = load_config()
    up_cfg = cfg.get("youtube_uploader", {})
    auto_video_dir = Path(cfg.get("auto_video_dir", r"D:\Channel_DTTS\Auto Video"))
    privacy = args.privacy or up_cfg.get("default_privacy", "unlisted")

    bundle = load_metadata_bundle(auto_video_dir, args.meta, args.video, args.thumb)
    issues = validate_bundle(bundle)

    print("=== XEM TRƯỚC GÓI UPLOAD YOUTUBE ===")
    print(f"- Metadata : {bundle['meta_path']} ({'OK' if bundle['meta_exists'] else 'THIẾU'})")
    print(f"- Video    : {bundle['video_path'] or 'KHÔNG TÌM THẤY'}")
    print(f"- Thumbnail: {bundle['thumb_path'] or 'Không có'}")
    print(f"- Tiêu đề  : {bundle['title'] or '(trống)'} ({len(bundle['title'])}/100 ký tự)")
    print(f"- Mô tả    : {len(bundle['description'])}/5000 ký tự")
    print(f"- Tags     : {len(bundle['tags'])} tags ({sum(len(t) for t in bundle['tags'])} ký tự)")
    print(f"- Chế độ   : {'private + hẹn giờ ' + args.publish_at if args.publish_at else privacy}")
    if bundle["engage_comment"]:
        print(f"- Bình luận ghim gợi ý:\n  {bundle['engage_comment']}")

    if issues:
        print("\n[Lưu ý kiểm tra]")
        for msg in issues:
            print(f"  - {msg}")

    if not args.upload:
        print("\n[Chế độ DRY-RUN] Chưa upload gì lên YouTube. Khi sẵn sàng, chạy lại kèm cờ --upload.")
        return 0

    if issues:
        print("\nDừng upload vì còn thiếu dữ liệu bắt buộc ở trên.")
        return 1

    client_secret = resolve_path(BASE_DIR, up_cfg.get("client_secret_path", r"credentials\client_secret.json"))
    token_path = resolve_path(BASE_DIR, up_cfg.get("token_path", r"credentials\token.json"))
    youtube = get_youtube_service(client_secret, token_path)
    upload_video(
        youtube=youtube,
        bundle=bundle,
        privacy=privacy,
        publish_at=args.publish_at,
        category_id=str(up_cfg.get("category_id", "25")),
        language=str(up_cfg.get("default_language", "vi")),
        made_for_kids=bool(up_cfg.get("made_for_kids", False)),
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
