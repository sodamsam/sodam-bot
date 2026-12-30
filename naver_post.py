# -*- coding: utf-8 -*-
"""네이버 블로그 글 자동 준비 (하루 1편) — 연재 「소담쌤 따라하기」.

GitHub Actions에서 돌아 '오늘 올릴 블로그 글 + 이미지'를 만들어 naver_queue/ 에 쌓아 둔다.
실제 발행은 내 PC 크롬의 '소담 허브 네이버 도우미' 확장프로그램이 이 파일을 읽어서 한다
(네이버는 글쓰기 API가 없어 로그인된 내 브라우저에서만 올릴 수 있다).

2026-12-18부터(기획: docs/09_네이버_따라하기_기획.md)
  1순위: 챗GPT·클로드·제미나이 공식 업데이트 페이지(ai_updates.py)에서 개인이 바로 써 볼 새 기능 → 보면서 따라 하는 단계 글
  2순위: 소식·근거가 없으면 네이버 자동완성 검색어로 같은 형식의 따라 하기 글
  그림: naver_cards.py (가로 1280×720 흰 바탕 — 인스타 카드와 다르게)
  예전 함수(write_post·build_html 등)는 지우지 않고 남겨 둔다(테스트·되돌리기용).

품질 원칙(fail-closed): 근거 없는 숫자·기관명·마감 문구가 남으면 한 번 다시 쓰게 하고, 그래도 남으면 그날은 만들지 않는다.

DRY_RUN=yes 면 previews/ 에만 저장하고 아무것도 올리지 않는다.
FORCE=yes 면 오늘 글이 이미 있어도 '날짜-2' 이름으로 새로 만들고, 그날 예전 글은 목록에서 뺀다.
"""
import datetime
import html
import json
import os
import re
import subprocess
import sys

import requests

import config
import humanize

REPO = os.path.dirname(os.path.abspath(__file__))
QUEUE_DIR = os.path.join(REPO, "naver_queue")
STATE_FILE = os.path.join(REPO, "state", "naver_posted.json")
KST = datetime.timezone(datetime.timedelta(hours=9))
KEEP_IN_INDEX = 10

# 자동완성을 물어볼 씨앗 말
SEEDS = ["챗GPT 사용법", "챗GPT로", "챗GPT 프롬프트", "클로드 사용법", "제미나이 사용법",
         "AI 활용", "AI로", "챗GPT", "클로드", "제미나이",
         # 일거리 씨앗(12/21 추가): 기초 글쓰기 글만 반복되지 않게 실제 일에서 찾는 말을 넓힌다
         "챗GPT 엑셀", "챗GPT 요약", "챗GPT 번역", "챗GPT 이메일", "챗GPT 사진", "AI 회의록",
         "AI PPT", "제미나이 사진", "클로드 문서", "AI 블로그"]
# 글감으로 좋은 말(업무·생활에서 바로 해볼 수 있는 것)
GOOD_WORDS = ("사용법", "방법", "프롬프트", "엑셀", "PPT", "ppt", "보고서", "요약", "번역", "회의록", "메일",
              "이미지", "사진", "글쓰기", "블로그", "한글", "문서", "기획서", "자기소개서", "영어", "공부",
              "활용", "설치", "가입", "시작", "초보", "꿀팁", "정리", "만들기")
# 사실 확인이 필요한 말(가격·요금)과 계정 성격에 안 맞는 말은 검색어 글에서 뺀다
BAD_WORDS = ("주가", "주식", "관련주", "투자", "코인", "탈옥", "우회", "크랙", "대필", "성인", "19", "해킹",
             "요금", "가격", "할인", "환불", "결제", "구독료", "무료", "오류", "먹통", "장애", "점검", "나무위키",
             "논란", "소송", "사망", "자살", "정치", "대통령", "선거", "로또", "당첨", "사주", "운세",
             "로그인", "로그아웃", "탈퇴", "책", "강의", "사이트", "교육", "자격증", "학원",
             # 뜻 풀이·모음·시험 이름은 따라 하기 글이 안 된다(12/21 "ai 활용능력"이 자격시험 이름이었음)
             "능력", "뜻", "모음", "공유", "도서", "추천", "자격")
# 이것만 있으면 '기초 사용법' 글이 되풀이된다. 실제 일거리 말이 하나는 있어야 쓴다
GENERIC_WORDS = ("사용법", "방법", "활용", "초보", "시작", "꿀팁", "가입", "설치")

CLAIM_PATTERN = re.compile(
    r"\d[\d,]*\s*(?:만\s*원|원|명|개소|개월|건|퍼센트|%|배)"
    r"|\d+\s*월\s*\d+\s*일|\d+\s*일\s*(?:까지|간)|\d{2,4}-\d{3,4}-\d{4}"
)
RISKY_WORDS = ("선착순", "마감 임박", "조기 마감", "오늘까지", "내일까지", "전액", "100%", "무조건", "보장")

FOOTER = "소담쌤 · 가장 쉬운 AI 활용법 · 왕초보도 오늘 바로 쓰는 AI 안내소"


def dry_run():
    return os.environ.get("DRY_RUN", "").strip().lower() in ("1", "y", "yes", "true")


# ── 상태 ─────────────────────────────────────────────────────

