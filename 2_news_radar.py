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
LATEST_JSON_PATH = REPORTS_DIR / "news_latest.json"

GOOGLE_TRENDS_VN_URL = "https://trends.google.com/trending/rss?geo=VN"
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/128.0 Safari/537.36"
)

VN_STOPWORDS = {
    "và", "của", "cho", "với", "trong", "ngoài", "trên", "dưới", "theo", "từ", "đến",
    "tại", "về", "sau", "trước", "khi", "vì", "do", "bị", "được", "là", "có", "không",
    "đã", "đang", "sẽ", "vẫn", "cũng", "chỉ", "hơn", "nhiều", "một", "hai", "ba",
    "người", "năm", "ngày", "tháng", "việt", "nam", "tp", "hcm", "hà", "nội", "tin",
    "tức", "mới", "nhất", "nóng", "vụ", "làm", "ra", "vào", "lên", "xuống", "này", "đó",
    "những", "các", "cả", "để", "nhưng", "mà", "thì", "hay", "hoặc", "nếu", "sao",
    "gì", "ai", "nào", "đây", "đấy", "chưa", "rồi", "lại", "nữa", "rất", "quá", "thêm",
}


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


def fetch_google_trends_vn(max_items: int = 15) -> list[dict[str, str]]:
    try:
        req = urllib.request.Request(GOOGLE_TRENDS_VN_URL, headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(req, timeout=12) as resp:
            raw_bytes = resp.read()
        root = ET.fromstring(raw_bytes)
        ns = {"ht": "https://trends.google.com/trending/rss"}
        trends: list[dict[str, str]] = []
        for el in root.findall(".//channel/item")[:max_items]:
            term = clean_html(el.findtext("title") or "")
            traffic = clean_html(el.findtext("ht:approx_traffic", default="", namespaces=ns))
            if term:
                trends.append({"term": term, "traffic": traffic})
        return trends
    except Exception as exc:  # noqa: BLE001
        print(f"[Lỗi Google Trends VN] {exc}")
        return []


def fetch_feed(url: str, source_name: str, max_items: int) -> list[dict[str, Any]]:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=15) as resp:
        raw_bytes = resp.read()

    root = ET.fromstring(raw_bytes)
    items: list[dict[str, Any]] = []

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
    if kw.isascii() and len(kw) <= 3:
        return re.search(rf"(?<![a-zA-ZÀ-ỹ0-9]){re.escape(kw)}(?![a-zA-ZÀ-ỹ0-9])", text_lower) is not None
    return kw in text_lower


def extract_brand(source_name: str) -> str:
    s = (source_name or "").strip()
    for brand in ("VnExpress", "Tuổi Trẻ", "Thanh Niên", "Dân Trí", "VietNamNet", "Lao Động", "Tiền Phong", "CafeF"):
        if s.lower().startswith(brand.lower()):
            return brand
    return s.split()[0] if s else source_name


def title_tokens(title: str) -> set[str]:
    clean = re.sub(r"[^\wÀ-ỹ\s]", " ", (title or "").lower())
    return {t for t in clean.split() if len(t) >= 2 and t not in VN_STOPWORDS}


def annotate_cross_sources(articles: list[dict[str, Any]]) -> None:
    brands = [extract_brand(a["source"]) for a in articles]
    tok_sets = [title_tokens(a["title"]) for a in articles]
    n = len(articles)

    for i in range(n):
        ti = tok_sets[i]
        matched_brands = {brands[i]}
        if len(ti) >= 3:
            for j in range(n):
                if i == j or brands[j] in matched_brands:
                    continue
                tj = tok_sets[j]
                if len(tj) < 3:
                    continue
                overlap = len(ti & tj)
                min_len = min(len(ti), len(tj))
                if overlap >= 4 or (overlap >= 3 and overlap / min_len >= 0.45):
                    matched_brands.add(brands[j])
        articles[i]["cross_brands"] = sorted(matched_brands)
        articles[i]["cross_count"] = len(matched_brands)


