"""구글 뉴스 링크 → 실제 기사 주소 → 본문 텍스트 추출 (파이썬 기본 라이브러리만 사용)."""
import html
import json
import re
import urllib.parse
import urllib.request

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0 Safari/537.36"


def _get(url, data=None, headers=None, timeout=20):
    h = {"User-Agent": UA, "Accept-Language": "ko,en;q=0.8"}
    h.update(headers or {})
    req = urllib.request.Request(url, data=data, headers=h)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        raw = r.read(3_000_000)
        cs = r.headers.get_content_charset()
    if not cs:
        m = re.search(rb'charset=["\']?([\w-]+)', raw[:4000], re.I)
        cs = m.group(1).decode() if m else "utf-8"
    try:
        return raw.decode(cs, errors="replace")
    except LookupError:
        return raw.decode("utf-8", errors="replace")


def decode_google_news(link):
    """news.google.com/rss/articles/<id> → 원래 기사 주소. 실패하면 None."""
    m = re.search(r"/articles/([^?]+)", link)
    if not m:
        return link
    gid = m.group(1)
    page = _get(f"https://news.google.com/rss/articles/{gid}")
    sg = re.search(r'data-n-a-sg="([^"]+)"', page)
    ts = re.search(r'data-n-a-ts="([^"]+)"', page)
    if not (sg and ts):
        return None
    inner = ('["garturlreq",[["X","X",["X","X"],null,null,1,1,"US:en",null,1,null,null,null,null,null,0,1],'
             '"X","X",1,[1,1,1],1,1,null,0,0,null,0],"%s",%s,"%s"]') % (gid, ts.group(1), sg.group(1))
    freq = json.dumps([[["Fbv4je", inner, None, "generic"]]])
    body = urllib.parse.urlencode({"f.req": freq}).encode()
    txt = _get("https://news.google.com/_/DotsSplashUi/data/batchexecute", data=body,
               headers={"Content-Type": "application/x-www-form-urlencoded;charset=UTF-8"})
    arr = json.loads(txt.split("\n\n", 1)[1])
    for row in arr:
        if isinstance(row, list) and len(row) > 2 and row[1] == "Fbv4je" and row[2]:
            return json.loads(row[2])[1]
    return None


def extract_text(page, limit=2500):
    """기사 HTML 에서 본문 비슷한 문단을 뽑는다(간이 방식)."""
    desc = ""
    m = re.search(r'<meta[^>]+(?:property|name)=["\'](?:og:description|description)["\'][^>]+content=["\']([^"\']+)', page, re.I)
    if m:
        desc = html.unescape(m.group(1)).strip()
    page = re.sub(r"(?is)<(script|style|noscript|header|footer|nav|aside|form)[^>]*>.*?</\1>", " ", page)
    chunks = re.findall(r"(?is)<p[^>]*>(.*?)</p>", page)
    if sum(len(c) for c in chunks) < 300:  # <p> 없이 <br> 로 쓰는 한국 언론사 대비
        chunks = re.split(r"(?i)<br\s*/?>", page)
    paras = []
    for c in chunks:
        t = html.unescape(re.sub(r"(?s)<[^>]+>", " ", c))
        t = re.sub(r"\s+", " ", t).strip()
        if len(t) >= 40 and not re.search(r"(무단|재배포|저작권|Copyright|기자 \w+@|구독|광고)", t):
            paras.append(t)
    text = " ".join(paras)
    if len(text) < 200 and desc:
        text = desc + " " + text
    return text[:limit].strip()


def fetch_article(link):
    """(실제 주소, 본문) — 실패하면 (None 또는 주소, "")."""
    import time
    url = None
    for wait in (0, 2, 5):
        time.sleep(wait)
        try:
            url = decode_google_news(link)
        except Exception:
            url = None
        if url:
            break
    if not url:
        return None, ""
    try:
        return url, extract_text(_get(url))
    except Exception:
        return url, ""


if __name__ == "__main__":
    import sys
    u, t = fetch_article(sys.argv[1])
    print(u)
    print(len(t), t[:600])
