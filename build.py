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
        pri = [norm(x) for x in CONFIG.get("priority_sources", [])]
        pool.sort(key=lambda x: (any(p and p in norm(x["source"]) for p in pri), x["time"]), reverse=True)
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
            if sum(x["source"] == it["source"] for x in picked) >= CONFIG.get("per_source_max", 4):
                continue
            kmax = sec.get("per_keyword_max")
            if kmax and req:
                hit = [k for k in req if k.lower() in it["title"].lower()]
                if hit and all(sum(k.lower() in x["title"].lower() for x in picked) >= kmax for k in hit):
                    continue
            seen.append(it["title"])
            picked.append(it)
            if len(picked) >= sec.get("max", 6):
                break
        print(f"  {sec['name']}: {len(pool)}건 중 {len(picked)}건")
        picked.sort(key=lambda x: (any(p and p in norm(x["source"]) for p in pri), x["time"]), reverse=True)
        sections.append({"name": sec["name"], "icon": sec.get("icon", ""), "lang": sec.get("lang", "ko"),
                         "items": picked})
    return {"date": now.strftime("%Y-%m-%d"), "generated": now.isoformat(timespec="minutes"),
            "market": fetch_market(), "sections": sections}


def fetch_market():
    """야후 금융 무료 시세(키 불필요). 실패한 항목은 빠진다."""
    out = []
    for m in CONFIG.get("market", []):
        try:
            url = f"https://query1.finance.yahoo.com/v8/finance/chart/{urllib.parse.quote(m['symbol'])}?range=10d&interval=1d"
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=20) as r:
                res = json.load(r)["chart"]["result"][0]
            closes = [c for c in res["indicators"]["quote"][0]["close"] if c]
            now_v = res["meta"].get("regularMarketPrice") or closes[-1]
            prev = closes[-2] if len(closes) >= 2 else None
            k = m.get("mult", 1)
            out.append({"name": m["name"], "value": now_v * k, "prev": prev * k if prev else None,
                        "fmt": m.get("fmt", "{:,.2f}"), "unit": m.get("unit", "")})
        except Exception as e:
            print(f"  ! 시세 {m['name']}: {e}", file=sys.stderr)
    return out