def load_state():
    try:
        with open(STATE_FILE, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {"dates": {}, "used_keywords": [], "used_titles": []}


def save_json(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


# ── 소재 고르기 ──────────────────────────────────────────────

def naver_suggest(query):
    """네이버 검색창 자동완성 목록(사람들이 실제로 치는 말)."""
    r = requests.get(
        "https://ac.search.naver.com/nx/ac",
        params={"q": query, "con": "1", "frm": "nv", "ans": "2", "r_format": "json", "r_enc": "UTF-8",
                "r_unicode": "0", "t_koreng": "1", "run": "2", "rev": "4", "q_enc": "UTF-8", "st": "100"},
        headers={"User-Agent": "Mozilla/5.0"}, timeout=10)
    data = r.json()
    return [i[0] for i in data["items"][0]] if data.get("items") else []


def keyword_score(phrase):
    """검색어가 글감으로 얼마나 좋은지. 0 이하면 쓰지 않는다."""
    if any(b in phrase for b in BAD_WORDS):
        return 0
    if not 5 <= len(phrase) <= 24 or len(phrase.split()) < 2:
        return 0
    if not task_words(phrase):
        return 0
    return 1 + sum(2 for g in GOOD_WORDS if g in phrase)


def task_words(phrase):
    """검색어 속 실제 일거리 말(엑셀·요약·번역 등)."""
    return {g.lower() for g in GOOD_WORDS if g not in GENERIC_WORDS and g.lower() in phrase.lower()}


def pick_keyword(used_keywords, suggest=naver_suggest):
    """아직 안 쓴 검색어 중 점수가 가장 높은 것. 없으면 None."""
    used = {re.sub(r"\s", "", k) for k in used_keywords}
    # 최근 5편과 같은 일거리면 점수를 깎아 주제가 돌아가게 한다
    recent = set().union(*[task_words(k) for k in used_keywords[-5:]]) if used_keywords else set()
    best = None
    for order, seed in enumerate(SEEDS):
        try:
            phrases = suggest(seed)
        except Exception as e:
            print(f"[네이버글] '{seed}' 자동완성 실패(건너뜀): {e}")
            continue
        for rank, ph in enumerate(phrases):
            ph = re.sub(r"gpt", "GPT", ph.strip(), flags=re.I)   # 자동완성은 소문자로 온다
            if re.sub(r"\s", "", ph) in used:
                continue
            s = keyword_score(ph)
            if s <= 0:
                continue
            s -= 3 * len(task_words(ph) & recent)
            key = (-s, order, rank)
            if best is None or key < best[0]:
                best = (key, ph)
    return best[1] if best else None


# ── 글 쓰기 ──────────────────────────────────────────────────

PERSONA = """너는 '소담쌤'이다. 컴퓨터가 익숙하지 않은 40~60대에게 AI 활용법을 옆에서 차근차근 알려주는 다정한 강사다.
말투: 부드러운 존댓말, 짧은 문장, 어려운 용어는 바로 우리말로 풀이. 과장·낚시·겁주기 금지.
늦게 AI를 배운 사람의 눈높이로 쓴다. "저도 마흔 넘어…" 같은 자기소개 문장은 글마다 되풀이하지 않는다."""
PERSONA = PERSONA + "\n\n" + humanize.rules_prompt()

HOWTO_PROMPT = PERSONA + """

네이버에서 사람들이 실제로 검색하는 말 「{keyword}」 로 들어온 사람이 끝까지 읽고 바로 따라 할 수 있는 블로그 글을 써라.

규칙
- 제목(title): 「{keyword}」의 핵심 낱말을 그대로 넣고 40자 이내. 나이·'교시' 같은 말은 넣지 않는다.
- intro: 이 글을 읽으면 무엇을 할 수 있게 되는지 3~4문장.
- sections: 3~4개. 각 section은 heading(소제목), paragraphs(문단 2~3개), steps(따라 하는 순서, 없으면 빈 배열).
  어느 버튼을 누르는지까지 건너뛰지 말고 적는다.
- prompt: 독자가 그대로 복사해 쓸 수 있는 AI 지시문 1개(4~8줄, 바꿀 곳은 [대괄호]).
- prompt_situation: 이 지시문을 언제 쓰는지 한 문장.
- example: 지시문을 넣었을 때 나오는 결과의 짧은 예시(5줄 이내).
- tip: 한 가지 더 알려줄 요령 1~2문장.
- closing: 오늘 해볼 일 한 가지로 마무리하는 2문장.
- tags: 해시태그용 낱말 6~8개(# 없이).
- card_points: 요점 3개. 각 항목은 title(14자 이내), desc(30자 이내).

절대 금지: 가격·요금·할인율·통계 수치·날짜·기간·기관 이름을 쓰지 마라(확인할 수 없는 사실이다).
화면 메뉴 이름이 확실하지 않으면 "화면 아래 입력칸"처럼 위치로 설명하라.

JSON 하나로만 답하라. 키: title, intro, sections, prompt, prompt_situation, example, tip, closing, tags, card_points"""

NEWS_PROMPT = PERSONA + """

아래 [소식]을 처음 듣는 사람도 이해하도록 풀어 쓰는 블로그 글을 써라.

규칙
- [소식]에 적힌 사실만 쓴다. 적혀 있지 않은 숫자·날짜·금액·기관 이름·신청 방법은 절대 지어내지 마라.
  자세한 내용이 [소식]에 없으면 "자세한 내용은 공식 안내를 확인해 주세요"라고 쓴다.
- 제목(title): 사람들이 검색할 낱말(제품·제도 이름)을 넣고 40자 이내.
- intro: 무슨 소식인지 3~4문장.
- sections: 3개. heading, paragraphs(문단 2~3개), steps(없으면 빈 배열).
  순서: 무슨 일인가 → 나에게 어떤 의미인가 → 오늘 해볼 수 있는 것.
- closing: 2문장.
- tags: 해시태그용 낱말 6~8개(# 없이).
- card_points: 요점 3개. 각 항목은 title(14자 이내), desc(30자 이내).

JSON 하나로만 답하라. 키: title, intro, sections, closing, tags, card_points

[소식]
{source}"""


def call_gemini_json(prompt):
    url = ("https://generativelanguage.googleapis.com/v1beta/models/"
           f"{config.GEMINI_MODEL}:generateContent")
    body = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"temperature": 0.6, "maxOutputTokens": 6000,
                             "responseMimeType": "application/json"},
    }
    r = requests.post(url, json=body, headers={"x-goog-api-key": config.GEMINI_API_KEY}, timeout=120)
    if not r.ok:
        raise RuntimeError(f"Gemini 호출 실패: {r.status_code} {r.text[:200]}")
    try:
        return json.loads(r.json()["candidates"][0]["content"]["parts"][0]["text"])
    except (KeyError, IndexError, ValueError) as e:
        raise RuntimeError(f"Gemini 응답 형식 오류: {e}")


