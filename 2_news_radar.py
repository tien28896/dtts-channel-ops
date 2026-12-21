from __future__ import annotations

import argparse
import datetime as dt
import email.utils
import html
import json
import re
import sys
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

BASE_DIR = Path(__file__).resolve().parent
CONFIG_PATH = BASE_DIR / "config.json"
REPORTS_DIR = BASE_DIR / "reports"
DATA_DIR = BASE_DIR / "data"
SEEN_PATH = DATA_DIR / "seen_news.json"

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/128.0 Safari/537.36"
)


def load_config() -> dict[str, Any]:
    with CONFIG_PATH.open("r", encoding="utf-8") as f:
        return json.load(f)


def load_seen() -> set[str]:
    if not SEEN_PATH.exists():
        return set()
    try:
        data = json.loads(SEEN_PATH.read_text(encoding="utf-8"))
        return set(data if isinstance(data, list) else [])
    except (json.JSONDecodeError, OSError):
        return set()


def save_seen(seen: set[str], max_items: int = 3000) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    # Keep bounded size
    items = sorted(seen)[-max_items:]
    SEEN_PATH.write_text(json.dumps(items, ensure_ascii=False, indent=2), encoding="utf-8")


def clean_html(raw: str) -> str:
    txt = html.unescape(raw or "")
    txt = re.sub(r"<[^>]+>", " ", txt)
    txt = re.sub(r"\s+", " ", txt).strip()
    return txt


def parse_pub_date(raw: str | None) -> dt.datetime | None:
    if not raw:
        return None
    # Normalize narrow no-break spaces (e.g. Tuoi Tre uses \u202f before AM/PM)
    raw = re.sub(r"[\u202f\xa0]+", " ", raw).strip()
    try:
        parsed = email.utils.parsedate_to_datetime(raw)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=dt.timezone.utc)
        return parsed.astimezone(dt.timezone.utc)
    except (TypeError, ValueError):
        pass
    try:
        parsed = dt.datetime.fromisoformat(raw.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=dt.timezone.utc)
        return parsed.astimezone(dt.timezone.utc)
    except ValueError:
        pass
    vn_tz = dt.timezone(dt.timedelta(hours=7))
    for fmt in ("%m/%d/%Y %I:%M:%S %p", "%m/%d/%Y %I:%M %p", "%d/%m/%Y %H:%M:%S", "%d/%m/%Y %H:%M"):
        try:
            parsed = dt.datetime.strptime(raw, fmt).replace(tzinfo=vn_tz)
            return parsed.astimezone(dt.timezone.utc)
        except ValueError:
            continue
    return None


def fetch_feed(url: str, source_name: str, max_items: int) -> list[dict[str, Any]]:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=15) as resp:
        raw_bytes = resp.read()

    root = ET.fromstring(raw_bytes)
    items: list[dict[str, Any]] = []

    # RSS 2.0
    rss_items = root.findall(".//channel/item")
    if rss_items:
        for el in rss_items[:max_items]:
            title = clean_html(el.findtext("title") or "")
            link = (el.findtext("link") or "").strip()
            desc = clean_html(el.findtext("description") or "")
            pub = parse_pub_date(el.findtext("pubDate"))
            if title and link:
                items.append(
                    {
                        "source": source_name,
                        "title": title,
                        "link": link,
                        "summary": desc[:260],
                        "published": pub,
                    }
                )
        return items

    # Atom fallback
    ns = {"atom": "http://www.w3.org/2005/Atom"}
    for el in root.findall("atom:entry", ns)[:max_items]:
        title = clean_html(el.findtext("atom:title", default="", namespaces=ns))
        link_el = el.find("atom:link", ns)
        link = link_el.attrib.get("href", "").strip() if link_el is not None else ""
        desc = clean_html(
            el.findtext("atom:summary", default="", namespaces=ns)
            or el.findtext("atom:content", default="", namespaces=ns)
        )
        pub = parse_pub_date(
            el.findtext("atom:updated", default=None, namespaces=ns)
            or el.findtext("atom:published", default=None, namespaces=ns)
        )
        if title and link:
            items.append(
                {
                    "source": source_name,
                    "title": title,
                    "link": link,
                    "summary": desc[:260],
                    "published": pub,
                }
            )
    return items


