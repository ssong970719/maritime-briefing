"""매일 해운 브리핑 만들기 (비용 0원: 구글 뉴스 RSS + 파이썬 기본 라이브러리만 사용)

python build.py            → archive/YYYY-MM-DD.json 저장 + public/ 에 웹페이지 생성
python build.py --no-fetch → 기사 수집 없이 저장된 archive 로 페이지만 다시 생성
"""
import html
import json
import re
import sys
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent
ARCHIVE = ROOT / "archive"
PUBLIC = ROOT / "public"
KST = timezone(timedelta(hours=9))
CONFIG = json.loads((ROOT / "topics.json").read_text(encoding="utf-8"))


def fetch_rss(query, lang):
    if lang == "ko":
        params = {"q": query + " when:2d", "hl": "ko", "gl": "KR", "ceid": "KR:ko"}
    else:
        params = {"q": query + " when:2d", "hl": "en-US", "gl": "US", "ceid": "US:en"}
    url = "https://news.google.com/rss/search?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers={"User-Agent": "maritime-briefing/1.0"})
    with urllib.request.urlopen(req, timeout=30) as r:
        root = ET.fromstring(r.read())
    items = []
    for it in root.iter("item"):
        title = (it.findtext("title") or "").strip()
        src_el = it.find("source")
        source = (src_el.text or "").strip() if src_el is not None else ""
        if source and title.endswith(" - " + source):
            title = title[: -len(" - " + source)]
        try:
            pub = parsedate_to_datetime(it.findtext("pubDate")).astimezone(KST)
        except Exception:
            continue
        items.append({"title": title, "source": source, "link": it.findtext("link") or "",
                      "time": pub.isoformat()})
    return items


def norm(t):
    return re.sub(r"[^0-9a-z가-힣]", "", t.lower())


def similar(a, b):
    """제목이 거의 같은 기사(같은 보도자료 재전송) 거르기."""
    a, b = norm(a), norm(b)
    if not a or not b:
        return False
    if a in b or b in a:
        return True
    sa = {a[i:i + 2] for i in range(len(a) - 1)}
    sb = {b[i:i + 2] for i in range(len(b) - 1)}
    return len(sa & sb) / max(1, min(len(sa), len(sb))) > 0.6


def collect():
    now = datetime.now(KST)
    cutoff = now - timedelta(hours=CONFIG.get("hours", 36))
    seen = []
    sections = []
    for sec in CONFIG["sections"]:
        pool = []
        for q in sec["queries"]:
            try:
                pool += fetch_rss(q, sec.get("lang", "ko"))
            except Exception as e:
                print(f"  ! {sec['name']} / {q}: {e}", file=sys.stderr)
        pool.sort(key=lambda x: x["time"], reverse=True)
        picked = []
        for it in pool:
            if datetime.fromisoformat(it["time"]) < cutoff:
                continue
            if any(norm(x) in norm(it["source"]) for x in CONFIG.get("exclude_sources", [])):
                continue
            req = sec.get("require", [])
            if req and not any(k.lower() in it["title"].lower() for k in req):
                continue
            if any(similar(it["title"], s) for s in seen):
                continue
            seen.append(it["title"])
            picked.append(it)
            if len(picked) >= sec.get("max", 6):
                break
        print(f"  {sec['name']}: {len(pool)}건 중 {len(picked)}건")
        sections.append({"name": sec["name"], "icon": sec.get("icon", ""), "items": picked})
    return {"date": now.strftime("%Y-%m-%d"), "generated": now.isoformat(timespec="minutes"),
            "sections": sections}