def _json_from_text(text):
    """모델 답에서 첫 JSON 객체만 꺼낸다(앞뒤 설명·```json 표시가 붙어 와도)."""
    start = text.find("{")
    if start < 0:
        raise RuntimeError("JSON이 없는 응답")
    obj, _ = json.JSONDecoder().raw_decode(text[start:])
    return obj


def call_claude_json(prompt, effort="medium"):
    import anthropic
    client = anthropic.Anthropic(api_key=config.ANTHROPIC_API_KEY)
    r = client.messages.create(
        model=config.CLAUDE_MODEL_NAVER,
        max_tokens=16000,
        output_config={"effort": effort},
        messages=[{"role": "user", "content": prompt + "\n\nJSON 객체 하나만 답하세요. 다른 말은 쓰지 마세요."}],
    )
    if r.stop_reason == "refusal":
        raise RuntimeError("Claude가 답을 거절함")
    text = "".join(b.text for b in r.content if b.type == "text")
    return _json_from_text(text)


def call_llm_json(prompt, effort="medium"):
    """Claude 키가 있으면 Claude Haiku, 안 되면 Gemini."""
    if config.ANTHROPIC_API_KEY:
        try:
            return call_claude_json(prompt, effort)
        except Exception as e:
            print(f"[네이버글] Claude 실패 → Gemini로: {type(e).__name__}: {str(e)[:200]}")
    return call_gemini_json(prompt)


def call_llm_judge(prompt):
    return call_llm_json(prompt, effort="low")   # 기능 판단은 짧게


def draft_text(d):
    """검사·글자 수 계산용으로 글 전체를 한 줄로 잇는다."""
    out = [str(d.get("title", "")), str(d.get("intro", ""))]
    for s in d.get("sections") or []:
        out.append(str(s.get("heading", "")))
        out += [str(p) for p in s.get("paragraphs") or []]
        out += [str(p) for p in s.get("steps") or []]
    for k in ("prompt", "example", "tip", "closing"):
        out.append(str(d.get(k, "")))
    for p in d.get("card_points") or []:
        out.append(f"{p.get('title', '')} {p.get('desc', '')}")
    return "\n".join(out)


def clean_draft(d):
    """초안의 모든 글에 AI 티 지우기(기계적 손질)를 적용한다. 복붙 지시문·예시는 그대로 둔다."""
    for k in ("title", "intro", "prompt_situation", "tip", "closing"):
        if isinstance(d.get(k), str):
            d[k] = humanize.clean(d[k])
    for s in d.get("sections") or []:
        if isinstance(s.get("heading"), str):
            s["heading"] = humanize.clean(s["heading"])
        s["paragraphs"] = [humanize.clean(str(p)) for p in s.get("paragraphs") or []]
        s["steps"] = [humanize.clean(str(p)) for p in s.get("steps") or []]
    return d


def reading_text(d):
    """독자가 읽는 글 부분만(지시문·예시·카드 요점 제외) — AI 티 검사용."""
    out = [str(d.get("intro", ""))]
    for s in d.get("sections") or []:
        out += [str(p) for p in s.get("paragraphs") or []]
    out += [str(d.get("tip", "")), str(d.get("closing", ""))]
    return "\n".join(out)


def check_shape(d, kind):
    """형식 문제를 찾는다. 문제가 없으면 빈 목록."""
    problems = []
    title = str(d.get("title", "")).strip()
    if not 8 <= len(title) <= 48:
        problems.append("제목 길이")
    sections = d.get("sections") or []
    if len(sections) < 3 or any(not s.get("heading") or not s.get("paragraphs") for s in sections):
        problems.append("소제목·문단 부족")
    if len(draft_text(d)) < 800:
        problems.append("본문이 너무 짧음")
    if kind == "howto" and len(str(d.get("prompt", "")).strip()) < 30:
        problems.append("복붙 지시문 없음")
    if len(d.get("card_points") or []) < 3:
        problems.append("요점 3개 없음")
    return problems