def keyword_matches(text_lower: str, keyword: str) -> bool:
    kw = keyword.strip().lower()
    if not kw:
        return False
    # For short ASCII tokens like "ai", require word boundaries to avoid matching "tại", "lại", "phải"...
    if kw.isascii() and len(kw) <= 3:
        return re.search(rf"(?<![a-zA-ZÀ-ỹ0-9]){re.escape(kw)}(?![a-zA-ZÀ-ỹ0-9])", text_lower) is not None
    return kw in text_lower


def score_article(
    article: dict[str, Any], keyword_groups: dict[str, dict[str, Any]]
) -> tuple[int, list[str], list[str]]:
    title_l = article["title"].lower()
    combined_l = f"{title_l} {article['summary'].lower()}"
    total_score = 0
    matched_groups: list[str] = []
    matched_keywords: list[str] = []

    for group_name, group_cfg in keyword_groups.items():
        weight = int(group_cfg.get("weight", 1))
        hits = []
        for kw in group_cfg.get("keywords", []):
            if keyword_matches(combined_l, kw):
                bonus = weight + (1 if keyword_matches(title_l, kw) else 0)
                total_score += bonus
                hits.append(kw)
        if hits:
            matched_groups.append(group_name)
            matched_keywords.extend(hits)

    # Deduplicate keywords while preserving order
    unique_kw = list(dict.fromkeys(matched_keywords))
    return total_score, matched_groups, unique_kw


def send_telegram(bot_token: str, chat_id: str, text: str) -> None:
    url = f"https://api.telegram.org/bot{bot_token}/sendMessage"
    payload = urllib.parse.urlencode(
        {"chat_id": chat_id, "text": text[:4000], "disable_web_page_preview": "true"}
    ).encode("utf-8")
    req = urllib.request.Request(url, data=payload, method="POST")
    with urllib.request.urlopen(req, timeout=15) as resp:
        resp.read()