def score_article(
    article: dict[str, Any],
    keyword_groups: dict[str, dict[str, Any]],
    trends: list[dict[str, str]],
    now_utc: dt.datetime,
) -> tuple[int, int, list[str], list[str], list[str]]:
    title_l = article["title"].lower()
    combined_l = f"{title_l} {article['summary'].lower()}"

    topic_score = 0
    matched_groups: list[str] = []
    matched_keywords: list[str] = []

    for group_name, group_cfg in keyword_groups.items():
        weight = int(group_cfg.get("weight", 1))
        # Sort longer phrases first so e.g. "bắt tạm giam" blocks counting "tạm giam" again
        kws = sorted(group_cfg.get("keywords", []), key=lambda x: len(x), reverse=True)
        chosen: list[str] = []
        grp_score = 0
        for kw in kws:
            kw_l = kw.strip().lower()
            if not kw_l or any(kw_l in c.lower() for c in chosen):
                continue
            if keyword_matches(combined_l, kw_l):
                bonus = weight + (1 if keyword_matches(title_l, kw_l) else 0)
                grp_score += bonus
                chosen.append(kw)
        if chosen:
            # Cap each group at 4 points to prevent synonym stacking
            topic_score += min(grp_score, 4)
            matched_groups.append(group_name)
            matched_keywords.extend(chosen)

    # Real heat signal 1: cross-newspaper coverage
    cross_count = int(article.get("cross_count", 1))
    cross_bonus = max(0, cross_count - 1) * 4

    # Real heat signal 2: Google Trends VN match
    trend_hits: list[str] = []
    for tr in trends:
        term = tr["term"].strip()
        if len(term) >= 3 and keyword_matches(combined_l, term):
            trend_hits.append(term)
    trend_bonus = 5 if trend_hits else 0

    # Freshness bonus: within last 6 hours
    fresh_bonus = 0
    pub = article.get("published")
    if pub and (now_utc - pub).total_seconds() <= 6 * 3600:
        fresh_bonus = 2

    total_score = topic_score + cross_bonus + trend_bonus + fresh_bonus
    unique_kw = list(dict.fromkeys(matched_keywords))
    return total_score, topic_score, matched_groups, unique_kw, trend_hits[:3]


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
    lines = [f"🔥 Bản tin Radar ĐTTS 24H ({now_str}) — {len(items)} tin nổi bật", ""]
    for i, item in enumerate(items[:max_items], 1):
        badges = []
        if item.get("cross_count", 1) >= 2:
            badges.append(f"{item['cross_count']} báo")
        if item.get("trend_hits"):
            badges.append("Trend VN")
        tag_str = " | ".join(badges + item["groups"])
        lines.append(f"{i}. [{item['score']}đ | {tag_str}] {item['title']}")
        lines.append(f"   ({item['source']}) {item['link']}")
    return "\n".join(lines)


