from __future__ import annotations

import argparse
import csv
import datetime as dt
import json
import statistics
import sys
from pathlib import Path
from typing import Any

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

BASE_DIR = Path(__file__).resolve().parent
CONFIG_PATH = BASE_DIR / "config.json"
REPORTS_DIR = BASE_DIR / "reports"


def load_config() -> dict[str, Any]:
    with CONFIG_PATH.open("r", encoding="utf-8") as f:
        return json.load(f)


def normalize_channel_url(url: str) -> str:
    url = url.strip().rstrip("/")
    if not url:
        return url
    # Ensure we scan the /videos tab to focus on long-form content
    lower = url.lower()
    if lower.endswith(("/videos", "/shorts", "/streams", "/playlists")):
        return url
    if "youtube.com/@" in lower or "youtube.com/channel/" in lower or "youtube.com/c/" in lower:
        return f"{url}/videos"
    return url


def fetch_channel_videos(
    url: str, max_videos: int, min_duration_seconds: int
) -> list[dict[str, Any]]:
    try:
        import yt_dlp  # type: ignore
    except ImportError as exc:
        raise SystemExit(
            "Thiếu thư viện yt-dlp. Hãy cài bằng:\n"
            "  py -m pip install -r requirements.txt"
        ) from exc

    target = normalize_channel_url(url)

    # 1) Fetch accurate numeric view_count & duration using lang=en
    #    (yt-dlp's flat-playlist parser drops Vietnamese suffixes like "N"=1,000 / "Tr"=1,000,000)
    opts_en = {
        "quiet": True,
        "no_warnings": True,
        "extract_flat": "in_playlist",
        "playlistend": max_videos,
        "ignoreerrors": True,
        "http_headers": {"Accept-Language": "en-US,en;q=0.9"},
        "extractor_args": {"youtube": {"lang": ["en"]}},
    }
    with yt_dlp.YoutubeDL(opts_en) as ydl:
        info = ydl.extract_info(target, download=False)

    if not info:
        return []

    # 2) Fetch original Vietnamese titles using lang=vi (only for title text, never view_count)
    vi_titles: dict[str, str] = {}
    opts_vi = {
        "quiet": True,
        "no_warnings": True,
        "extract_flat": "in_playlist",
        "playlistend": max_videos,
        "ignoreerrors": True,
        "http_headers": {"Accept-Language": "vi-VN,vi;q=0.9"},
        "extractor_args": {"youtube": {"lang": ["vi"]}},
    }
    try:
        with yt_dlp.YoutubeDL(opts_vi) as ydl_vi:
            info_vi = ydl_vi.extract_info(target, download=False)
        for entry_vi in (info_vi.get("entries") or []) if info_vi else []:
            if entry_vi and entry_vi.get("id") and entry_vi.get("title"):
                vi_titles[entry_vi["id"]] = entry_vi["title"].strip()
    except Exception:  # noqa: BLE001
        pass

    entries = info.get("entries") or []
    videos: list[dict[str, Any]] = []
    for entry in entries:
        if not entry:
            continue
        vid_id = entry.get("id") or ""
        vid_url = entry.get("url") or (f"https://www.youtube.com/watch?v={vid_id}" if vid_id else "")
        if not vid_url:
            continue
        if not vid_url.startswith("http"):
            vid_url = f"https://www.youtube.com/watch?v={vid_url}"
        if "/shorts/" in vid_url.lower():
            continue

        duration = entry.get("duration")
        if duration is not None and duration < min_duration_seconds:
            continue

        view_count = entry.get("view_count")
        if view_count is None:
            continue

        title = vi_titles.get(vid_id) or (entry.get("title") or "").strip()
        videos.append(
            {
                "id": vid_id,
                "title": title,
                "url": vid_url,
                "views": int(view_count),
                "duration": int(duration) if duration is not None else None,
                "upload_date": entry.get("upload_date") or "",
            }
        )
    return videos


