"""archive/<날짜>.json 의 기사 제목들을 Claude 에게 보내 분야별 정리(종합)를 붙인다.

python summarize.py              → 가장 최근 archive 파일에 "summary" 추가
python summarize.py 2026-12-15   → 그 날짜 파일에 추가

claude CLI(Claude Code)를 사용한다. GitHub Actions 에서는 CLAUDE_CODE_OAUTH_TOKEN
또는 ANTHROPIC_API_KEY 비밀값이 있어야 하며, 없거나 실패하면 정리 없이 넘어간다.
"""
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
ARCHIVE = ROOT / "archive"


def make_prompt(d):
    lines = []
    for s in d["sections"]:
        lines.append(f"\n[{s['name']}]")
        for i, it in enumerate(s["items"], 1):
            lines.append(f"{i}. {it['title']} ({it['source']})")
    names = [s["name"] for s in d["sections"]]
    return f"""너는 한국 해운회사(선박관리회사) 실무자를 위한 아침 뉴스 브리핑 편집자다.
아래는 {d['date']} 기준 최근 기사 제목 목록이다(분야별, 번호는 분야 안의 순번).

{chr(10).join(lines)}

할 일:
1. 오늘 전체 흐름을 한 문장(60자 이내)으로 쓴다.
2. 각 분야마다 기사들을 주제별로 묶어 핵심을 2~4개 항목으로 정리한다. 항목마다 한 문장(80자 이내), 근거 기사 번호를 refs 에 넣는다.
3. 제목에 없는 사실·수치는 지어내지 않는다. 해운과 관계없는 기사는 무시한다. 영어 기사도 한국어로 정리한다.
4. 마지막에 "실무 체크포인트"로 선박관리 실무자가 눈여겨볼 점 2~3개를 쓴다(제목 근거 범위 안에서).

반드시 아래 JSON 하나만 출력한다(설명·코드블록 없이):
{{"headline": "...", "sections": [{{"name": "분야 이름", "points": [{{"text": "...", "refs": [1, 3]}}]}}], "checkpoints": ["...", "..."]}}
분야 이름은 다음 중 하나와 정확히 같게: {json.dumps(names, ensure_ascii=False)}
"""


def run_claude(prompt):
    exe = shutil.which("claude")
    if not exe:
        raise RuntimeError("claude CLI 없음")
    r = subprocess.run([exe, "-p", "--model", "sonnet", "--output-format", "text"],
                       input=prompt, capture_output=True, text=True, encoding="utf-8", timeout=600)
    if r.returncode != 0:
        raise RuntimeError(r.stderr.strip()[:500] or r.stdout.strip()[:500])
    m = re.search(r"\{.*\}", r.stdout, re.S)
    if not m:
        raise RuntimeError("JSON 없음: " + r.stdout[:300])
    return json.loads(m.group(0))


def main():
    files = sorted(ARCHIVE.glob("*.json"))
    if len(sys.argv) > 1:
        files = [ARCHIVE / f"{sys.argv[1]}.json"]
    f = files[-1]
    d = json.loads(f.read_text(encoding="utf-8"))
    try:
        d["summary"] = run_claude(make_prompt(d))
        f.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"정리 완료: {f.name}")
    except Exception as e:
        print(f"! 정리 실패(정리 없이 진행): {e}", file=sys.stderr)


if __name__ == "__main__":
    main()
