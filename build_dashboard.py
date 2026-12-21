from __future__ import annotations

import csv
import datetime as dt
import json
import re
import sys
import webbrowser
from pathlib import Path
from typing import Any

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

BASE_DIR = Path(__file__).resolve().parent
REPORTS_DIR = BASE_DIR / "reports"
DASHBOARD_PATH = BASE_DIR / "dashboard.html"


def _latest_file(pattern: str) -> Path | None:
    if not REPORTS_DIR.exists():
        return None
    files = list(REPORTS_DIR.glob(pattern))
    return max(files, key=lambda p: p.stat().st_mtime) if files else None


def load_latest_outliers() -> tuple[list[dict[str, Any]], list[dict[str, Any]], str]:
    csv_path = _latest_file("outliers_*.csv")
    md_path = _latest_file("outliers_*.md")
    outliers: list[dict[str, Any]] = []
    summaries: list[dict[str, Any]] = []
    updated_at = "Chưa có dữ liệu"

    if csv_path and csv_path.exists():
        updated_at = dt.datetime.fromtimestamp(csv_path.stat().st_mtime).strftime("%d/%m/%Y %H:%M")
        with csv_path.open("r", encoding="utf-8-sig", newline="") as f:
            for row in csv.DictReader(f):
                try:
                    outliers.append(
                        {
                            "ratio": float(row.get("ratio") or 0),
                            "views": int(float(row.get("views") or 0)),
                            "median": int(float(row.get("median") or 0)),
                            "duration": (row.get("duration") or "").strip(),
                            "channel": (row.get("channel") or "").strip(),
                            "title": (row.get("title") or "").strip(),
                            "url": (row.get("url") or "").strip(),
                        }
                    )
                except ValueError:
                    continue

    if md_path and md_path.exists():
        text = md_path.read_text(encoding="utf-8", errors="replace")
        # Parse summary table rows: | Channel | count | median | outliers |
        in_summary = False
        for line in text.splitlines():
            if line.strip().startswith("## Tổng quan"):
                in_summary = True
                continue
            if in_summary and line.strip().startswith("## "):
                break
            if in_summary and line.strip().startswith("|") and not line.strip().startswith("|---"):
                parts = [p.strip() for p in line.strip().strip("|").split("|")]
                if len(parts) == 4 and parts[0] != "Kênh":
                    try:
                        summaries.append(
                            {
                                "channel": parts[0],
                                "count": int(parts[1].replace(",", "")),
                                "median": int(parts[2].replace(",", "")),
                                "outliers": int(parts[3].replace(",", "")),
                            }
                        )
                    except ValueError:
                        continue

    return summaries, outliers, updated_at


def load_latest_news() -> tuple[list[dict[str, Any]], int, str, list[dict[str, str]]]:
    json_path = REPORTS_DIR / "news_latest.json"
    if json_path.exists():
        try:
            payload = json.loads(json_path.read_text(encoding="utf-8"))
            return (
                payload.get("items") or [],
                int(payload.get("total_scanned") or 0),
                payload.get("updated_at") or "Chưa có dữ liệu",
                payload.get("trends") or [],
            )
        except Exception:  # noqa: BLE001
            pass

    md_path = _latest_file("news_radar_*.md")
    if not md_path or not md_path.exists():
        return [], 0, "Chưa có dữ liệu", []

    updated_at = dt.datetime.fromtimestamp(md_path.stat().st_mtime).strftime("%d/%m/%Y %H:%M")
    text = md_path.read_text(encoding="utf-8", errors="replace")
    m_total = re.search(r"Tổng số bài đã quét:\s*\*\*(\d+)\*\*", text)
    total_scanned = int(m_total.group(1)) if m_total else 0

    items: list[dict[str, Any]] = []
    cur: dict[str, Any] | None = None
    for line in text.splitlines():
        m_head = re.match(r"^###\s+\d+\.\s+\[(\d+)đ\]\s+\[(.*?)\]\((https?://[^)]+)\)", line.strip())
        if m_head:
            if cur:
                items.append(cur)
            cur = {
                "score": int(m_head.group(1)),
                "topic_score": int(m_head.group(1)),
                "cross_count": 1,
                "cross_brands": [],
                "trend_hits": [],
                "title": m_head.group(2).strip(),
                "url": m_head.group(3).strip(),
                "source": "",
                "published": "",
                "groups": [],
                "keywords": "",
                "summary": "",
            }
            continue
        if not cur:
            continue
        s = line.strip()
        m_src = re.match(r"^- \*\*Nguồn:\*\*\s*(.*?)\s*·\s*\*\*Đăng lúc:\*\*\s*(.*)$", s)
        if m_src:
            cur["source"] = m_src.group(1).strip()
            cur["published"] = m_src.group(2).strip().split("·")[0].strip()
            continue
        m_grp = re.match(r"^- \*\*Nhóm:\*\*\s*(.*?)\s*·\s*\*\*Từ khóa:\*\*\s*`?(.*?)`?$", s)
        if m_grp:
            cur["groups"] = [g.strip() for g in m_grp.group(1).split(",") if g.strip()]
            cur["keywords"] = m_grp.group(2).strip()
            continue
        if s.startswith("- ") and not cur["summary"]:
            cur["summary"] = s[2:].strip()
    if cur:
        items.append(cur)

    return items, total_scanned, updated_at, []