CSS = """
:root{--bg:#f4f6f9;--card:#fff;--ink:#1d2433;--sub:#5b6577;--line:#e3e8ef;--brand:#0f2c59;--accent:#1e88e5}
@media (prefers-color-scheme:dark){:root{--bg:#10141b;--card:#171c25;--ink:#e6eaf0;--sub:#9aa5b5;--line:#2a3140;--brand:#0b1f40;--accent:#64b5f6}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font-family:'Malgun Gothic','Apple SD Gothic Neo',sans-serif;line-height:1.55}
.wrap{max-width:760px;margin:0 auto;padding:0 16px 40px}
header{background:var(--brand);color:#fff;padding:28px 16px;text-align:center}
header .k{color:#7cc4ff;font-size:13px;font-weight:700;letter-spacing:2px}
header h1{margin:6px 0 4px;font-size:22px}header .d{font-size:14px;opacity:.85}
nav{display:flex;gap:8px;flex-wrap:wrap;margin:16px 0}
nav a{font-size:13px;padding:5px 10px;border:1px solid var(--line);border-radius:999px;color:var(--ink);text-decoration:none;background:var(--card)}
section{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:16px 18px;margin:14px 0}
section h2{margin:0 0 10px;font-size:17px}
ol{margin:0;padding-left:20px}li{margin:8px 0}
li a{color:var(--ink);text-decoration:none;font-weight:600}li a:hover{color:var(--accent);text-decoration:underline}
.m{display:block;font-size:12px;color:var(--sub)}.empty{color:var(--sub);font-size:14px}
footer{font-size:12px;color:var(--sub);text-align:center;margin-top:24px}
.arch a{display:inline-block;margin:4px 8px 4px 0;color:var(--accent)}
"""


def page(title, body):
    return f"""<!doctype html><html lang="ko"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>{html.escape(title)}</title>
<style>{CSS}</style></head><body>{body}</body></html>"""


def render_day(d, prefix=""):
    dt = datetime.fromisoformat(d["generated"])
    nav = "".join(f'<a href="#s{i}">{s["icon"]} {html.escape(s["name"])}</a>'
                  for i, s in enumerate(d["sections"]))
    secs = []
    for i, s in enumerate(d["sections"]):
        if s["items"]:
            lis = "".join(
                f'<li><a href="{html.escape(it["link"])}" target="_blank" rel="noopener">{html.escape(it["title"])}</a>'
                f'<span class="m">{html.escape(it["source"])} · {datetime.fromisoformat(it["time"]).strftime("%m/%d %H:%M")}</span></li>'
                for it in s["items"])
            inner = f"<ol>{lis}</ol>"
        else:
            inner = '<p class="empty">최근 기사가 없습니다.</p>'
        secs.append(f'<section id="s{i}"><h2>{s["icon"]} {html.escape(s["name"])}</h2>{inner}</section>')
    body = f"""<header><div class="k">DAILY MARITIME BRIEFING</div><h1>{html.escape(CONFIG['title'])}</h1>
<div class="d">{dt.strftime('%Y년 %m월 %d일')} · {dt.strftime('%H:%M')} 갱신</div></header>
<div class="wrap"><nav>{nav}<a href="{prefix}archive.html">지난 브리핑</a></nav>{''.join(secs)}
<footer>구글 뉴스 RSS에서 최근 {CONFIG.get('hours', 36)}시간 기사를 자동으로 모은 목록입니다. 기사 저작권은 각 언론사에 있습니다.</footer></div>"""
    return page(f"{CONFIG['title']} {d['date']}", body)


def build():
    PUBLIC.mkdir(exist_ok=True)
    (PUBLIC / "d").mkdir(exist_ok=True)
    days = sorted(ARCHIVE.glob("*.json"), reverse=True)[: CONFIG.get("keep_days", 60)]
    if not days:
        sys.exit("archive 가 비어 있습니다")
    for i, f in enumerate(days):
        d = json.loads(f.read_text(encoding="utf-8"))
        (PUBLIC / "d" / f"{d['date']}.html").write_text(render_day(d, "../"), encoding="utf-8")
        if i == 0:
            (PUBLIC / "index.html").write_text(render_day(d), encoding="utf-8")
    links = "".join(f'<a href="d/{f.stem}.html">{f.stem}</a>' for f in days)
    body = f"""<header><div class="k">ARCHIVE</div><h1>지난 브리핑</h1></header>
<div class="wrap"><nav><a href="index.html">← 오늘 브리핑</a></nav><section class="arch">{links}</section></div>"""
    (PUBLIC / "archive.html").write_text(page("지난 브리핑", body), encoding="utf-8")
    print(f"페이지 생성: {len(days)}일치 → {PUBLIC}")


if __name__ == "__main__":
    if "--no-fetch" not in sys.argv:
        ARCHIVE.mkdir(exist_ok=True)
        d = collect()
        (ARCHIVE / f"{d['date']}.json").write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
    build()
