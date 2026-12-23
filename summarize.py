"""archive/<날짜>.json 에 AI 정리를 붙인다.

1) 기사마다 실제 주소를 찾아 본문을 가져온다(article.py).
2) 분야별로 Claude 에게 본문을 보내 기사별 2~3문장 요약을 받는다 → item["summary"].
3) 기사 제목 + 기사별 요약으로 종합 정리를 받는다 → d["summary"].

python summarize.py              → 가장 최근 archive 파일
python summarize.py 2026-12-15   → 그 날짜 파일

claude CLI(Claude Code)를 사용한다. GitHub Actions 에서는 CLAUDE_CODE_OAUTH_TOKEN
또는 ANTHROPIC_API_KEY 비밀값이 있어야 하며, 없거나 실패하면 그 단계만 건너뛴다.
본문은 요약에만 쓰고 저장하지 않는다(저작권).
"""
import json
import re
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from article import fetch_article

ROOT = Path(__file__).resolve().parent
ARCHIVE = ROOT / "archive"


def run_claude(prompt):
    exe = shutil.which("claude")
    if not exe:
        raise RuntimeError("claude CLI 없음")
    r = subprocess.run([exe, "-p", "--model", "sonnet", "--output-format", "text"],
                       input=prompt, capture_output=True, text=True, encoding="utf-8", timeout=900)
    if r.returncode != 0:
        raise RuntimeError(r.stderr.strip()[:500] or r.stdout.strip()[:500])
    m = re.search(r"\{.*\}", r.stdout, re.S)
    if not m:
        raise RuntimeError("JSON 없음: " + r.stdout[:300])
    return json.loads(m.group(0))


def fetch_bodies(d):
    items = [it for s in d["sections"] for it in s["items"]]
    todo = [it for it in items if not it.get("summary")]

    def work(it):
        url, body = fetch_article(it["link"])
        return it, url, body

    bodies = {}
    with ThreadPoolExecutor(3) as ex:
        for it, url, body in ex.map(work, todo):
            if url:
                it["link"] = url  # 언론사 원문으로 바로 연결
            bodies[id(it)] = body
    ok = sum(1 for b in bodies.values() if len(b) >= 150)
    print(f"  본문 확보 {ok}/{len(todo)}건")
    return bodies


def is_en(it, sec):
    return it.get("lang", sec.get("lang", "ko")) == "en"


def needs_work(it, sec):
    return not it.get("summary") or (is_en(it, sec) and not it.get("title_ko"))


def section_prompt(s, bodies):
    parts = []
    for n, it in enumerate(s["items"], 1):
        if not needs_work(it, s):
            continue
        body = bodies.get(id(it), "")
        if len(body) < 150:
            body = "(본문을 가져오지 못함)"
        parts.append(f"### {n}. {'[영어 기사] ' if is_en(it, s) else ''}{it['title']} ({it['source']})\n{body}")
    return f"""너는 한국 해운회사(선박관리회사) 실무자를 위한 뉴스 편집자다.
아래는 '{s['name']}' 분야 기사들의 제목과 본문 일부다.

{chr(10).join(parts)}

각 기사를 한국어 2~3문장(합쳐서 150자 안팎)으로 요약한다. 누가·무엇을·숫자·영향을 중심으로 쓰고,
본문에 없는 내용은 지어내지 않는다. 본문을 가져오지 못한 기사는 요약을 빈 문자열로 둔다.
영어 기사도 한국어로 요약한다.{' 또한 [영어 기사] 표시가 붙은 기사는 영어 제목을 자연스러운 한국어 제목으로 번역해 title_ko 에 넣는다(본문이 없어도 번역). 한국어 기사는 title_ko 를 넣지 않는다.' if any(is_en(it, s) for it in s['items']) else ''}

반드시 아래 JSON 하나만 출력한다(설명·코드블록 없이):
{{"articles": [{{"n": 1, "summary": "..."{', "title_ko": "..."' if any(is_en(it, s) for it in s['items']) else ''}}}]}}"""