CSS = """
:root{--bg:#f4f6f9;--card:#fff;--ink:#1d2433;--sub:#5b6577;--line:#e3e8ef;--brand:#0f2c59;--accent:#1e88e5;--soft:#eef5fd}
@media (prefers-color-scheme:dark){:root{--bg:#10141b;--card:#171c25;--ink:#e6eaf0;--sub:#9aa5b5;--line:#2a3140;--brand:#0b1f40;--accent:#64b5f6;--soft:#1a2535}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font-family:'Malgun Gothic','Apple SD Gothic Neo',sans-serif;line-height:1.6}
.wrap{max-width:780px;margin:0 auto;padding:0 16px 40px}
header{background:var(--brand);color:#fff;padding:26px 16px 22px;text-align:center}
header .k{color:#7cc4ff;font-size:13px;font-weight:700;letter-spacing:2px}
header h1{margin:6px 0 4px;font-size:22px}header .d{font-size:14px;opacity:.85}
nav.tabs{position:sticky;top:0;z-index:5;background:var(--bg);border-bottom:1px solid var(--line)}
nav.tabs .in{max-width:780px;margin:0 auto;padding:10px 16px;display:flex;gap:6px;overflow-x:auto;scrollbar-width:none}
nav.tabs a{flex:0 0 auto;font-size:13px;padding:6px 12px;border:1px solid var(--line);border-radius:999px;color:var(--ink);text-decoration:none;background:var(--card);white-space:nowrap}
nav.tabs a.on{background:var(--brand);color:#fff;border-color:var(--brand)}
section{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:16px 18px;margin:14px 0}
section h2{margin:0 0 10px;font-size:17px;display:flex;justify-content:space-between;align-items:baseline;gap:8px}
section h2 a.more{font-size:12px;font-weight:400;color:var(--accent);text-decoration:none;white-space:nowrap}
.lead{background:var(--soft);border-left:4px solid var(--accent);font-size:16px;font-weight:700}
.lead.sum{font-size:15px;font-weight:400}
ul.pts{margin:0;padding-left:18px}ul.pts li{margin:7px 0}
sup a{font-size:11px;color:var(--accent);text-decoration:none;margin-left:2px}
ol{margin:0;padding-left:22px}ol li{margin:9px 0}
ol li a{color:var(--ink);text-decoration:none;font-weight:600}ol li a:hover{color:var(--accent);text-decoration:underline}
.m{display:block;font-size:12px;color:var(--sub)}.empty,.note{color:var(--sub);font-size:13px;font-weight:400}
footer{font-size:12px;color:var(--sub);text-align:center;margin-top:24px}
details{margin-top:4px}details summary{display:inline-block;cursor:pointer;font-size:12px;color:var(--accent);border:1px solid var(--line);border-radius:6px;padding:1px 8px;list-style:none}
details summary::-webkit-details-marker{display:none}details[open] summary{background:var(--soft)}
details p{margin:6px 0 2px;padding:10px 12px;background:var(--soft);border-radius:8px;font-size:14px;line-height:1.6}
.mkt{display:flex;gap:8px;flex-wrap:wrap;margin:14px 0 4px}
.mkt div{flex:1 1 140px;background:var(--card);border:1px solid var(--line);border-radius:10px;padding:10px 12px}
.mkt b{display:block;font-size:12px;color:var(--sub);font-weight:400}.mkt span{font-size:18px;font-weight:700}
.mkt i{font-style:normal;font-size:12px;margin-left:6px}.up{color:#d32f2f}.dn{color:#1565c0}
.mkt small{display:block;font-size:11px;color:var(--sub)}
.dd{display:flex;gap:10px;align-items:baseline;padding:6px 0;border-bottom:1px dashed var(--line)}.dd:last-child{border:0}
.dd b{flex:0 0 64px;color:var(--accent)}.dd .m{display:inline}
.orig{display:block;font-size:12px;color:var(--sub);font-weight:400}
.arch a{display:inline-block;margin:4px 10px 4px 0;color:var(--accent)}
"""


def page(title, body):
    return f"""<!doctype html><html lang="ko"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>{html.escape(title)}</title>
<style>{CSS}</style></head><body>{body}</body></html>"""


def e(t):
    return html.escape(str(t))


def frame(d, active, inner, root):
    """active: 'all' 또는 분야 번호. root: 사이트 맨 위까지의 상대 경로."""
    dt = datetime.fromisoformat(d["generated"])
    tabs = [f'<a href="index.html" class="{"on" if active == "all" else ""}">📰 종합</a>']
    for i, s in enumerate(d["sections"]):
        tabs.append(f'<a href="s{i}.html" class="{"on" if active == i else ""}">{s["icon"]} {e(s["name"])}</a>')
    tabs.append(f'<a href="{root}weekly.html" class="{"on" if active == "weekly" else ""}">🗓 주간 요약</a>')
    tabs.append(f'<a href="{root}archive.html">🗂 지난 브리핑</a>')
    title = {"all": "종합", "weekly": "주간 요약"}.get(active) if not isinstance(active, int) else d["sections"][active]["name"]
    if active != "weekly":
        inner = market_html(d) + inner
    return page(f"{title} · {CONFIG['title']} {d['date']}", f"""<header><div class="k">DAILY MARITIME BRIEFING</div>
<h1>{e(CONFIG['title'])}</h1><div class="d">{dt.strftime('%Y년 %m월 %d일')} · {dt.strftime('%H:%M')} 갱신</div></header>
<nav class="tabs"><div class="in">{''.join(tabs)}</div></nav><div class="wrap">{inner}
<footer>구글 뉴스 RSS에서 최근 {CONFIG.get('hours', 36)}시간 기사를 자동으로 모았고, 종합 정리는 AI가 기사 제목을 바탕으로 작성했습니다. 정확한 내용은 원문을 확인하세요. 기사 저작권은 각 언론사에 있습니다.</footer></div>""")