def find_claims(text, source_text=""):
    """근거(source_text)에 없는 숫자·마감·보장 표현을 찾는다."""
    norm = re.sub(r"[\s,]", "", source_text)
    found = [m.group() for m in CLAIM_PATTERN.finditer(text) if re.sub(r"[\s,]", "", m.group()) not in norm]
    found += [w for w in RISKY_WORDS if w in text and w not in source_text]
    return found


def write_post(kind, keyword=None, news=None, llm=call_llm_json):
    """글 초안(dict)을 만든다. 두 번 안에 통과하지 못하면 None."""
    if kind == "howto":
        base, source = HOWTO_PROMPT.format(keyword=keyword), ""
    else:
        source = f"{news['title']}\n{news.get('summary', '')}"
        base = NEWS_PROMPT.format(source=source)
    extra = ""
    for attempt in (1, 2):
        try:
            d = llm(base + extra)
        except Exception as e:
            print(f"[네이버글] {attempt}차 작성 실패: {e}")
            continue
        if not isinstance(d, dict):
            continue
        d = clean_draft(d)
        problems = check_shape(d, kind)
        claims = find_claims(draft_text(d), source)
        if kind == "news":
            import auto_post
            claims = sorted(set(claims) | set(auto_post.find_fabrications(draft_text(d), source)))
        tells = humanize.find_tells(reading_text(d))
        if len(tells) >= 3:
            problems.append("AI 티가 많음(" + ", ".join(tells) + ")")
        if not problems and not claims:
            return d
        print(f"[네이버글] {attempt}차 초안 반려 — 형식: {problems} / 근거 없는 표현: {claims[:8]}")
        extra = ("\n\n[다시 쓰기] 앞선 초안에 문제가 있었다. "
                 + (f"형식 문제: {', '.join(problems)}. " if problems else "")
                 + (f"다음 표현은 근거가 없으니 빼라: {', '.join(claims[:12])}." if claims else ""))
    return None


# ── HTML 만들기 ──────────────────────────────────────────────

def _p(text):
    return "<p>" + html.escape(str(text).strip()).replace("\n", "<br>") + "</p>"


def _img(url):
    return f'<p><img src="{html.escape(url, quote=True)}" alt=""></p>' if url else ""