def overview_prompt(d):
    lines = []
    for s in d["sections"]:
        lines.append(f"\n[{s['name']}]")
        for i, it in enumerate(s["items"], 1):
            sm = it.get("summary") or ""
            lines.append(f"{i}. {it['title']} ({it['source']})" + (f" — {sm}" if sm else ""))
    names = [s["name"] for s in d["sections"]]
    return f"""너는 한국 해운회사(선박관리회사) 실무자를 위한 아침 뉴스 브리핑 편집자다.
아래는 {d['date']} 기준 최근 기사 목록이다(분야별, 번호는 분야 안의 순번, — 뒤는 기사 요약).

{chr(10).join(lines)}

할 일:
1. 오늘 전체 흐름을 한 문장(60자 이내)으로 쓴다.
2. 각 분야마다 기사들을 주제별로 묶어 핵심을 2~4개 항목으로 정리한다. 항목마다 한 문장(80자 이내), 근거 기사 번호를 refs 에 넣는다.
3. 목록에 없는 사실·수치는 지어내지 않는다. 해운과 관계없는 기사는 무시한다.
4. 마지막에 "실무 체크포인트"로 선박관리 실무자가 눈여겨볼 점 2~3개를 쓴다.
5. 기사 요약에 해운 운임 지수(BDI, SCFI, KCCI, CCFI, WCI 등)의 최신 수치가 나오면 indices 에 넣는다(최대 4개).
   value 는 수치, change 는 기사에 나온 변동(없으면 빈 문자열), note 는 "12/12 발표" 같은 기준일(없으면 빈 문자열).
   기사에 수치가 없으면 indices 는 빈 배열로 둔다. 절대 추정하지 않는다.

반드시 아래 JSON 하나만 출력한다(설명·코드블록 없이):
{{"headline": "...", "sections": [{{"name": "분야 이름", "points": [{{"text": "...", "refs": [1, 3]}}]}}], "checkpoints": ["...", "..."], "indices": [{{"name": "KCCI", "value": "4,256", "change": "-0.93%", "note": "12/15 발표"}}]}}
분야 이름은 다음 중 하나와 정확히 같게: {json.dumps(names, ensure_ascii=False)}
"""


def weekly():
    """최근 7일 archive 의 종합 정리로 주간 요약을 만든다 → archive/weekly/<연도-W주>.json"""
    from datetime import date, timedelta
    days = sorted(ARCHIVE.glob("2*.json"))[-7:]
    if not days:
        return
    lines = []
    for f in days:
        d = json.loads(f.read_text(encoding="utf-8"))
        sm = d.get("summary") or {}
        lines.append(f"\n## {d['date']}: {sm.get('headline', '')}")
        for x in sm.get("sections", []):
            for p in x.get("points", []):
                lines.append(f"- [{x.get('name')}] {p.get('text', '')}")
    last = date.fromisoformat(days[-1].stem)
    iso = last.isocalendar()
    wk = f"{iso[0]}-W{iso[1]:02d}"
    names = [s["name"] for s in json.loads(days[-1].read_text(encoding="utf-8"))["sections"]]
    prompt = f"""너는 한국 선박관리회사 실무자를 위한 주간 해운 브리핑 편집자다.
아래는 최근 며칠 동안의 일일 브리핑 정리다.
{chr(10).join(lines)}

할 일: 한 주 흐름을 한 문장(70자 이내) headline 으로, 분야별로 이번 주 핵심 2~4개(한 문장씩, 같은 이야기는 합쳐서 흐름으로)를 쓴다.
다음 주에 지켜볼 점 2~3개를 next_week 에 쓴다. 목록에 없는 사실은 지어내지 않는다.
반드시 아래 JSON 하나만 출력한다:
{{"headline": "...", "sections": [{{"name": "분야 이름", "points": ["...", "..."]}}], "next_week": ["..."]}}
분야 이름은 다음 중에서: {json.dumps(names, ensure_ascii=False)}"""
    w = run_claude(prompt)
    w.update({"week": f"{iso[0]}년 {iso[1]}주차", "from": days[0].stem, "to": days[-1].stem})
    (ARCHIVE / "weekly").mkdir(exist_ok=True)
    (ARCHIVE / "weekly" / f"{wk}.json").write_text(json.dumps(w, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"  주간 요약 완료: {wk}")


def main():
    if "--weekly" in sys.argv:
        try:
            weekly()
        except Exception as e:
            print(f"  ! 주간 요약 실패: {e}", file=sys.stderr)
        return
    files = sorted(ARCHIVE.glob("2*.json"))
    if len(sys.argv) > 1:
        files = [ARCHIVE / f"{sys.argv[1]}.json"]
    f = files[-1]
    d = json.loads(f.read_text(encoding="utf-8"))

    bodies = fetch_bodies(d)

    def do_section(s):
        if all(not needs_work(it, s) or (len(bodies.get(id(it), "")) < 150 and not is_en(it, s))
               for it in s["items"]):
            return s["name"], None
        try:
            return s["name"], run_claude(section_prompt(s, bodies))
        except Exception as e:
            return s["name"], e

    with ThreadPoolExecutor(3) as ex:
        results = dict(ex.map(do_section, d["sections"]))
    for s in d["sections"]:
        res = results.get(s["name"])
        if isinstance(res, Exception):
            print(f"  ! {s['name']} 기사 요약 실패: {res}", file=sys.stderr)
            continue
        if res:
            for a in res.get("articles", []):
                n = a.get("n")
                if isinstance(n, int) and 1 <= n <= len(s["items"]):
                    it = s["items"][n - 1]
                    if not it.get("summary"):
                        it["summary"] = (a.get("summary") or "").strip()
                    if a.get("title_ko") and not it.get("title_ko"):
                        it["title_ko"] = a["title_ko"].strip()
            print(f"  {s['name']}: 기사 요약 완료")
    f.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")

    try:
        d["summary"] = run_claude(overview_prompt(d))
        print("  종합 정리 완료")
    except Exception as e:
        print(f"  ! 종합 정리 실패(정리 없이 진행): {e}", file=sys.stderr)
    f.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