def fmt_duration(sec: int | None) -> str:
    if sec is None:
        return "?"
    m, s = divmod(sec, 60)
    h, m = divmod(m, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def analyze_channels(
    channels: list[dict[str, Any]],
    max_videos: int,
    min_duration_seconds: int,
    multiplier: float,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    summaries: list[dict[str, Any]] = []
    outliers: list[dict[str, Any]] = []

    for ch in channels:
        name = ch.get("name") or ch.get("url") or "Unknown"
        url = ch.get("url") or ""
        print(f"Đang quét kênh: {name} ...")
        videos = fetch_channel_videos(url, max_videos, min_duration_seconds)
        if not videos:
            print(f"  -> Không lấy được dữ liệu video dài cho kênh {name}.")
            summaries.append({"channel": name, "url": url, "count": 0, "median": 0, "outliers": 0})
            continue

        median_views = statistics.median(v["views"] for v in videos)
        ch_outliers = 0
        for v in videos:
            ratio = (v["views"] / median_views) if median_views > 0 else 0.0
            if ratio >= multiplier:
                ch_outliers += 1
                outliers.append(
                    {
                        "channel": name,
                        "ratio": round(ratio, 2),
                        "views": v["views"],
                        "median": int(median_views),
                        "duration": fmt_duration(v["duration"]),
                        "title": v["title"],
                        "url": v["url"],
                    }
                )
        print(f"  -> {len(videos)} video dài | Median: {int(median_views):,} views | Outliers: {ch_outliers}")
        summaries.append(
            {
                "channel": name,
                "url": url,
                "count": len(videos),
                "median": int(median_views),
                "outliers": ch_outliers,
            }
        )

    outliers.sort(key=lambda x: (x["ratio"], x["views"]), reverse=True)
    return summaries, outliers


def save_reports(
    summaries: list[dict[str, Any]],
    outliers: list[dict[str, Any]],
    multiplier: float,
) -> tuple[Path, Path]:
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    stamp = dt.datetime.now().strftime("%Y%m%d_%H%M%S")
    md_path = REPORTS_DIR / f"outliers_{stamp}.md"
    csv_path = REPORTS_DIR / f"outliers_{stamp}.csv"

    lines = [
        f"# Báo cáo Video Outlier Đối thủ ({dt.datetime.now().strftime('%d/%m/%Y %H:%M')})",
        "",
        f"- Ngưỡng outlier: **≥ {multiplier:.1f}x median view** của chính kênh đó.",
        "",
        "## Tổng quan kênh đã quét",
        "",
        "| Kênh | Số video dài | Median views | Số video Outlier |",
        "|---|---:|---:|---:|",
    ]
    for s in summaries:
        lines.append(f"| {s['channel']} | {s['count']} | {s['median']:,} | {s['outliers']} |")

    lines.extend(["", "## Danh sách Video Outlier nổi bật", ""])
    if not outliers:
        lines.append("_Chưa phát hiện video nào vượt ngưỡng outlier._")
    else:
        lines.append("| Hệ số | Views | Median | Thời lượng | Kênh | Tiêu đề |")
        lines.append("|---:|---:|---:|---:|---|---|")
        for o in outliers:
            title_escaped = o["title"].replace("|", "\\|")
            lines.append(
                f"| **{o['ratio']:.2f}x** | {o['views']:,} | {o['median']:,} | {o['duration']} "
                f"| {o['channel']} | [{title_escaped}]({o['url']}) |"
            )

    md_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    with csv_path.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(
            f, fieldnames=["ratio", "views", "median", "duration", "channel", "title", "url"]
        )
        writer.writeheader()
        writer.writerows(outliers)

    return md_path, csv_path


def main() -> int:
    parser = argparse.ArgumentParser(description="Quét kênh đối thủ YouTube tìm video outlier (yt-dlp).")
    parser.add_argument("--url", help="Quét nhanh 1 kênh bất kỳ (bỏ qua config.json)")
    parser.add_argument("--name", help="Tên hiển thị khi dùng --url")
    parser.add_argument("--max-videos", type=int, help="Số video gần nhất mỗi kênh")
    parser.add_argument("--multiplier", type=float, help="Ngưỡng hệ số so với median (vd: 2.5)")
    parser.add_argument("--min-duration", type=int, help="Thời lượng tối thiểu (giây) để lọc Shorts")
    parser.add_argument("--no-open", action="store_true", help="Không tự mở trình duyệt sau khi quét")
    args = parser.parse_args()

    cfg = load_config().get("outlier_finder", {})
    max_videos = args.max_videos or int(cfg.get("max_videos_per_channel", 25))
    multiplier = args.multiplier or float(cfg.get("outlier_multiplier", 2.5))
    min_duration = args.min_duration or int(cfg.get("min_duration_seconds", 120))

    if args.url:
        channels = [{"name": args.name or args.url, "url": args.url, "enabled": True}]
    else:
        channels = [c for c in cfg.get("channels", []) if c.get("enabled")]

    if not channels:
        print(
            "Chưa có kênh đối thủ nào được bật trong config.json.\n"
            "Hãy sửa outlier_finder.channels (đặt \"enabled\": true) hoặc chạy thử với:\n"
            "  py 1_outlier_finder.py --url \"https://www.youtube.com/@TenKenh/videos\""
        )
        return 0

    summaries, outliers = analyze_channels(channels, max_videos, min_duration, multiplier)
    md_path, csv_path = save_reports(summaries, outliers, multiplier)
    print(f"\nĐã lưu báo cáo:\n  - {md_path}\n  - {csv_path}")
    try:
        from build_dashboard import build_dashboard

        dash = build_dashboard(open_browser=not args.no_open)
        print(f"Đã cập nhật dashboard: {dash}")
    except Exception as exc:  # noqa: BLE001
        print(f"[Cảnh báo] Không tạo được dashboard: {exc}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