def load_cta():
    """수익 연결 문구(허브의 '수익·벤치마킹' 탭에서 저장). 없으면 빈 값."""
    try:
        with open(os.path.join(REPO, "style", "cta.json"), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def build_html(d, kind, images):
    """네이버 글쓰기 창에 붙여넣을 HTML. images 는 공개 URL 목록(검색어 글 4장, 소식 글 1장)."""
    img = (list(images) + [""] * 4)[:4]
    parts = [_p(d["intro"]), _img(img[0])]
    for s in d["sections"]:
        parts.append(f"<h3>{html.escape(str(s['heading']).strip())}</h3>")
        parts += [_p(p) for p in s.get("paragraphs") or []]
        steps = [str(x).strip() for x in s.get("steps") or [] if str(x).strip()]
        if steps:
            parts.append("<p>" + "<br>".join(
                html.escape(f"{n}. {re.sub(r'^\d+[.)]\s*', '', x)}") for n, x in enumerate(steps, 1)) + "</p>")
    if kind == "howto":
        parts.append("<h3>그대로 복사해서 쓰는 지시문</h3>")
        if d.get("prompt_situation"):
            parts.append(_p(d["prompt_situation"]))
        parts.append("<blockquote>" + html.escape(str(d["prompt"]).strip()).replace("\n", "<br>") + "</blockquote>")
        parts.append(_img(img[1]))
        if d.get("example"):
            parts += ["<h3>이렇게 나와요</h3>", _p(d["example"]), _img(img[2])]
        if d.get("tip"):
            parts += ["<h3>한 가지 더</h3>", _p(d["tip"])]
    parts += [_p(d.get("closing", "")), _img(img[3]) if kind == "howto" else "", _p(FOOTER)]
    cta = load_cta()
    if cta.get("text"):
        parts.append(_p(cta["text"] + ("\n" + cta["url"] if cta.get("url") else "")))
    return "\n".join(x for x in parts if x and x != "<p></p>")


def build_text(d, kind):
    """이미지 없이 글자만 있는 판(붙여넣기 실패 때 쓰는 대비용)."""
    lines = [str(d["intro"]).strip(), ""]
    for s in d["sections"]:
        lines += [f"■ {str(s['heading']).strip()}"] + [str(p).strip() for p in s.get("paragraphs") or []]
        lines += [f"{n}. {str(x).strip()}" for n, x in enumerate(s.get("steps") or [], 1)] + [""]
    if kind == "howto":
        lines += ["■ 그대로 복사해서 쓰는 지시문", str(d["prompt"]).strip(), ""]
        if d.get("example"):
            lines += ["■ 이렇게 나와요", str(d["example"]).strip(), ""]
        if d.get("tip"):
            lines += ["■ 한 가지 더", str(d["tip"]).strip(), ""]
    lines += [str(d.get("closing", "")).strip(), "", FOOTER]
    cta = load_cta()
    if cta.get("text"):
        lines += ["", cta["text"]] + ([cta["url"]] if cta.get("url") else [])
    return "\n".join(lines)


# ── 이미지 ───────────────────────────────────────────────────

def make_images(d, kind, post_id, now):
    """카드 이미지를 만들어 파일 경로 목록을 돌려준다(JPEG)."""
    import card_news
    out_dir = os.path.join(REPO, "previews" if dry_run() else "cards")
    points = [{"title": str(p.get("title", ""))[:20], "desc": str(p.get("desc", ""))[:40]}
              for p in (d.get("card_points") or [])[:3]]
    if kind == "howto":
        pngs = card_news.generate_prompt_slides(
            {"series": "소담쌤 따라 하기", "headline": d["title"], "situation": d.get("prompt_situation", ""),
             "prompt": d["prompt"], "example": d.get("example") or "지시문을 넣으면 정리된 결과가 바로 나옵니다.",
             "tip": d.get("tip", "")}, out_dir, stem=f"naver_{post_id}")
    else:
        png = os.path.join(out_dir, f"naver_{post_id}.png")
        card_news.generate_news_card(
            {"category": "소담쌤 AI 소식", "headline": d["title"], "points": points,
             "date": f"{now.month}월 {now.day}일"}, png)
        pngs = [png]
    jpgs = []
    for p in pngs:
        jpgs.append(card_news.save_jpeg_copy(p))
        os.remove(p)
    return jpgs



# ── 「소담쌤 따라하기」 (2026-12-18~) ─────────────────────────

GUIDE_STEPS = (3, 5)
# 일본 가나·한자가 섞여 나오는 일이 있다(12/18 "트래ッカー"). 섞이면 다시 쓰게 한다
FOREIGN_SCRIPT = re.compile(r"[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff]")


GUIDE_RULES = """
연재 「소담쌤 따라하기」 블로그 글을 써라. 독자는 화면 옆에 이 글을 띄워 놓고 한 단계씩 보면서 그대로 따라 한다.

규칙
- title: 사람들이 검색할 도구·기능 이름을 넣고 40자 이내. 나이·'교시' 같은 말은 넣지 않는다.
- tool: 도구 이름만(예: 챗GPT, 클로드, 제미나이) 10자 이내.
- what_new: 무엇을 할 수 있게 되는지 2~3문장. 새 기능이면 첫 문장에 기능 이름(영어 원래 이름도 괄호로)을 넣고, 누가 쓸 수 있는지는 근거에 적힌 그대로 쓰거나 없으면 "이용 조건은 공식 안내를 확인해 주세요"라고 쓴다.
- when_to_use: 이럴 때 쓰는 상황 3개(각 25자 이내).
- ready: 준비물 1~3개(각 25자 이내).
- steps: {min_steps}~{max_steps}단계. 각 단계는
    do(무엇을 하나, 20자 이내, '~하기'로 끝냄),
    where(화면 어디서 무엇을 누르는지, 40자 이내),
    check(이렇게 되면 성공, 35자 이내 — '확인해 보세요'가 아니라 화면에 무엇이 보이는지),
    detail(본문 설명 1~2문장).
  건너뛰는 단계 없이, 처음 화면을 여는 것부터 결과를 확인하는 것까지.
- prompt: 독자가 그대로 복사해 쓸 지시문 1개(4~7줄, 바꿀 곳은 [대괄호]).
- prompt_situation: 이 지시문을 언제 쓰는지 한 문장.
- example: 지시문을 넣었을 때 나오는 결과의 짧은 예시(5줄 이내).
- trouble: 자주 막히는 곳 2개. 각 항목 q(15자 이내 질문), a(1~2문장 해결법).
- closing: 오늘 해볼 일 한 가지로 마무리하는 2문장. 질문으로 끝내지 않는다.
- tags: 해시태그용 낱말 6~8개(# 없이).

절대 금지: 근거에 없는 가격·요금·통계 수치·날짜·기간·기관 이름. 근거에 없는 메뉴 이름은 지어내지 말고 "화면 아래 입력칸", "오른쪽 위 버튼"처럼 위치로 설명한다.

JSON 하나로만 답하라. 키: title, tool, what_new, when_to_use, ready, steps, prompt, prompt_situation, example, trouble, closing, tags"""

GUIDE_NEWS_PROMPT = PERSONA + GUIDE_RULES + """

아래 [공식 업데이트]와 [근거 메모]에 적힌 사실과 사용 방법만 쓴다. 이용 조건이 메모에 '확인 안 됨'이면 "자세한 이용 조건은 공식 안내를 확인해 주세요"라고 쓴다.

[공식 업데이트]
{news}

[근거 메모]
{notes}"""

GUIDE_KEYWORD_PROMPT = PERSONA + GUIDE_RULES + """

네이버에서 사람들이 실제로 검색하는 말 「{keyword}」로 들어온 사람을 위한 글이다. 제목에 이 말의 핵심 낱말을 그대로 넣는다."""


def guide_text(d, with_prompt=False):
    """검사용으로 글 전체를 잇는다. 복붙 지시문·예시는 사실 주장이 아니므로 기본은 뺀다."""
    out = [str(d.get(k, "")) for k in ("title", "tool", "what_new", "prompt_situation", "closing")]
    out += [str(x) for x in (d.get("when_to_use") or []) + (d.get("ready") or [])]
    for st in d.get("steps") or []:
        out += [str(st.get(k, "")) for k in ("do", "where", "check", "detail")]
    for t in d.get("trouble") or []:
        out += [str(t.get("q", "")), str(t.get("a", ""))]
    if with_prompt:
        out += [str(d.get("prompt", "")), str(d.get("example", ""))]
    return "\n".join(out)


def guide_reading_text(d):
    out = [str(d.get("what_new", "")), str(d.get("closing", ""))]
    out += [str(st.get("detail", "")) for st in d.get("steps") or []]
    out += [str(t.get("a", "")) for t in d.get("trouble") or []]
    return "\n".join(out)


def clean_guide(d):
    """AI 티 지우기(기계적 손질). 복붙 지시문·예시는 그대로 둔다."""
    for k in ("title", "what_new", "prompt_situation", "closing"):
        if isinstance(d.get(k), str):
            d[k] = humanize.clean(d[k]).strip()
    for k in ("when_to_use", "ready"):
        d[k] = [humanize.clean(str(x)).strip() for x in d.get(k) or [] if str(x).strip()]
    steps = []
    for st in d.get("steps") or []:
        if isinstance(st, dict):
            steps.append({k: humanize.clean(str(st.get(k, ""))).strip() for k in ("do", "where", "check", "detail")})
    d["steps"] = steps
    d["trouble"] = [{"q": humanize.clean(str(t.get("q", ""))).strip(), "a": humanize.clean(str(t.get("a", ""))).strip()}
                    for t in d.get("trouble") or [] if isinstance(t, dict)]
    d["tool"] = str(d.get("tool", "")).strip()[:12]
    return d


def check_guide(d):
    problems = []
    if not 8 <= len(str(d.get("title", "")).strip()) <= 48:
        problems.append("제목 길이")
    steps = d.get("steps") or []
    if not GUIDE_STEPS[0] <= len(steps) <= GUIDE_STEPS[1]:
        problems.append(f"단계 수({len(steps)})")
    for i, st in enumerate(steps, 1):
        if not all(st.get(k) for k in ("do", "where", "check")):
            problems.append(f"{i}단계 칸 비어 있음")
        elif len(st["do"]) > 26 or len(st["where"]) > 52 or len(st["check"]) > 46:
            problems.append(f"{i}단계 그림 글자가 김")
    if len(str(d.get("prompt", "")).strip()) < 30:
        problems.append("복붙 지시문 없음")
    if len(d.get("when_to_use") or []) < 2:
        problems.append("쓰는 상황 부족")
    if len(guide_text(d, with_prompt=True)) < 700:
        problems.append("본문이 너무 짧음")
    odd = FOREIGN_SCRIPT.findall(guide_text(d, with_prompt=True))
    if odd:
        problems.append("한국어가 아닌 글자 섞임(" + "".join(odd[:6]) + ")")
    return problems


def write_guide(news=None, notes="", keyword=None, llm=call_llm_json):
    """따라하기 초안(dict). 두 번 안에 통과하지 못하면 None."""
    fmt = {"min_steps": GUIDE_STEPS[0], "max_steps": GUIDE_STEPS[1]}
    if news:
        source = f"{news['title']}\n{news.get('summary', '')}"
        base = GUIDE_NEWS_PROMPT.replace("{news}", source).replace("{notes}", notes)
        evidence = source + "\n" + notes
    else:
        base, evidence = GUIDE_KEYWORD_PROMPT.replace("{keyword}", keyword), ""
    base = base.replace("{min_steps}", str(fmt["min_steps"])).replace("{max_steps}", str(fmt["max_steps"]))
    extra = ""
    for attempt in (1, 2):
        try:
            d = llm(base + extra)
        except Exception as e:
            print(f"[따라하기] {attempt}차 작성 실패: {e}")
            continue
        if not isinstance(d, dict):
            continue
        d = clean_guide(d)
        problems = check_guide(d)
        claims = find_claims(guide_text(d), evidence)
        tells = humanize.find_tells(guide_reading_text(d))
        if len(tells) >= 3:
            problems.append("AI 티가 많음(" + ", ".join(tells) + ")")
        if not problems and not claims:
            return d
        print(f"[따라하기] {attempt}차 초안 반려 — 형식: {problems} / 근거 없는 표현: {claims[:8]}")
        extra = ("\n\n[다시 쓰기] 앞선 초안에 문제가 있었다. "
                 + (f"형식 문제: {', '.join(problems)}. " if problems else "")
                 + (f"다음 표현은 근거가 없으니 빼라: {', '.join(claims[:12])}." if claims else ""))
    return None


def _li(items):
    return "<p>" + "<br>".join("· " + html.escape(str(x)) for x in items) + "</p>" if items else ""


def build_guide_html(d, images, sources=()):
    """images: {'cover': url, 'step1': url, ..., 'prompt': url, 'summary': url}"""
    im = lambda k: _img(images.get(k, ""))
    parts = [_p(d["what_new"]), im("cover")]
    if d.get("when_to_use"):
        parts += ["<h3>이럴 때 쓰세요</h3>", _li(d["when_to_use"])]
    if d.get("ready"):
        parts += ["<h3>준비물</h3>", _li(d["ready"])]
    parts.append("<h3>보면서 따라 하기</h3>")
    for i, st in enumerate(d["steps"], 1):
        parts.append(f"<h3>{i}단계. {html.escape(st['do'])}</h3>")
        parts.append(im(f"step{i}"))
        parts.append(_p(f"화면 어디서: {st['where']}"))
        if st.get("detail"):
            parts.append(_p(st["detail"]))
        parts.append(_p(f"✔ 이렇게 되면 성공: {st['check']}"))
    parts.append("<h3>그대로 복사해서 쓰는 지시문</h3>")
    if d.get("prompt_situation"):
        parts.append(_p(d["prompt_situation"]))
    parts.append(im("prompt"))
    parts.append("<blockquote>" + html.escape(str(d["prompt"]).strip()).replace("\n", "<br>") + "</blockquote>")
    if d.get("example"):
        parts += ["<h3>이렇게 나와요</h3>", _p(d["example"])]
    if d.get("trouble"):
        parts.append("<h3>막히면 이렇게</h3>")
        parts += [_p(f"Q. {t['q']}\nA. {t['a']}") for t in d["trouble"] if t.get("q")]
    parts += ["<h3>한눈에 정리</h3>", im("summary"), _p(d.get("closing", ""))]
    if sources:
        parts.append(_p("참고한 곳: " + ", ".join(sources)))
    parts.append(_p(FOOTER))
    cta = load_cta()
    if cta.get("text"):
        parts.append(_p(cta["text"] + ("\n" + cta["url"] if cta.get("url") else "")))
    return "\n".join(x for x in parts if x and x != "<p></p>")


def build_guide_text(d, sources=()):
    lines = [d["what_new"], ""]
    if d.get("when_to_use"):
        lines += ["■ 이럴 때 쓰세요"] + [f"· {x}" for x in d["when_to_use"]] + [""]
    if d.get("ready"):
        lines += ["■ 준비물"] + [f"· {x}" for x in d["ready"]] + [""]
    for i, st in enumerate(d["steps"], 1):
        lines += [f"■ {i}단계. {st['do']}", f"화면 어디서: {st['where']}"]
        lines += ([st["detail"]] if st.get("detail") else []) + [f"✔ 이렇게 되면 성공: {st['check']}", ""]
    lines += ["■ 그대로 복사해서 쓰는 지시문", str(d["prompt"]).strip(), ""]
    if d.get("example"):
        lines += ["■ 이렇게 나와요", str(d["example"]).strip(), ""]
    for t in d.get("trouble") or []:
        lines += [f"Q. {t['q']}", f"A. {t['a']}"]
    lines += ["", d.get("closing", "")]
    if sources:
        lines += ["", "참고한 곳: " + ", ".join(sources)]
    lines += ["", FOOTER]
    cta = load_cta()
    if cta.get("text"):
        lines += ["", cta["text"]] + ([cta["url"]] if cta.get("url") else [])
    return "\n".join(lines)


def make_guide_images(d, post_id, label):
    """따라하기 그림을 만들어 (용도, JPEG 경로) 목록을 돌려준다."""
    import card_news
    import naver_cards
    out_dir = os.path.join(REPO, "previews" if dry_run() else "cards")
    out = []
    for role, png in naver_cards.make_all({**d, "label": label}, out_dir, f"naver_{post_id}"):
        out.append((role, card_news.save_jpeg_copy(png, quality=90)))
        os.remove(png)
    return out

# ── 저장 ─────────────────────────────────────────────────────

def _git(*args, check=True):
    return subprocess.run(["git", *args], cwd=REPO, check=check, capture_output=True, text=True)


def _commit_push(message, *paths):
    branch = os.environ.get("GITHUB_REF_NAME", "main")
    _git("config", "user.name", "auto-post-bot")
    _git("config", "user.email", "bot@users.noreply.github.com")
    _git("add", "-A", "--", *paths)
    if _git("diff", "--cached", "--quiet", check=False).returncode == 0:
        return
    _git("commit", "-m", message)
    _git("pull", "--rebase", "origin", branch, check=False)
    _git("push", "origin", branch)


def update_index(entry):
    path = os.path.join(QUEUE_DIR, "index.json")
    try:
        with open(path, encoding="utf-8") as f:
            items = json.load(f).get("items", [])
    except (OSError, ValueError):
        items = []
    items = [i for i in items if i["id"] != entry["id"]] + [entry]
    items = sorted(items, key=lambda i: i["date"])[-KEEP_IN_INDEX:]
    save_json(path, {"items": items})


def force():
    return os.environ.get("FORCE", "").strip().lower() in ("1", "y", "yes", "true")


def drop_index_date(date):
    """같은 날 예전 글을 목록에서 뺀다(FORCE로 다시 만들 때)."""
    path = os.path.join(QUEUE_DIR, "index.json")
    try:
        with open(path, encoding="utf-8") as f:
            items = json.load(f).get("items", [])
    except (OSError, ValueError):
        return
    save_json(path, {"items": [i for i in items if i["date"] != date]})


def main():
    if not config.NAVER_DAILY_ENABLED and not dry_run():
        print("[네이버글] 매일 글을 쉬는 중입니다(config.NAVER_DAILY_ENABLED).")
        return 0
    now = datetime.datetime.now(KST)
    date = now.date().isoformat()
    state = load_state()
    if date in state["dates"] and not dry_run() and not force():
        print(f"[네이버글] 오늘({date}) 글은 이미 준비되어 있습니다.")
        return 0
    if not config.GEMINI_API_KEY:
        print("[네이버글] GEMINI_API_KEY 가 없어 글을 만들 수 없습니다.")
        return 1
    # 글이 안 만들어지는 날 20분마다 계속 다시 시도하지 않도록 하루 3번까지만 해본다
    tried = state.setdefault("tried", {})
    if tried.get(date, 0) >= 3 and not dry_run() and not force():
        print(f"[네이버글] 오늘은 이미 {tried[date]}번 시도했습니다. 내일 다시 합니다.")
        return 0
    if not dry_run():
        state["tried"] = {date: tried.get(date, 0) + 1}
        save_json(STATE_FILE, state)
        _commit_push("봇: 네이버 글 시도 기록", "state/naver_posted.json")

    # 1순위: 공식 업데이트 페이지의 새 기능(개인이 오늘 써 볼 수 있는 것)
    news, notes, sources, keyword, draft, label = None, "", [], None, None, "새로 나온 기능"
    update = None
    try:
        import ai_updates
        last = next((v.get("service", "") for k, v in sorted(state["dates"].items(), reverse=True)), "")
        update, judge = ai_updates.pick_update(state.get("used_updates", []), call_llm_judge, last_service=last)
        if update:
            news = {"title": f"[{update['service']}] {update['title']}", "summary": update["body"]}
            notes = str(judge.get("notes", ""))
            sources = [f"{update['service']} 공식 업데이트 안내({update['date']})"]
            draft = write_guide(news=news, notes=notes)
            if judge.get("feature"):
                label = f"새로 나온 기능 · {str(judge['feature']).strip()[:16]}"
    except Exception as e:
        print(f"[따라하기] 새 기능 찾기 실패: {e}")
    # 2순위: 많이 찾는 검색어로 같은 형식
    if not draft:
        news, update, sources, label = None, None, [], "많이 찾는 사용법"
        keyword = pick_keyword(state["used_keywords"])
        if not keyword:
            print("[네이버글] 쓸 만한 새 검색어가 없습니다. 오늘은 건너뜁니다.")
            return 0
        print(f"[네이버글] 검색어 선정: {keyword}")
        draft = write_guide(keyword=keyword)
    if not draft:
        print("[네이버글] 기준을 통과한 글이 없어 오늘은 만들지 않습니다.")
        return 0

    post_id = date
    if date in state["dates"] and force():
        n = 2
        while os.path.exists(os.path.join(QUEUE_DIR, f"{date}-{n}.json")):
            n += 1
        post_id = f"{date}-{n}"
    roles_files = make_guide_images(draft, post_id, label)
    files = [f for _, f in roles_files]
    if dry_run():
        urls = [os.path.relpath(f, REPO).replace(os.sep, "/") for f in files]
    else:
        import auto_post
        urls = auto_post._publish_card_files(files)
    images = {role: u for (role, _), u in zip(roles_files, urls)}

    tags = [re.sub(r"[#\s]", "", str(t)) for t in (draft.get("tags") or [])][:8]
    post = {
        "id": post_id, "date": date, "kind": "guide", "series": "소담쌤 따라하기", "label": label,
        "keyword": keyword or "", "source_title": (news or {}).get("title", ""), "sources": sources,
        "source_url": (update or {}).get("url", ""),
        "title": str(draft["title"]).strip(),
        "html": build_guide_html(draft, images, sources),
        "text": build_guide_text(draft, sources),
        "tags": [t for t in tags if t],
        "images": urls,
        "created": now.isoformat(timespec="seconds"),
    }
    if dry_run():
        save_json(os.path.join(REPO, "previews", f"naver_{post_id}.json"), post)
        print(f"[네이버글][미리보기] 「{post['title']}」 → previews/naver_{post_id}.json")
        return 0

    save_json(os.path.join(QUEUE_DIR, f"{post_id}.json"), post)
    if post_id != date:
        drop_index_date(date)
    update_index({"id": post_id, "date": date, "title": post["title"], "kind": "guide", "file": f"{post_id}.json"})
    state["dates"][date] = {"id": post_id, "title": post["title"], "kind": "guide", "keyword": keyword or "",
                            "service": (update or {}).get("service", "")}
    if update:
        state["used_updates"] = (state.get("used_updates", []) + [update["key"]])[-300:]
    if keyword:
        state["used_keywords"].append(keyword)
    state["used_titles"] = (state["used_titles"] + [post["title"], post["source_title"]])[-200:]
    state["used_titles"] = [t for t in state["used_titles"] if t]
    save_json(STATE_FILE, state)
    _commit_push("봇: 네이버 블로그 글 준비(따라하기)", "naver_queue", "state/naver_posted.json")
    print(f"[네이버글] 준비 완료: 「{post['title']}」 ({label}, 그림 {len(urls)}장)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