def build_html(data: dict[str, Any]) -> str:
    payload = json.dumps(data, ensure_ascii=False).replace("</", "<\\/")
    return f"""<!DOCTYPE html>
<html lang="vi">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Channel Ops — Đối Thoại Thời Sự 24H</title>
  <meta name="theme-color" content="#0b0f17" />
  <meta name="apple-mobile-web-app-capable" content="yes" />
  <meta name="apple-mobile-web-app-status-bar-style" content="black-translucent" />
  <meta name="apple-mobile-web-app-title" content="Channel Ops" />
  <link rel="manifest" href="manifest.json" />
  <link rel="icon" type="image/svg+xml" href="icon.svg" />
  <link rel="apple-touch-icon" href="icon.svg" />
  <style>
    :root {{
      --bg: #0b0f17;
      --panel: #131a26;
      --panel-2: #192233;
      --border: #253147;
      --text: #e8eef9;
      --muted: #8fa0bc;
      --accent: #38bdf8;
      --red: #f87171;
      --amber: #fbbf24;
      --green: #34d399;
      --purple: #a78bfa;
    }}
    * {{ box-sizing: border-box; margin: 0; padding: 0; }}
    body {{
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      background: var(--bg);
      color: var(--text);
      line-height: 1.5;
      padding: 20px;
    }}
    .wrap {{ max-width: 1280px; margin: 0 auto; }}
    header {{
      display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center;
      gap: 12px; margin-bottom: 18px; padding-bottom: 14px; border-bottom: 1px solid var(--border);
    }}
    header h1 {{ font-size: 22px; font-weight: 700; display: flex; align-items: center; gap: 10px; }}
    header h1 span.tag {{
      font-size: 11px; font-weight: 600; background: rgba(56,189,248,.16); color: var(--accent);
      border: 1px solid rgba(56,189,248,.35); padding: 2px 8px; border-radius: 999px;
    }}
    .meta-times {{ color: var(--muted); font-size: 12px; display: flex; gap: 16px; flex-wrap: wrap; }}
    .kpis {{
      display: grid; grid-template-columns: repeat(auto-fit, minmax(190px, 1fr)); gap: 12px; margin-bottom: 18px;
    }}
    .kpi {{
      background: var(--panel); border: 1px solid var(--border); border-radius: 12px; padding: 14px 16px;
    }}
    .kpi .label {{ font-size: 12px; color: var(--muted); margin-bottom: 4px; }}
    .kpi .val {{ font-size: 24px; font-weight: 700; }}
    .kpi .sub {{ font-size: 11px; color: var(--muted); margin-top: 2px; }}
    .tabs {{
      display: flex; gap: 8px; margin-bottom: 16px; flex-wrap: wrap;
    }}
    .tab {{
      background: var(--panel); border: 1px solid var(--border); color: var(--muted);
      padding: 9px 16px; border-radius: 10px; cursor: pointer; font-size: 14px; font-weight: 600;
      transition: all .15s;
    }}
    .tab:hover {{ color: var(--text); border-color: #3a4b6b; }}
    .tab.active {{
      background: rgba(56,189,248,.14); color: var(--accent); border-color: rgba(56,189,248,.5);
    }}
    .controls {{
      display: flex; flex-wrap: wrap; gap: 10px; align-items: center; margin-bottom: 14px;
      background: var(--panel); border: 1px solid var(--border); padding: 12px; border-radius: 12px;
    }}
    .controls input, .controls select {{
      background: var(--panel-2); color: var(--text); border: 1px solid var(--border);
      padding: 8px 12px; border-radius: 8px; font-size: 13px; outline: none;
    }}
    .controls input {{ flex: 1; min-width: 200px; }}
    .controls input:focus, .controls select:focus {{ border-color: var(--accent); }}
    .chips {{ display: flex; flex-wrap: wrap; gap: 6px; margin-bottom: 14px; }}
    .chip {{
      background: var(--panel); border: 1px solid var(--border); color: var(--muted);
      font-size: 12px; padding: 5px 11px; border-radius: 999px; cursor: pointer;
    }}
    .chip.active {{ background: var(--accent); color: #08121d; border-color: var(--accent); font-weight: 600; }}
    .grid {{
      display: grid; grid-template-columns: repeat(auto-fill, minmax(360px, 1fr)); gap: 12px;
    }}
    .card {{
      background: var(--panel); border: 1px solid var(--border); border-radius: 12px; padding: 14px 16px;
      display: flex; flex-direction: column; gap: 8px; transition: border-color .15s, transform .15s;
    }}
    .card:hover {{ border-color: #3d5278; transform: translateY(-1px); }}
    .card-top {{ display: flex; justify-content: space-between; align-items: center; gap: 8px; }}
    .badge {{
      font-size: 12px; font-weight: 700; padding: 3px 9px; border-radius: 999px; white-space: nowrap;
    }}
    .b-hot {{ background: rgba(248,113,113,.16); color: var(--red); border: 1px solid rgba(248,113,113,.4); }}
    .b-mid {{ background: rgba(251,191,36,.15); color: var(--amber); border: 1px solid rgba(251,191,36,.4); }}
    .b-ok {{ background: rgba(52,211,153,.14); color: var(--green); border: 1px solid rgba(52,211,153,.35); }}
    .b-grp {{ background: rgba(167,139,250,.14); color: var(--purple); border: 1px solid rgba(167,139,250,.35); font-size: 11px; }}
    .ch-name {{ font-size: 12px; color: var(--accent); font-weight: 600; }}
    .card a.title {{
      color: var(--text); text-decoration: none; font-size: 15px; font-weight: 600; line-height: 1.4;
    }}
    .card a.title:hover {{ color: var(--accent); text-decoration: underline; }}
    .stats-row {{
      display: flex; gap: 12px; font-size: 12px; color: var(--muted); flex-wrap: wrap;
    }}
    .stats-row strong {{ color: var(--text); }}
    .summary {{ font-size: 13px; color: #b7c4da; }}
    .bar-wrap {{
      height: 6px; background: var(--panel-2); border-radius: 999px; overflow: hidden; margin-top: 2px;
    }}
    .bar-fill {{ height: 100%; border-radius: 999px; background: linear-gradient(90deg, var(--accent), var(--red)); }}
    .table-wrap {{
      background: var(--panel); border: 1px solid var(--border); border-radius: 12px; overflow-x: auto;
    }}
    table {{ width: 100%; border-collapse: collapse; font-size: 13px; }}
    th, td {{ padding: 12px 14px; text-align: left; border-bottom: 1px solid var(--border); }}
    th {{ color: var(--muted); font-weight: 600; background: var(--panel-2); }}
    td.num, th.num {{ text-align: right; }}
    tr:last-child td {{ border-bottom: none; }}
    .empty {{ color: var(--muted); padding: 28px; text-align: center; background: var(--panel); border-radius: 12px; border: 1px dashed var(--border); }}
    .hidden {{ display: none !important; }}
    .action-row {{ display: flex; gap: 8px; flex-wrap: wrap; align-items: center; }}
    .btn-act {{
      background: var(--panel-2); color: var(--text); border: 1px solid var(--border);
      padding: 8px 13px; border-radius: 9px; font-size: 13px; font-weight: 600; cursor: pointer;
      transition: all .15s;
    }}
    .btn-act:hover:not(:disabled) {{ border-color: var(--accent); color: var(--accent); }}
    .btn-act:disabled {{ opacity: 0.55; cursor: wait; }}
    .btn-hot {{ background: rgba(248,113,113,.15); border-color: rgba(248,113,113,.45); color: #fecaca; }}
    .btn-hot:hover:not(:disabled) {{ background: rgba(248,113,113,.25); color: #fff; border-color: var(--red); }}
    .btn-rss {{ background: rgba(56,189,248,.14); border-color: rgba(56,189,248,.45); color: #bae6fd; }}
    .btn-rss:hover:not(:disabled) {{ background: rgba(56,189,248,.24); color: #fff; border-color: var(--accent); }}
    .status-toast {{
      font-size: 13px; padding: 9px 14px; border-radius: 10px; margin-bottom: 14px;
      background: var(--panel); border: 1px solid var(--border); color: var(--text);
    }}
    .status-toast.ok {{ border-color: rgba(52,211,153,.5); color: var(--green); }}
    .status-toast.err {{ border-color: rgba(248,113,113,.5); color: var(--red); }}
    .foot {{ margin-top: 24px; text-align: center; color: var(--muted); font-size: 12px; }}
    .cloud-badge {{
      font-size: 12px; color: var(--green); background: rgba(52,211,153,.12);
      border: 1px solid rgba(52,211,153,.35); padding: 6px 12px; border-radius: 999px; font-weight: 600;
    }}
    @media (max-width: 640px) {{
      body {{ padding: 12px; }}
      header h1 {{ font-size: 18px; }}
      .grid {{ grid-template-columns: 1fr; }}
      .kpis {{ grid-template-columns: repeat(2, 1fr); gap: 8px; }}
      .kpi {{ padding: 11px 12px; }}
      .kpi .val {{ font-size: 20px; }}
      .tab {{ padding: 8px 12px; font-size: 13px; }}
      .controls {{ padding: 10px; }}
      .btn-act {{ flex: 1; text-align: center; }}
    }}
  </style>
</head>
<body>
  <div class="wrap">
    <header>
      <div>
        <h1>📡 Channel Ops Dashboard <span class="tag">Đối Thoại Thời Sự 24H</span></h1>
        <div class="meta-times" style="margin-top:6px;">
          <span>Outlier cập nhật: <strong id="t-out"></strong></span>
          <span>Tin nóng RSS: <strong id="t-news"></strong></span>
        </div>
      </div>
      <div class="action-row">
        <button id="btn-run-outlier" class="btn-act btn-hot" onclick="runChannelOp('outlier')">🔥 Quét đối thủ</button>
        <button id="btn-run-news" class="btn-act btn-rss" onclick="runChannelOp('news')">📰 Quét tin nóng RSS</button>
      </div>
    </header>
    <div id="op-toast" class="status-toast hidden"></div>

    <section class="kpis" id="kpis"></section>

    <div class="tabs">
      <button class="tab active" data-tab="outliers">🔥 Video Outlier đối thủ</button>
      <button class="tab" data-tab="news">📰 Tin nóng RSS</button>
      <button class="tab" data-tab="channels">📊 Tổng quan kênh</button>
    </div>

    <div id="view-outliers">
      <div class="controls">
        <input id="o-search" type="text" placeholder="Tìm theo tiêu đề (vd: vàng, bất động sản, lãi suất, AI)..." />
        <select id="o-sort">
          <option value="ratio">Sắp xếp: Hệ số Outlier cao nhất</option>
          <option value="views">Sắp xếp: Lượt xem cao nhất</option>
        </select>
        <label style="font-size:12px;color:var(--muted);display:flex;align-items:center;gap:6px;">
          <input id="o-minviews" type="checkbox" style="min-width:auto;flex:none;" /> Ẩn kênh &lt; 1.000 views
        </label>
      </div>
      <div class="chips" id="o-chips"></div>
      <div class="grid" id="o-grid"></div>
    </div>

    <div id="view-news" class="hidden">
      <div id="trends-box" class="controls hidden" style="flex-direction:column; align-items:flex-start; gap:8px; margin-bottom:12px;">
        <div style="font-size:12px; color:var(--amber); font-weight:700;">📈 Đang tìm kiếm nóng tại Việt Nam (Google Trends RSS — bấm để lọc tin):</div>
        <div id="trends-chips" class="chips" style="margin-bottom:0;"></div>
      </div>
      <div class="controls">
        <input id="n-search" type="text" placeholder="Tìm trong bản tin RSS..." />
        <select id="n-sort">
          <option value="newest" selected>Sắp xếp: Mới nhất</option>
          <option value="score">Sắp xếp: Độ nóng (báo + Trend + chủ đề)</option>
          <option value="source">Sắp xếp: Theo nguồn báo</option>
        </select>
        <label style="font-size:12px;color:var(--muted);display:flex;align-items:center;gap:6px;">
          <input id="n-today" type="checkbox" style="min-width:auto;flex:none;" /> Chỉ tin hôm nay
        </label>
        <label style="font-size:12px;color:var(--muted);display:flex;align-items:center;gap:6px;">
          <input id="n-hotonly" type="checkbox" style="min-width:auto;flex:none;" /> Chỉ tin nóng (≥2 báo / Trend)
        </label>
      </div>
      <div class="chips" id="n-chips"></div>
      <div class="grid" id="n-grid"></div>
    </div>

    <div id="view-channels" class="hidden">
      <div class="table-wrap" id="c-table"></div>
    </div>

    <div class="foot">Chạy lại <code>chay_outlier.bat</code> hoặc <code>chay_news_radar.bat</code> để làm mới dữ liệu — file này chạy tĩnh, không tốn RAM nền.</div>
  </div>

  <script>
    const DATA = {payload};
    // Detect GitHub Pages cloud mode (static auto-updated site)
    if (location.hostname.endsWith("github.io")) {{
      const row = document.querySelector(".action-row");
      if (row) row.innerHTML = `<span class="cloud-badge">☁️ Tự cập nhật 6h17 · 11h17 · 17h17 (VN)</span>`;
    }}
    async function runChannelOp(tool) {{
      const toastEl = document.getElementById("op-toast");
      const btnO = document.getElementById("btn-run-outlier");
      const btnN = document.getElementById("btn-run-news");
      if (location.protocol === "file:") {{
        toastEl.className = "status-toast err";
        toastEl.textContent = "Để bấm chạy trực tiếp tại đây, hãy mở Dashboard từ nút '📡 Channel Ops' trên thanh trên cùng của Auto Video Studio (hoặc chạy file .bat trong thư mục Channel Ops).";
        return;
      }}
      const label = tool === "outlier" ? "đối thủ & video outlier" : "tin nóng RSS";
      btnO.disabled = true; btnN.disabled = true;
      toastEl.className = "status-toast";
      toastEl.textContent = `⏳ Đang quét ${{label}}... (có thể mất 10–30 giây)`;
      try {{
        const res = await fetch("/api/channel-ops/run", {{
          method: "POST",
          headers: {{ "Content-Type": "application/json" }},
          body: JSON.stringify({{ tool }}),
        }});
        const data = await res.json();
        if (!res.ok || !data.ok) throw new Error(data.error || "Chạy thất bại.");
        toastEl.className = "status-toast ok";
        toastEl.textContent = `✅ Đã quét xong ${{label}}! Đang tải lại dữ liệu mới...`;
        setTimeout(() => location.reload(), 700);
      }} catch (err) {{
        toastEl.className = "status-toast err";
        toastEl.textContent = `❌ Lỗi: ${{err.message || err}}`;
        btnO.disabled = false; btnN.disabled = false;
      }}
    }}
    const fmt = n => Number(n || 0).toLocaleString("vi-VN");
    const esc = s => String(s || "").replace(/[&<>"']/g, c => ({{"&":"&amp;","<":"&lt;",">":"&gt;","\\"":"&quot;","'":"&#39;"}}[c]));

    document.getElementById("t-out").textContent = DATA.outliers_updated;
    document.getElementById("t-news").textContent = DATA.news_updated;

    const topOutlier = DATA.outliers.reduce((a, b) => (!a || b.ratio > a.ratio ? b : a), null);
    const activeChannels = DATA.summaries.filter(c => c.count > 0).length;
    document.getElementById("kpis").innerHTML = `
      <div class="kpi"><div class="label">Kênh đối thủ đã quét</div><div class="val">${{activeChannels}}</div><div class="sub">video dài (đã lọc Shorts)</div></div>
      <div class="kpi"><div class="label">Video Outlier phát hiện</div><div class="val" style="color:var(--red);">${{DATA.outliers.length}}</div><div class="sub">vượt ≥ 2.5x median view kênh</div></div>
      <div class="kpi"><div class="label">Hệ số cao nhất</div><div class="val" style="color:var(--amber);">${{topOutlier ? topOutlier.ratio.toFixed(1) + "x" : "—"}}</div><div class="sub">${{topOutlier ? esc(topOutlier.channel) : ""}}</div></div>
      <div class="kpi"><div class="label">Tin nóng RSS khớp từ khóa</div><div class="val" style="color:var(--accent);">${{DATA.news.length}}</div><div class="sub">lọc từ ${{fmt(DATA.news_scanned)}} bài báo</div></div>
    `;

    // Tabs
    document.querySelectorAll(".tab").forEach(btn => {{
      btn.addEventListener("click", () => {{
        document.querySelectorAll(".tab").forEach(t => t.classList.remove("active"));
        btn.classList.add("active");
        const k = btn.dataset.tab;
        ["outliers","news","channels"].forEach(id => {{
          document.getElementById("view-" + id).classList.toggle("hidden", id !== k);
        }});
      }});
    }});

    // Outliers view
    let oChannel = "ALL";
    const oChannels = ["ALL", ...new Set(DATA.outliers.map(x => x.channel))];
    function renderOChips() {{
      document.getElementById("o-chips").innerHTML = oChannels.map(ch =>
        `<button class="chip ${{oChannel === ch ? "active" : ""}}" data-ch="${{esc(ch)}}">${{ch === "ALL" ? "Tất cả kênh" : esc(ch)}}</button>`
      ).join("");
      document.querySelectorAll("#o-chips .chip").forEach(c => c.addEventListener("click", () => {{
        oChannel = c.dataset.ch; renderOChips(); renderOutliers();
      }}));
    }}
    function badgeClass(r) {{ return r >= 8 ? "b-hot" : r >= 4 ? "b-mid" : "b-ok"; }}
    function renderOutliers() {{
      const q = document.getElementById("o-search").value.trim().toLowerCase();
      const sort = document.getElementById("o-sort").value;
      const minV = document.getElementById("o-minviews").checked;
      let list = DATA.outliers.filter(o => {{
        if (oChannel !== "ALL" && o.channel !== oChannel) return false;
        if (minV && o.views < 1000) return false;
        if (q && !(o.title.toLowerCase().includes(q) || o.channel.toLowerCase().includes(q))) return false;
        return true;
      }});
      list.sort((a, b) => sort === "views" ? b.views - a.views : b.ratio - a.ratio);
      const grid = document.getElementById("o-grid");
      if (!list.length) {{ grid.innerHTML = `<div class="empty">Không có video nào khớp bộ lọc.</div>`; return; }}
      grid.innerHTML = list.map(o => {{
        const pct = Math.min(100, (o.ratio / 20) * 100);
        return `
          <article class="card">
            <div class="card-top">
              <span class="ch-name">${{esc(o.channel)}}</span>
              <span class="badge ${{badgeClass(o.ratio)}}">${{o.ratio.toFixed(2)}}x</span>
            </div>
            <a class="title" href="${{esc(o.url)}}" target="_blank" rel="noopener">${{esc(o.title)}}</a>
            <div class="stats-row">
              <span><strong>${{fmt(o.views)}}</strong> views</span>
              <span>Median: ${{fmt(o.median)}}</span>
              <span>⏱ ${{esc(o.duration || "?")}}</span>
            </div>
            <div class="bar-wrap"><div class="bar-fill" style="width:${{pct}}%"></div></div>
          </article>
        `;
      }}).join("");
    }}
    document.getElementById("o-search").addEventListener("input", renderOutliers);
    document.getElementById("o-sort").addEventListener("change", renderOutliers);
    document.getElementById("o-minviews").addEventListener("change", renderOutliers);
    renderOChips();
    renderOutliers();

    // News view
    let nGroup = "ALL";
    const nGroups = ["ALL", ...new Set(DATA.news.flatMap(x => x.groups || []))];
    function renderNChips() {{
      document.getElementById("n-chips").innerHTML = nGroups.map(g =>
        `<button class="chip ${{nGroup === g ? "active" : ""}}" data-g="${{esc(g)}}">${{g === "ALL" ? "Tất cả chủ đề" : esc(g)}}</button>`
      ).join("");
      document.querySelectorAll("#n-chips .chip").forEach(c => c.addEventListener("click", () => {{
        nGroup = c.dataset.g; renderNChips(); renderNews();
      }}));
    }}
    function parsePubKey(s) {{
      // Format: "dd/mm HH:MM"
      const m = String(s || "").match(/^(\d{{2}})\/(\d{{2}})\s+(\d{{2}}):(\d{{2}})$/);
      if (!m) return 0;
      const d = Number(m[1]), mo = Number(m[2]), h = Number(m[3]), mi = Number(m[4]);
      return mo * 1000000 + d * 10000 + h * 100 + mi;
    }}
    const todayPrefix = (DATA.news_updated || "").slice(0, 5); // "dd/mm"
    // Trends strip
    const trendsList = DATA.trends || [];
    if (trendsList.length) {{
      document.getElementById("trends-box").classList.remove("hidden");
      document.getElementById("trends-chips").innerHTML = trendsList.slice(0, 12).map(t =>
        `<button class="chip" onclick="filterByTrend('${{esc(t.term).replace(/'/g, "\\'")}}')">${{esc(t.term)}}${{t.traffic ? ` <span style="opacity:.7;">(${{esc(t.traffic)}})</span>` : ""}}</button>`
      ).join("");
    }}
    window.filterByTrend = function(term) {{
      const inp = document.getElementById("n-search");
      inp.value = inp.value === term ? "" : term;
      renderNews();
    }};

    function renderNews() {{
      const q = document.getElementById("n-search").value.trim().toLowerCase();
      const sort = document.getElementById("n-sort").value;
      const onlyToday = document.getElementById("n-today").checked;
      const hotOnly = document.getElementById("n-hotonly").checked;
      let list = DATA.news.filter(n => {{
        if (nGroup !== "ALL" && !(n.groups || []).includes(nGroup)) return false;
        if (onlyToday && !(n.published || "").startsWith(todayPrefix)) return false;
        if (hotOnly && !((n.cross_count || 1) >= 2 || (n.trend_hits || []).length > 0)) return false;
        if (q && !(n.title.toLowerCase().includes(q) || (n.summary || "").toLowerCase().includes(q) || (n.keywords || "").toLowerCase().includes(q) || (n.trend_hits || []).join(" ").toLowerCase().includes(q))) return false;
        return true;
      }});
      if (sort === "newest") list.sort((a, b) => parsePubKey(b.published) - parsePubKey(a.published) || b.score - a.score);
      else if (sort === "source") list.sort((a, b) => a.source.localeCompare(b.source) || b.score - a.score);
      else list.sort((a, b) => b.score - a.score || (b.cross_count || 1) - (a.cross_count || 1) || parsePubKey(b.published) - parsePubKey(a.published));
      const grid = document.getElementById("n-grid");
      if (!list.length) {{ grid.innerHTML = `<div class="empty">Chưa có tin nào khớp bộ lọc.</div>`; return; }}
      grid.innerHTML = list.map(n => {{
        const cross = n.cross_count || 1;
        const brands = (n.cross_brands || []).join(", ");
        const trends = n.trend_hits || [];
        return `
        <article class="card">
          <div class="card-top">
            <span class="ch-name">${{esc(n.source)}} · ${{esc(n.published)}}</span>
            <span class="badge ${{n.score >= 8 ? "b-hot" : n.score >= 5 ? "b-mid" : "b-ok"}}" title="Tổng điểm = khớp chủ đề (cap 4đ/nhóm) + nhiều báo cùng đưa (+4đ/báo) + Trend VN (+5đ) + tin mới 6h (+2đ)">${{n.score}}đ</span>
          </div>
          <a class="title" href="${{esc(n.url)}}" target="_blank" rel="noopener">${{esc(n.title)}}</a>
          ${{(cross >= 2 || trends.length) ? `
            <div class="stats-row" style="gap:6px;">
              ${{cross >= 2 ? `<span class="badge b-hot" title="${{esc(brands)}}">🔥 ${{cross}} báo cùng đưa</span>` : ""}}
              ${{trends.length ? `<span class="badge b-mid">📈 Trend VN: ${{esc(trends.join(", "))}}</span>` : ""}}
            </div>
          ` : ""}}
          ${{n.summary ? `<div class="summary">${{esc(n.summary)}}</div>` : ""}}
          <div class="stats-row">
            ${{(n.groups || []).map(g => `<span class="badge b-grp">${{esc(g)}}</span>`).join("")}}
            ${{n.keywords ? `<span>🔑 ${{esc(n.keywords)}}</span>` : ""}}
          </div>
        </article>
      `;
      }}).join("");
    }}
    document.getElementById("n-search").addEventListener("input", renderNews);
    document.getElementById("n-sort").addEventListener("change", renderNews);
    document.getElementById("n-today").addEventListener("change", renderNews);
    document.getElementById("n-hotonly").addEventListener("change", renderNews);
    renderNChips();
    renderNews();

    // Channels summary table
    const maxMed = Math.max(1, ...DATA.summaries.map(s => s.median || 0));
    document.getElementById("c-table").innerHTML = DATA.summaries.length ? `
      <table>
        <thead>
          <tr><th>Kênh</th><th class="num">Số video dài</th><th class="num">Median views</th><th class="num">Outliers</th><th style="width:220px;">Quy mô view</th></tr>
        </thead>
        <tbody>
          ${{DATA.summaries.slice().sort((a,b) => b.median - a.median).map(s => `
            <tr>
              <td><strong>${{esc(s.channel)}}</strong></td>
              <td class="num">${{fmt(s.count)}}</td>
              <td class="num">${{fmt(s.median)}}</td>
              <td class="num"><span class="badge ${{s.outliers >= 5 ? "b-hot" : s.outliers > 0 ? "b-mid" : "b-ok"}}">${{s.outliers}}</span></td>
              <td><div class="bar-wrap"><div class="bar-fill" style="width:${{Math.max(2, (s.median/maxMed)*100)}}%"></div></div></td>
            </tr>
          `).join("")}}
        </tbody>
      </table>
    ` : `<div class="empty">Chưa có dữ liệu tổng quan kênh.</div>`;
  </script>
</body>
</html>
"""


def build_dashboard(open_browser: bool = False) -> Path:
    summaries, outliers, out_updated = load_latest_outliers()
    news, news_scanned, news_updated, trends = load_latest_news()
    data = {
        "summaries": summaries,
        "outliers": outliers,
        "outliers_updated": out_updated,
        "news": news,
        "news_scanned": news_scanned,
        "news_updated": news_updated,
        "trends": trends,
    }
    DASHBOARD_PATH.write_text(build_html(data), encoding="utf-8")
    if open_browser:
        webbrowser.open(DASHBOARD_PATH.as_uri())
    return DASHBOARD_PATH


if __name__ == "__main__":
    should_open = "--open" in sys.argv
    out = build_dashboard(open_browser=should_open)
    print(f"Đã tạo dashboard trực quan tại: {out}")