def save_reports(
    items: list[dict[str, Any]], total_scanned: int, trends: list[dict[str, str]]
) -> Path:
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    now_dt = dt.datetime.now()
    stamp = now_dt.strftime("%Y%m%d_%H%M%S")
    md_path = REPORTS_DIR / f"news_radar_{stamp}.md"
    now_str = now_dt.strftime("%d/%m/%Y %H:%M")

    # Structured JSON for build_dashboard.py (preserves cross-source & Google Trends signals)
    json_items = []
    for item in items:
        pub_str = (
            item["published"].astimezone().strftime("%d/%m %H:%M")
            if item["published"]
            else "n/a"
        )
        json_items.append(
            {
                "score": item["score"],
                "topic_score": item.get("topic_score", 0),
                "cross_count": item.get("cross_count", 1),
                "cross_brands": item.get("cross_brands", []),
                "trend_hits": item.get("trend_hits", []),
                "title": item["title"],
                "url": item["link"],
                "source": item["source"],
                "published": pub_str,
                "groups": item["groups"],
                "keywords": ", ".join(item["keywords"][:6]),
                "summary": item["summary"],
            }
        )
    LATEST_JSON_PATH.write_text(
        json.dumps(
            {
                "updated_at": now_str,
                "total_scanned": total_scanned,
                "trends": trends,
                "items": json_items,
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )

    lines = [
        f"# Bản tin Radar Thời sự ({now_str})",
        "",
        f"- Tổng số bài đã quét: **{total_scanned}**",
        f"- Số tin nổi bật: **{len(items)}**",
    ]
    if trends:
        tr_line = ", ".join(f"{t['term']} ({t['traffic']})" if t["traffic"] else t["term"] for t in trends[:10])
        lines.append(f"- Google Trends VN: {tr_line}")
    lines.append("")

    if not items:
        lines.append("_Chưa có tin mới vượt ngưỡng điểm._")
    else:
        for i, item in enumerate(items, 1):
            pub_str = (
                item["published"].astimezone().strftime("%d/%m %H:%M")
                if item["published"]
                else "n/a"
            )
            groups = ", ".join(item["groups"]) or "Tin nóng"
            kws = ", ".join(item["keywords"][:6])
            signals = []
            if item.get("cross_count", 1) >= 2:
                signals.append(f"🔥 {item['cross_count']} báo cùng đưa ({', '.join(item['cross_brands'])})")
            if item.get("trend_hits"):
                signals.append(f"📈 Trend VN: {', '.join(item['trend_hits'])}")
            sig_str = f" · {' | '.join(signals)}" if signals else ""
            lines.append(f"### {i}. [{item['score']}đ] [{item['title']}]({item['link']})")
            lines.append(f"- **Nguồn:** {item['source']} · **Đăng lúc:** {pub_str}{sig_str}")
            lines.append(f"- **Nhóm:** {groups} · **Từ khóa:** `{kws}`")
            if item["summary"]:
                lines.append(f"- {item['summary']}")
            lines.append("")

    md_path.write_text("\n".join(lines), encoding="utf-8")
    return md_path


def main() -> int:
    parser = argparse.ArgumentParser(description="Gom tin nóng RSS Việt Nam + Google Trends VN.")
    parser.add_argument("--ignore-seen", action="store_true", help="Không bỏ qua tin đã xem trước đó")
    parser.add_argument("--min-score", type=int, help="Ngưỡng điểm tối thiểu")
    parser.add_argument("--no-notify", action="store_true", help="Không gửi thông báo Telegram/Discord")
    parser.add_argument("--no-open", action="store_true", help="Không tự mở trình duyệt sau khi quét")
    args = parser.parse_args()

    cfg = load_config().get("news_radar", {})
    feeds = [f for f in cfg.get("feeds", []) if f.get("enabled", True)]
    kw_groups = cfg.get("keyword_groups", {})
    lookback_hours = int(cfg.get("lookback_hours", 24))
    max_per_feed = int(cfg.get("max_items_per_feed", 25))
    min_score = args.min_score if args.min_score is not None else int(cfg.get("min_score", 2))

    now_utc = dt.datetime.now(dt.timezone.utc)
    cutoff = now_utc - dt.timedelta(hours=lookback_hours)
    seen = set() if args.ignore_seen else load_seen()
    new_seen = set(seen)
    total_scanned = 0
    pool: list[dict[str, Any]] = []
    seen_titles: set[str] = set()

    trends = fetch_google_trends_vn(max_items=15)
    print(f"Google Trends VN: lấy được {len(trends)} từ khóa đang tìm kiếm nóng.")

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
            seen_titles.add(title_norm)
            pool.append(art)

    # Detect stories covered simultaneously by multiple distinct newspapers
    annotate_cross_sources(pool)

    matched: list[dict[str, Any]] = []
    for art in pool:
        score, topic_score, groups, kws, trend_hits = score_article(art, kw_groups, trends, now_utc)
        is_real_hot = art.get("cross_count", 1) >= 2 or bool(trend_hits)
        if score >= min_score or is_real_hot:
            art["score"] = score
            art["topic_score"] = topic_score
            art["groups"] = groups
            art["keywords"] = kws
            art["trend_hits"] = trend_hits
            matched.append(art)
            new_seen.add(art["link"])

    matched.sort(
        key=lambda x: (
            x["score"],
            x.get("cross_count", 1),
            x["published"] or dt.datetime.min.replace(tzinfo=dt.timezone.utc),
        ),
        reverse=True,
    )
    report_path = save_reports(matched, total_scanned, trends)

    if not args.ignore_seen and matched:
        save_seen(new_seen)

    multi_cnt = sum(1 for x in matched if x.get("cross_count", 1) >= 2)
    trend_cnt = sum(1 for x in matched if x.get("trend_hits"))
    print(
        f"Đã quét {total_scanned} bài từ {len(feeds)} nguồn RSS -> {len(matched)} tin nổi bật "
        f"(nhiều báo cùng đưa: {multi_cnt}, trùng Trend VN: {trend_cnt})."
    )
    for i, item in enumerate(matched[:10], 1):
        sigs = []
        if item.get("cross_count", 1) >= 2:
            sigs.append(f"{item['cross_count']} báo")
        if item.get("trend_hits"):
            sigs.append("Trend VN")
        sig_txt = f" | {' + '.join(sigs)}" if sigs else ""
        print(f"  {i:2d}. [{item['score']}đ{sig_txt}] {item['title']} ({item['source']})")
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