def send_discord(webhook_url: str, text: str) -> None:
    payload = json.dumps({"content": text[:1950]}).encode("utf-8")
    req = urllib.request.Request(
        webhook_url,
        data=payload,
        headers={"Content-Type": "application/json", "User-Agent": USER_AGENT},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
        resp.read()


def format_notification_text(items: list[dict[str, Any]], max_items: int = 10) -> str:
    now_str = dt.datetime.now().strftime("%d/%m/%Y %H:%M")
    lines = [f"🔥 Bản tin Radar ĐTTS 24H ({now_str}) — {len(items)} tin khớp từ khóa", ""]
    for i, item in enumerate(items[:max_items], 1):
        tags = ", ".join(item["groups"])
        lines.append(f"{i}. [{item['score']}đ | {tags}] {item['title']}")
        lines.append(f"   ({item['source']}) {item['link']}")
    return "\n".join(lines)


def save_report(items: list[dict[str, Any]], total_scanned: int) -> Path:
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    stamp = dt.datetime.now().strftime("%Y%m%d_%H%M%S")
    md_path = REPORTS_DIR / f"news_radar_{stamp}.md"
    now_str = dt.datetime.now().strftime("%d/%m/%Y %H:%M")

    lines = [
        f"# Bản tin Radar Thời sự ({now_str})",
        "",
        f"- Tổng số bài đã quét: **{total_scanned}**",
        f"- Số tin nổi bật khớp từ khóa: **{len(items)}**",
        "",
    ]
    if not items:
        lines.append("_Chưa có tin mới vượt ngưỡng điểm._")
    else:
        for i, item in enumerate(items, 1):
            pub_str = (
                item["published"].astimezone().strftime("%d/%m %H:%M")
                if item["published"]
                else "n/a"
            )
            groups = ", ".join(item["groups"])
            kws = ", ".join(item["keywords"][:6])
            lines.append(f"### {i}. [{item['score']}đ] [{item['title']}]({item['link']})")
            lines.append(f"- **Nguồn:** {item['source']} · **Đăng lúc:** {pub_str}")
            lines.append(f"- **Nhóm:** {groups} · **Từ khóa:** `{kws}`")
            if item["summary"]:
                lines.append(f"- {item['summary']}")
            lines.append("")

    md_path.write_text("\n".join(lines), encoding="utf-8")
    return md_path


def main() -> int:
    parser = argparse.ArgumentParser(description="Gom tin nóng RSS Việt Nam & lọc từ khóa cho ĐTTS 24H.")
    parser.add_argument("--ignore-seen", action="store_true", help="Không bỏ qua tin đã xem trước đó")
    parser.add_argument("--min-score", type=int, help="Ngưỡng điểm tối thiểu")
    parser.add_argument("--no-notify", action="store_true", help="Không gửi thông báo Telegram/Discord")
    parser.add_argument("--no-open", action="store_true", help="Không tự mở trình duyệt sau khi quét")
    args = parser.parse_args()

    cfg = load_config().get("news_radar", {})
    feeds = [f for f in cfg.get("feeds", []) if f.get("enabled", True)]
    kw_groups = cfg.get("keyword_groups", {})
    lookback_hours = int(cfg.get("lookback_hours", 36))
    max_per_feed = int(cfg.get("max_items_per_feed", 25))
    min_score = args.min_score if args.min_score is not None else int(cfg.get("min_score", 2))

    cutoff = dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=lookback_hours)
    seen = set() if args.ignore_seen else load_seen()
    new_seen = set(seen)
    total_scanned = 0
    matched: list[dict[str, Any]] = []
    seen_titles: set[str] = set()

    for feed in feeds:
        name = feed.get("name") or feed.get("url")
        url = feed.get("url") or ""
        try:
            articles = fetch_feed(url, name, max_per_feed)
        except Exception as exc:  # noqa: BLE001
            print(f"[Lỗi RSS] {name}: {exc}")
            continue

        total_scanned += len(articles)
        for art in articles:
            link = art["link"]
            if link in seen:
                continue
            title_norm = re.sub(r"\W+", " ", art["title"].lower()).strip()
            if title_norm in seen_titles:
                continue
            if art["published"] and art["published"] < cutoff:
                continue

            score, groups, kws = score_article(art, kw_groups)
            if score >= min_score:
                art["score"] = score
                art["groups"] = groups
                art["keywords"] = kws
                matched.append(art)
                seen_titles.add(title_norm)
                new_seen.add(link)

    matched.sort(key=lambda x: (x["score"], x["published"] or dt.datetime.min.replace(tzinfo=dt.timezone.utc)), reverse=True)
    report_path = save_report(matched, total_scanned)

    if not args.ignore_seen and matched:
        save_seen(new_seen)

    print(f"Đã quét {total_scanned} bài từ {len(feeds)} nguồn RSS -> {len(matched)} tin khớp từ khóa (≥ {min_score}đ).")
    for i, item in enumerate(matched[:10], 1):
        print(f"  {i:2d}. [{item['score']}đ | {', '.join(item['groups'])}] {item['title']} ({item['source']})")
    print(f"\nĐã lưu bản tin tại: {report_path}")
    try:
        from build_dashboard import build_dashboard

        dash = build_dashboard(open_browser=not args.no_open)
        print(f"Đã cập nhật dashboard: {dash}")
    except Exception as exc:  # noqa: BLE001
        print(f"[Cảnh báo] Không tạo được dashboard: {exc}")

    if matched and not args.no_notify:
        notif_cfg = cfg.get("notifications", {})
        msg = format_notification_text(matched)
        tg = notif_cfg.get("telegram", {})
        if tg.get("enabled") and tg.get("bot_token") and tg.get("chat_id"):
            try:
                send_telegram(tg["bot_token"], str(tg["chat_id"]), msg)
                print("Đã gửi thông báo Telegram.")
            except Exception as exc:  # noqa: BLE001
                print(f"[Lỗi Telegram] {exc}")
        dc = notif_cfg.get("discord", {})
        if dc.get("enabled") and dc.get("webhook_url"):
            try:
                send_discord(dc["webhook_url"], msg)
                print("Đã gửi thông báo Discord.")
            except Exception as exc:  # noqa: BLE001
                print(f"[Lỗi Discord] {exc}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
