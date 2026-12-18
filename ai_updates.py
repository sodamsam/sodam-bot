# -*- coding: utf-8 -*-
"""새로 나온 AI 기능 찾기 — 각 회사의 공식 업데이트 페이지를 직접 읽는다.

네이버 「소담쌤 따라하기」의 소재와 근거로 쓴다(naver_post.py).
뉴스 기사보다 공식 페이지가 '누가 쓸 수 있는지·어떻게 켜는지'를 정확히 적어 두기 때문이다.
Gemini 검색 근거(google_search)는 무료 키에서 429가 나서 쓰지 않는다(2026-12-18).

  fetch_updates()  → 최근 N일 안의 업데이트 목록 [{key, service, date, title, body, url}]
  pick_update()    → 아직 안 다룬 것 중 개인이 바로 써 볼 수 있는 것 1건 + 한국어 근거 메모
"""
import datetime
import html as htmllib
import re

import requests

SOURCES = [
    {"service": "챗GPT", "url": "https://help.openai.com/en/articles/6825453-chatgpt-release-notes",
     "date_re": r"^(January|February|March|April|May|June|July|August|September|October|November|December) \d{1,2}, \d{4}$",
     "fmt": "%B %d, %Y"},
    {"service": "클로드", "url": "https://support.claude.com/en/articles/12138966-release-notes",
     "date_re": r"^(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec) \d{1,2}, \d{4}$", "fmt": "%b %d, %Y"},
    {"service": "제미나이", "url": "https://gemini.google/release-notes/",
     "date_re": r"^\d{4}\.\d{2}\.\d{2}$", "fmt": "%Y.%m.%d"},
]
MAX_BODY = 2500
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131 Safari/537.36"}

# 개인 독자에게 맞지 않는 업데이트(관리자·기업·개발자 전용)는 미리 거른다
SKIP_RE = re.compile(r"\b(admins?|Enterprise only|Enterprise plans|Edu|API|SDK|developers?|workspace owners?|SCIM|SSO|"
                     r"Claude Code|Codex|compliance|audit log)\b", re.I)


def html_to_lines(page):
    s = re.sub(r"(?s)<(script|style|noscript)[^>]*>.*?</\1>", " ", page)
    s = re.sub(r"<[^>]+>", "\n", s)
    s = htmllib.unescape(s).replace("\xa0", " ")
    return [ln.strip() for ln in s.split("\n") if ln.strip()]


def split_entries(lines, src, since):
    """날짜 줄을 기준으로 업데이트를 나눈다. since(date)보다 오래된 것은 뺀다."""
    date_re = re.compile(src["date_re"])
    out, cur = [], None
    for ln in lines:
        if date_re.match(ln):
            if cur and cur["lines"]:
                out.append(cur)
            try:
                d = datetime.datetime.strptime(ln, src["fmt"]).date()
            except ValueError:
                d = None
            cur = {"date": d, "lines": []}
            continue
        if cur is not None:
            cur["lines"].append(ln)
    if cur and cur["lines"]:
        out.append(cur)
    items = []
    for e in out:
        if not e["date"] or e["date"] < since:
            continue
        title, body = e["lines"][0], " ".join(e["lines"][1:])[:MAX_BODY]
        if len(body) < 60:
            continue
        items.append({"key": f"{src['service']}|{e['date']}|{title[:60]}", "service": src["service"],
                      "date": e["date"].isoformat(), "title": title, "body": body, "url": src["url"]})
    return items


def fetch_updates(days=14, today=None, get=None):
    get = get or (lambda u: requests.get(u, headers=UA, timeout=25))
    today = today or datetime.date.today()
    since = today - datetime.timedelta(days=days)
    items = []
    for src in SOURCES:
        try:
            r = get(src["url"])
            if r.status_code != 200:
                print(f"[새 AI] {src['service']} 업데이트 페이지 {r.status_code} — 건너뜀")
                continue
            got = split_entries(html_to_lines(r.text), src, since)
            print(f"[새 AI] {src['service']}: 최근 {days}일 업데이트 {len(got)}건")
            items += got
        except Exception as e:
            print(f"[새 AI] {src['service']} 읽기 실패: {e}")
    return items


JUDGE_PROMPT = """너는 40~60대 AI 초보에게 새 기능을 알려 주는 블로그의 편집자다.
아래 [공식 업데이트]가 '한국에 사는 개인이 무료 계정이나 개인 유료 요금제로, PC 웹이나 휴대폰 앱에서 오늘 직접 써 볼 수 있는 기능'인지 판단해라.
맞지 않는 예: 기업·팀·교육 관리자 전용, 개발자·API, 미국 등 특정 나라만, 출시 예정, 애플워치처럼 가진 사람이 드문 기기 전용.

JSON 하나로만 답하라.
- suitable: true/false
- reason: 한 문장
- feature: 기능 이름(한국어, 20자 이내)
- notes: suitable이면 공식 업데이트에 적힌 사실만 한국어로 정리(무엇이 됐나 / 누가 쓸 수 있나 / 켜고 쓰는 방법 / 주의할 점). 적혀 있지 않은 것은 '공식 안내에 없음'. 메뉴·버튼 이름은 원문 그대로 괄호에 함께 적는다.

[공식 업데이트] {service} · {date}
{title}
{body}"""


def order_candidates(cands, last_service=""):
    """회사별 최신 순으로 줄 세운 뒤 번갈아 꺼낸다(한 회사 업데이트가 몰린 날에도 고루 보게).
    어제 다룬 회사는 맨 뒤에서 시작한다."""
    by = {}
    for i in sorted(cands, key=lambda i: i["date"], reverse=True):
        by.setdefault(i["service"], []).append(i)
    services = sorted(by, key=lambda sv: (sv == last_service, -int(by[sv][0]["date"].replace("-", ""))))
    out = []
    while any(by.values()):
        for sv in services:
            if by[sv]:
                out.append(by[sv].pop(0))
    return out


def pick_update(used_keys, llm, items=None, max_checks=9, last_service=""):
    """아직 안 다룬 업데이트 중 개인이 바로 써 볼 수 있는 것 1건. (item, judge) 또는 (None, None)."""
    items = items if items is not None else fetch_updates()
    used = set(used_keys)
    cands = [i for i in items if i["key"] not in used and not SKIP_RE.search(i["title"])]
    for it in order_candidates(cands, last_service)[:max_checks]:
        try:
            j = llm(JUDGE_PROMPT.format(**it))
        except Exception as e:
            print(f"[새 AI] 판단 실패: {e}")
            continue
        if isinstance(j, dict) and j.get("suitable") and len(str(j.get("notes", ""))) >= 80:
            print(f"[새 AI] 선정: {it['service']} {it['date']} 「{it['title'][:50]}」")
            return it, j
        print(f"[새 AI] 제외: 「{it['title'][:50]}」 — {(j or {}).get('reason', '형식 오류') if isinstance(j, dict) else '형식 오류'}")
    return None, None