def article_list(items):
    if not items:
        return '<p class="empty">최근 기사가 없습니다.</p>'
    return "<ol>" + "".join(
        f'<li><a href="{e(it["link"])}" target="_blank" rel="noopener">{e(it.get("title_ko") or it["title"])}</a>'
        + (f'<span class="orig">{e(it["title"])}</span>' if it.get("title_ko") else "") +
        f'<span class="m">{e(it["source"])} · {datetime.fromisoformat(it["time"]).strftime("%m/%d %H:%M")}</span>'
        + (f'<details><summary>요약 보기</summary><p>{e(it["summary"])}</p></details>' if it.get("summary") else "")
        + '</li>'
        for it in items) + "</ol>"


def arrow(v, prev, fmt):
    if prev is None or prev == 0:
        return ""
    ch = v - prev
    pct = ch / prev * 100
    cls = "up" if ch > 0 else "dn" if ch < 0 else ""
    sign = "▲" if ch > 0 else "▼" if ch < 0 else "-"
    return f'<i class="{cls}">{sign} {fmt.format(abs(ch))} ({pct:+.2f}%)</i>'


def market_html(d):
    cells = [f'<div><b>{e(m["name"])}</b><span>{m["fmt"].format(m["value"])}{e(m["unit"])}</span>'
             f'{arrow(m["value"], m["prev"], m["fmt"])}</div>' for m in d.get("market", [])]
    for x in (d.get("summary") or {}).get("indices", [])[:4]:
        cells.append(f'<div><b>{e(x.get("name", ""))}</b><span>{e(x.get("value", ""))}</span>'
                     f'<i>{e(x.get("change", ""))}</i><small>기사 기준 · {e(x.get("note", ""))}</small></div>')
    return f'<div class="mkt">{"".join(cells)}</div>' if cells else ""


def deadlines_html(d):
    today = datetime.fromisoformat(d["generated"]).date()
    rows = []
    for x in sorted(CONFIG.get("deadlines", []), key=lambda x: x["date"]):
        dd = (datetime.fromisoformat(x["date"]).date() - today).days
        if dd < 0 or len(rows) >= 6:
            continue
        rows.append(f'<div class="dd"><b>{"D-DAY" if dd == 0 else f"D-{dd}"}</b><div>{e(x["name"])}'
                    f'<span class="m"> · {e(x["date"])} {e(x.get("note", ""))}</span></div></div>')
    return f'<section><h2>⏰ 규제·제도 일정</h2>{"".join(rows)}</section>' if rows else ""


def summary_map(d):
    return {x.get("name"): x for x in (d.get("summary") or {}).get("sections", [])}


def points_html(s, pts):
    lis = []
    for p in pts:
        refs = "".join(
            f'<a href="{e(s["items"][r - 1]["link"])}" target="_blank" rel="noopener" title="{e(s["items"][r - 1]["title"])}">[{r}]</a>'
            for r in p.get("refs", []) if isinstance(r, int) and 1 <= r <= len(s["items"]))
        lis.append(f'<li>{e(p.get("text", ""))}<sup>{refs}</sup></li>')
    return f'<ul class="pts">{"".join(lis)}</ul>'


def render_section(d, i, root):
    s = d["sections"][i]
    sm = summary_map(d)
    top = ""
    if s["name"] in sm:
        top = f'<section class="lead sum"><h2>요약</h2>{points_html(s, sm[s["name"]].get("points", []))}</section>'
    inner = f'{top}<section><h2><span>{s["icon"]} {e(s["name"])}</span><span class="note">{len(s["items"])}건</span></h2>{article_list(s["items"])}</section>'
    return frame(d, i, inner, root)


def render_overview(d, root):
    summ = d.get("summary") or {}
    sm = summary_map(d)
    out = []
    if summ.get("headline"):
        out.append(f'<section class="lead">{e(summ["headline"])}</section>')
    else:
        out.append('<p class="note">오늘은 AI 정리가 없어 분야별 주요 기사 3건씩 보여 드립니다.</p>')
    for i, s in enumerate(d["sections"]):
        more = f'<a class="more" href="s{i}.html">기사 {len(s["items"])}건 보기 →</a>'
        body = points_html(s, sm[s["name"]].get("points", [])) if s["name"] in sm else article_list(s["items"][:3])
        out.append(f'<section><h2><span>{s["icon"]} {e(s["name"])}</span>{more}</h2>{body}</section>')
    if summ.get("checkpoints"):
        out.append('<section><h2>✅ 실무 체크포인트</h2><ul class="pts">' +
                   "".join(f"<li>{e(c)}</li>" for c in summ["checkpoints"]) + "</ul></section>")
    out.append(deadlines_html(d))
    return frame(d, "all", "".join(out), root)


def render_weekly(latest_d):
    weeks = sorted((ARCHIVE / "weekly").glob("*.json"), reverse=True) if (ARCHIVE / "weekly").exists() else []
    if not weeks:
        return frame(latest_d, "weekly", '<p class="note">주간 요약은 매주 금요일에 만들어집니다.</p>', "")
    out = []
    for n, f in enumerate(weeks[:12]):
        w = json.loads(f.read_text(encoding="utf-8"))
        secs = "".join(f'<h3 style="font-size:15px;margin:14px 0 4px">{e(x.get("name", ""))}</h3><ul class="pts">' +
                       "".join(f"<li>{e(p)}</li>" for p in x.get("points", [])) + "</ul>" for x in w.get("sections", []))
        chk = ('<h3 style="font-size:15px;margin:14px 0 4px">✅ 다음 주 체크포인트</h3><ul class="pts">' +
               "".join(f"<li>{e(c)}</li>" for c in w.get("next_week", [])) + "</ul>") if w.get("next_week") else ""
        body = f'<p style="font-weight:700;margin:0 0 6px">{e(w.get("headline", ""))}</p>{secs}{chk}'
        label = f'{e(w.get("week", f.stem))} ({e(w.get("from", ""))} ~ {e(w.get("to", ""))})'
        if n == 0:
            out.append(f'<section class="lead sum"><h2>🗓 {label}</h2>{body}</section>')
        else:
            out.append(f'<section><details><summary>{label}</summary>{body}</details></section>')
    return frame(latest_d, "weekly", "".join(out), "")


def write_day(d, folder, root):
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "index.html").write_text(render_overview(d, root), encoding="utf-8")
    for i in range(len(d["sections"])):
        (folder / f"s{i}.html").write_text(render_section(d, i, root), encoding="utf-8")


def build():
    PUBLIC.mkdir(exist_ok=True)
    days = sorted(ARCHIVE.glob("2*.json"), reverse=True)[: CONFIG.get("keep_days", 60)]
    if not days:
        sys.exit("archive 가 비어 있습니다")
    for n, f in enumerate(days):
        d = json.loads(f.read_text(encoding="utf-8"))
        write_day(d, PUBLIC / "d" / d["date"], "../../")
        if n == 0:
            write_day(d, PUBLIC, "")
    links = "".join(f'<a href="d/{f.stem}/index.html">{f.stem}</a>' for f in days)
    body = f"""<header><div class="k">ARCHIVE</div><h1>지난 브리핑</h1></header>
<div class="wrap"><p><a href="index.html">← 오늘 브리핑</a></p><section class="arch">{links}</section></div>"""
    (PUBLIC / "archive.html").write_text(page("지난 브리핑", body), encoding="utf-8")
    latest = json.loads(days[0].read_text(encoding="utf-8"))
    (PUBLIC / "weekly.html").write_text(render_weekly(latest), encoding="utf-8")
    print(f"페이지 생성: {len(days)}일치 → {PUBLIC}")


if __name__ == "__main__":
    if "--no-fetch" not in sys.argv:
        ARCHIVE.mkdir(exist_ok=True)
        d = collect()
        (ARCHIVE / f"{d['date']}.json").write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
    build()
