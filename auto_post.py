# -*- coding: utf-8 -*-
"""매일 자동 글 발행 봇 (v2.0).

GitHub Actions가 1순위 시간대(07~09시 KST) 동안 20분마다 실행하고,
그 시간대에 아직 오늘 발행 안 했다면 바로 1회 발행한다.
1순위 시간대를 놓치면(cron 누락 등) 2순위 시간대(18~20시 KST)에 발행한다.
하루 발행은 1회로 제한한다(날짜 기준 판단).

콘텐츠 파이프라인 (전부 무료):
  - 매 실행마다 정부·지자체 AI 지원 혜택 소재를 먼저 검사한다.
    신선도 점수 3점 이상 + 신청 방법 확인 + 환각 검증을 통과하면 그 날은 혜택 글을 발행한다.
  - 통과하는 혜택 소재가 없으면 순환 큐(POST_CYCLE)를 따라
    "프롬프트 나눔"(주력) 또는 "업무 활용법" 글을 발행한다.
  → Gemini 무료 API로 초안 작성 → Threads API 발행

프롬프트 나눔 글은 본문에 프롬프트 1개, 발행한 글에 댓글로 2개를 더 이어 붙인다.

품질 원칙:
  - 혜택 글은 기사에 실제로 적힌 사실만 언급 (숫자·기관명·전화번호 환각 방어 2단 적용)
  - 모든 글 마지막 줄에 담백한 팔로우 이유 한 줄을 넣어 전환율을 높인다
  - 부드러운 존댓말, 4050 독자 눈높이에 맞춘 쉬운 말
"""
import csv
import hashlib
import json
import os
import re
import subprocess
import time
import datetime
from zoneinfo import ZoneInfo
import requests
import feedparser

import card_host
import card_news
import proofread
import config
import corners
import cta
import hotnews
import instagram_api
import notion_api
import prompt_queue
import reel_maker
import threads_api

KST = ZoneInfo("Asia/Seoul")
POSTED_FILE = os.path.join(os.path.dirname(__file__), "state", "posted.json")
POSTED_LOG_FILE = os.path.join(os.path.dirname(__file__), "data", "posted_log.csv")
POSTED_LOG_COLUMNS = [
    "date_kst", "post_type", "topic", "keyword", "cta_id", "queue_left", "thread_id", "is_draft",
]
TOPIC_DOC_FILE = os.path.join(os.path.dirname(__file__), "docs", "글감_발행목록.md")

# 발행 시간대 정의 (KST 기준)
# 외부 서비스(cron-job.org)가 정시에 깨우면 07시·19시대에 바로 올라간다. 그 호출이 끊겼을 때도 GitHub 자체
# 스케줄(몇 시간씩 밀리는 일이 흔함)이 늦게라도 발행할 수 있도록 허용 시간대를 넉넉하게 둔다.
PRIMARY_HOURS = (7, 8, 9, 10, 11, 12)     # 07:00 ~ 12:59 (아침 글)
BACKUP_HOURS = (18, 19, 20, 21, 22)       # 18:00 ~ 22:59 (저녁 코너 / 아침을 놓쳤을 때 대신 발행)

GEMINI_URL = (
    "https://generativelanguage.googleapis.com/v1beta/models/"
    "{model}:generateContent?key={key}"
)

# 계정 페르소나 — 모든 글의 기준이 되는 정체성
PERSONA = """[계정 정체성 — 소담 AI 랩 (@sodam_ai_lab)]
- 컴퓨터와 스마트폰이 익숙하지 않은 40~50대가 주 대상
  (직장인, 소상공인, 부업 준비생, 집안일하며 배우고 싶은 사람)
- 이들이 "나도 할 수 있겠다"고 느끼게 만드는 것이 이 계정의 목적
- '소담하다'는 이름처럼: 따뜻하고, 담백하고, 과하지 않게
- 옆에서 차근차근 알려주는 다정한 선생님의 목소리
- 전문용어를 자랑하지 않고, 누구나 이해할 수 있는 쉬운 말로
- 항상 "그래서 내가 오늘 뭘 해보면 되는지"까지 알려주는 실용성
- 독자를 가르치려 들지 않고, 함께 해보자고 권하는 태도

[글 버릇 규칙 — AI 티 지우기]
- 긴 줄표(—, –)를 쓰지 않는다. 쉼표나 마침표, 줄바꿈으로 쓴다
- "~가 아니라 ~입니다"처럼 아무도 하지 않은 말을 부정하고 뒤집는 문장을 쓰지 않는다
- 장점·예시·형용사를 세 개씩 묶지 않는다. 두 개로 줄이고 빈자리에는 숫자나 실제 장면을 넣는다
- "좋은 질문이에요", "안녕하세요 여러분" 같은 챗봇식 인사와 맞장구 문장을 쓰지 않는다
- 글 끝에서 앞 내용을 다시 요약하지 않는다. 독자가 바로 할 행동 하나로 끝낸다
- 굵은 글씨(**)와 제목·항목마다 붙는 이모지를 쓰지 않는다
- "혁신적인", "획기적인", "완벽한" 같은 광고성 단어를 쓰지 않고 숫자나 사실로 바꾼다
- 근거 없이 의미를 키우는 꼬리 문장("~를 보여줍니다", "~의 중요성을 알 수 있어요")을 쓰지 않는다
- "전문가들은", "많은 사람들이" 같은 모호한 출처를 쓰지 않는다. 누가·언제·몇 개·얼마인지 쓴다"""

# 7일 주기 순환 큐 — 요일에 고정하지 않아 발행이 누락돼도 순서만 밀리고 깨지지 않는다.
# briefing(주 1회, AI 정책·브리핑 카드뉴스)이 howto 한 자리를 대신한다.
POST_CYCLE = ["prompt", "prompt", "briefing", "prompt", "prompt", "howto", "prompt"]

# 프롬프트/업무활용 글에서 키워드 댓글 퍼널이 없을 때 쓰는 마무리 문구 풀
# "이런 프롬프트 계속 올려요"는 매번 반복되어 뻔해 보이므로 제외한다.
GENERIC_FOLLOW_LINES = [
    "AI 어렵지 않게 풀어드리는 이야기, 계속 올릴게요",
    "이런 활용법 매일 정리해서 올려요",
    "다음에도 바로 써먹을 수 있는 걸로 가져올게요",
]

# benefit 글은 기사 내용에 맞춰 Gemini가 팔로우 이유를 직접 쓰므로 이 문구는
# pick_closing_line()이 인스타 문구로 새지 않도록 막는 고정 기본값일 뿐이다.
BENEFIT_FOLLOW_LINE = "이런 지원 놓치지 않게 계속 찾아서 올려요"

# briefing(주 1회 AI 정책·브리핑 카드뉴스) 글의 고정 마무리 문구.
BRIEFING_FOLLOW_LINE = "이런 AI 소식, 쉬운 말로 정리해서 알려드려요"

# 정확한 키워드 매칭이 안 될 때, 신청 만능 키워드로 유도하는 문구 풀.
# comment_bot.py의 DEFAULT_KEYWORD("신청") 로직과 짝을 이룬다:
# 댓글에 "신청"이 있으면 노션 DB에서 가장 최근 등록된 자료로 자동 응답한다.
APPLY_CTA_LINES = [
    "바로 쓰는 AI 프롬프트 5종 모음, 댓글에 '신청' 남겨주시면 보내드려요",
    "업무에 바로 쓰는 프롬프트 모음집 나눔 중이에요. 댓글에 '신청'이라고 적어주세요",
    "정리해둔 프롬프트 5종, 댓글에 '신청' 남기시면 보내드립니다",
]

# 첫 줄 공식 — 어그로 없이 '정보의 힘'으로 스크롤을 멈추게 하는 패턴 (날마다 랜덤)
HOOK_PATTERNS = [
    '가장 놀라운 사실을 그대로 첫 줄에 (예: "AI로 찍어낸 영상, 이제 수익 내기 어려워진대요")',
    '변화의 결과를 먼저 (예: "이제 OO는 무료로 할 수 있게 됐어요")',
    '독자에게 직접 영향을 주는 지점부터 (예: "OO 하시는 분들, 이번 주부터 달라져요")',
    '공감가는 상황으로 바로 들어가기 (예: "어제저녁, ~하다가 진짜 답답했거든요")',
    '기존 상식이 바뀐 지점을 짚기 (예: "지금까지 OO였는데, 이제 반대가 됐어요")',
    '가장 실용적인 결론을 먼저 (예: "이것만 알아두면 OO는 안 하셔도 돼요")',
]

# ── 상태 관리 ────────────────────────────────────────────────

def load_posted():
    try:
        with open(POSTED_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        data = {}
    data.setdefault("posted", {})
    data.setdefault("used_titles", [])
    data.setdefault("howto_used", [])
    data.setdefault("cycle_index", 0)
    data.setdefault("prompt_seq", 0)
    data.setdefault("cta_seq", 0)
    data.setdefault("material_check", {})
    data.setdefault("corner_seq", {})
    data.setdefault("news_used", [])
    data.setdefault("last_news_date", "")
    data.setdefault("last_news_kind", "")
    return data


def save_posted(state):
    os.makedirs(os.path.dirname(POSTED_FILE), exist_ok=True)
    state["used_titles"] = state["used_titles"][-100:]
    state["news_used"] = state.get("news_used", [])[-40:]
    keys = sorted(state["posted"].keys())[-60:]
    state["posted"] = {k: state["posted"][k] for k in keys}
    with open(POSTED_FILE, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=2)


def append_posted_log(row):
    """발행할 때마다 data/posted_log.csv에 한 줄 추가한다 (효과 측정용).

    파일이 없으면 헤더와 함께 새로 만든다. open/lead가 아닌 유형(benefit/howto)은
    topic 정도만 채워지고 keyword/cta_id/queue_left는 빈 값으로 남는다.
    """
    os.makedirs(os.path.dirname(POSTED_LOG_FILE), exist_ok=True)
    file_exists = os.path.exists(POSTED_LOG_FILE)
    with open(POSTED_LOG_FILE, "a", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=POSTED_LOG_COLUMNS)
        if not file_exists:
            writer.writeheader()
        writer.writerow({col: row.get(col, "") for col in POSTED_LOG_COLUMNS})


def _read_posted_log_rows():
    if not os.path.exists(POSTED_LOG_FILE):
        return []
    with open(POSTED_LOG_FILE, "r", encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def update_topic_doc(state, now_kst):
    """docs/글감_발행목록.md를 현재 OPEN/LEAD 큐 상태로 다시 써준다.

    노션 DB 조회에 실패해도 발행 자체는 막지 않도록 예외를 삼키고 건너뛴다.
    """
    try:
        pages = notion_api.get_pages()
    except Exception as e:
        print(f"[글감목록] 노션 DB 조회 실패({e}) → 문서 갱신 건너뜀")
        return

    registered_keywords = set()
    lead_keywords = set()
    for p in pages:
        registered_keywords.update(p.get("keywords", []))
        if p.get("public_url"):
            lead_keywords.update(p.get("keywords", []))

    published_keywords = set(state.get("published_keywords", []))
    published_log = [
        row for row in _read_posted_log_rows()
        if row.get("post_type") in ("open", "lead") and row.get("keyword")
    ]

    md = prompt_queue.render_topic_doc(
        PROMPT_BANK, AREAS, lead_keywords, registered_keywords, published_keywords,
        generated_at=now_kst.strftime("%Y-%m-%d %H:%M KST"),
        published_log=published_log,
    )

    os.makedirs(os.path.dirname(TOPIC_DOC_FILE), exist_ok=True)
    with open(TOPIC_DOC_FILE, "w", encoding="utf-8") as f:
        f.write(md)
    print("[글감목록] docs/글감_발행목록.md 갱신 완료")


# ── 마무리 문구 선택 ─────────────────────────────────────────

def _get_has_material(state, date_str):
    """봇 자료 DB에 자료가 있는지 하루 단위로 캐시해서 확인한다."""
    cache = state.get("material_check") or {}
    if cache.get("date") == date_str:
        return cache["has_material"]
    has_material = notion_api.has_any_material()
    state["material_check"] = {"date": date_str, "has_material": has_material}
    return has_material


def pick_closing_line(post_type, has_keyword, keyword, cta_seq, has_material):
    """마무리 문구를 결정한다. 우선순위:
    1) 정확 키워드 매칭 댓글 퍼널 (최우선)
    2) benefit 고정 문구
    3) 신청 만능 유도 / 일반 문구 — cta_seq % 2로 절반씩 순환
       (신청 유도는 자료 DB가 비어있으면 일반 문구로 대체)"""
    if post_type == "prompt" and has_keyword:
        line_type = "정확매칭"
        line = f'댓글에 "{keyword}" 남겨주시면 5개 더 보내드릴게요'
    elif post_type == "benefit":
        line_type = "혜택"
        line = BENEFIT_FOLLOW_LINE
    elif post_type == "briefing":
        line_type = "브리핑"
        line = BRIEFING_FOLLOW_LINE
    else:
        choice = cta_seq % 2
        if choice == 0 and has_material:
            line_type = "신청유도"
            line = APPLY_CTA_LINES[(cta_seq // 2) % len(APPLY_CTA_LINES)]
        else:
            line_type = "일반문구"
            line = GENERIC_FOLLOW_LINES[(cta_seq // 2) % len(GENERIC_FOLLOW_LINES)]

    print(f"[마무리 문구 선택] 유형={line_type} (cta_seq={cta_seq}, 자료 존재={has_material})")
    return line


# ── 시간 판단 ────────────────────────────────────────────────

def current_window(now_kst):
    """지금이 어느 발행 시간대인지 반환 (아니면 None)."""
    h = now_kst.hour
    if h in PRIMARY_HOURS:
        return "primary"
    if h in BACKUP_HOURS:
        return "backup"
    return None


def should_post_now(now_kst, state):
    """오늘 이미 발행했으면 False — 날짜만으로 판단(1순위/2순위 구분 없이 하루 1회)."""
    date_str = now_kst.strftime("%Y-%m-%d")
    if date_str in state["posted"]:
        return False, date_str, "오늘 이미 발행함"
    return True, date_str, "발행 시간대 진입 — 즉시 발행"


def decide_slot(now_kst, state, window):
    """지금 어떤 글을 낼지 정한다. 반환: (slot, state 키, 이유) — 낼 글이 없으면 slot=None.

    아침(1순위, 07~09시) : 기존 파이프라인(혜택/프롬프트/활용법/브리핑). 키는 날짜 그대로.
    저녁(2순위, 18~20시) : 아침 글이 이미 나갔다면 저녁 코너를 낸다. 아침 글을 놓쳤다면
                          예전처럼 아침 파이프라인으로 대신 발행하고 저녁 코너는 그날 쉰다(연달아 두 개 방지).
    """
    date_str = now_kst.strftime("%Y-%m-%d")
    posted = state["posted"]
    if window == "primary":
        if date_str in posted:
            return None, None, "오늘 아침 글은 이미 발행함"
        return "morning", date_str, "아침 시간대 진입 — 즉시 발행"
    if date_str not in posted:
        return "morning", date_str, "아침 글을 놓쳐 저녁 시간대에 대신 발행"
    evening_key = f"{date_str}-evening"
    if evening_key in posted:
        return None, None, "오늘 저녁 글은 이미 발행함"
    return "evening", evening_key, "저녁 코너 발행"


# ── 뉴스 수집 (구글 뉴스 RSS, 무료·키 불필요) ────────────────

def _strip_html(text):
    return re.sub(r"<[^>]+>", " ", text or "").strip()


def fetch_news(query, limit=6, max_age_hours=30):
    """구글 뉴스 RSS에서 (제목 + 기사 요약) 목록을 가져온다.

    max_age_hours 이내 기사만 채택한다. 발행 시각을 알 수 없는 기사(피드에
    published_parsed가 없는 경우)는 최신성을 확인할 방법이 없으므로 제외한다
    — "최신 정보만 사용한다"는 원칙을 여기서부터 지킨다.
    """
    url = (
        "https://news.google.com/rss/search?q="
        + requests.utils.quote(query)
        + "&hl=ko&gl=KR&ceid=KR:ko"
    )
    feed = feedparser.parse(url)
    items = []
    now = datetime.datetime.now(datetime.timezone.utc)
    for e in feed.entries[: limit * 3]:
        raw_title = e.get("title", "")
        outlet_m = re.search(r"\s-\s([^-]+)$", raw_title)
        outlet = outlet_m.group(1).strip() if outlet_m else ""
        title = re.sub(r"\s*-\s*[^-]+$", "", raw_title).strip()  # 끝의 언론사명 제거
        published = e.get("published_parsed")
        if not published:
            continue  # 발행 시각 불명 — 최신성을 검증할 수 없어 제외
        pub_dt = datetime.datetime(*published[:6], tzinfo=datetime.timezone.utc)
        pub_ts = pub_dt.timestamp()
        if (now - pub_dt).total_seconds() > 60 * 60 * max_age_hours:
            continue
        if title:
            summary = _strip_html(e.get("summary", ""))[:200]
            items.append({"title": title, "summary": summary, "published_ts": pub_ts, "source": outlet})
        if len(items) >= limit:
            break
    return items


def _pick_queries(date_str, tag, pool, n):
    """날짜+태그 해시로 오늘 사용할 검색어 조합을 고정 선택 (매일 다르게, 재시도해도 동일)."""
    seed = int(hashlib.sha256(f"{date_str}-{tag}-queries".encode()).hexdigest(), 16)
    pool = list(pool)
    picked = []
    for i in range(min(n, len(pool))):
        idx = (seed >> (i * 8)) % len(pool)
        picked.append(pool.pop(idx))
    return picked


# ── 줄바꿈 후처리 (AI가 지시를 안 지켜도 코드로 보정) ────────

BREAK_MARKS = ("。", ".", "!", "?", ",", "~")


def wrap_lines(text, limit=20):
    """한 줄이 limit자를 넘으면 어절(띄어쓰기) 단위로 자연스럽게 끊어 준다."""
    out_lines = []
    for raw in text.split("\n"):
        line = raw.strip()
        if not line:
            out_lines.append("")
            continue

        words = line.split()
        cur = ""
        for w in words:
            candidate = (cur + " " + w).strip()
            if cur and len(candidate) > limit:
                out_lines.append(cur)
                cur = w
            else:
                cur = candidate
                if cur.endswith(BREAK_MARKS) and len(cur) >= limit * 0.6:
                    out_lines.append(cur)
                    cur = ""
        if cur:
            out_lines.append(cur)

    merged = []
    for l in out_lines:
        if (l and len(l) <= 3 and merged and merged[-1]
                and len(merged[-1]) + len(l) + 1 <= limit + 4):
            merged[-1] = merged[-1] + " " + l
        else:
            merged.append(l)

    result = []
    for l in merged:
        if l == "" and result and result[-1] == "":
            continue
        result.append(l)
    return "\n".join(result).strip()


def trim_paragraphs(text, max_blocks=4):
    """단락이 너무 많으면 핵심만 남긴다."""
    blocks = [b.strip() for b in re.split(r"\n\s*\n", text) if b.strip()]
    if len(blocks) <= max_blocks:
        return "\n\n".join(blocks)
    head = blocks[:2]
    tail = blocks[-(max_blocks - 2):]
    return "\n\n".join(head + tail)


# ── Gemini 호출 (무료 등급) ───────────────────────────────────

def _call_gemini(prompt, max_tokens=420):
    url = GEMINI_URL.format(model=config.GEMINI_MODEL, key=config.GEMINI_API_KEY)
    body = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"temperature": 0.7, "maxOutputTokens": max_tokens},
    }
    r = requests.post(url, json=body, timeout=60)
    if not r.ok:
        raise RuntimeError(
            f"Gemini 호출 실패: {r.status_code} {r.text[:300]}\n"
            f"[점검] 404면 GEMINI_MODEL 값이 현재 유효한 모델명인지, "
            f"429면 무료 한도 초과가 아닌지 확인하세요. (현재 모델: {config.GEMINI_MODEL})"
        )
    data = r.json()
    try:
        text = data["candidates"][0]["content"]["parts"][0]["text"].strip()
    except (KeyError, IndexError):
        raise RuntimeError(f"Gemini 응답 형식 오류: {str(data)[:300]}")
    return text.strip().strip('"').strip()


def strip_ai_tells(text):
    """AI 티가 나는 기계적 버릇을 코드로 한 번 더 지운다 (프롬프트가 놓친 경우 대비).
    - 긴 줄표(—, –)는 쉼표로 바꾼다 (숫자 사이 범위 '10—20'은 물결로)
    - 마크다운 굵은 글씨 표시(**)는 스레드에서 그대로 보이므로 제거한다
    """
    text = re.sub(r"(?<=\d)\s*[—–]\s*(?=\d)", "~", text)
    text = re.sub(r"\s*[—–]\s*", ", ", text)
    text = text.replace("**", "")
    text = re.sub(r",\s*,", ",", text)
    return text


def _finalize(text, max_blocks):
    text = strip_ai_tells(text)
    text = trim_paragraphs(text, max_blocks=max_blocks)
    text = wrap_lines(text, limit=20)
    if len(text) > 495:   # 스레드 500자 제한: 문장 중간이 아니라 문장·단락 끝에서 줄인다
        text = proofread.cut_at_sentence(text, 495)
    return text


# ── 혜택 정보 ('benefit') ──────────────────────────────────────

BENEFIT_QUERIES = [
    "과기정통부 AI 지원 when:2d",
    "정부 AI 무료 지원 when:2d",
    "AI 바우처 신청 when:2d",
    "지자체 AI 교육 무료 when:3d",
    "소상공인 AI 지원사업 when:3d",
    "AI 교육 수강생 모집 when:3d",
    "국민 AI 무료 제공 when:2d",
    "AI 크레딧 지원 when:2d",
]

_FRESH_NEW_WORDS = ("출범", "신설", "새로", "처음", "개시", "오픈", "시작", "확대", "개편")
_FRESH_SCALE_PATTERN = re.compile(r"\d+\s*(?:만\s*원|원|명|개소|건)")
_FRESH_URGENCY_WORDS = ("선착순", "마감", "한정", "조기", "소진")
_FRESH_APPLY_WORDS = ("신청", "접수", "모집", "참여", "이용")
_FRESH_EXCLUDE_WORDS = ("기업 대상", "컨소시엄", "협약", "입찰", "공모전 참가기업")


def freshness_score(item):
    """혜택 소재의 신선도를 0~4점으로 채점."""
    text = f"{item.get('title', '')} {item.get('summary', '')}"
    score = 0
    if any(w in text for w in _FRESH_NEW_WORDS):
        score += 1
    if _FRESH_SCALE_PATTERN.search(text):
        score += 1
    if any(w in text for w in _FRESH_URGENCY_WORDS):
        score += 1
    if any(w in text for w in _FRESH_APPLY_WORDS) and not any(w in text for w in _FRESH_EXCLUDE_WORDS):
        score += 1
    return score


# 신청 방법(전화번호/사이트/기관명/접수처) 실마리가 기사에 있는지 확인
_APPLICATION_HINT_PATTERN = re.compile(
    r"\d{2,4}-\d{3,4}-\d{4}"
    r"|\d{4}-\d{4}"
    r"|https?://\S+"
    r"|\w+\.(?:go\.kr|or\.kr|co\.kr|com|kr)"
    r"|접수처|홈페이지|누리집"
    r"|\w+(?:부|청|처|원|공단|진흥원|센터|시청|도청|군청)"
)


def has_application_hint(source_text):
    return bool(_APPLICATION_HINT_PATTERN.search(source_text))


def pick_benefit_item(date_str, used_titles=()):
    """신선도 3점 이상 + 신청 방법 정보가 있는 혜택 소재 1건을 고른다. 없으면 None.

    used_titles에 있는 기사는 이미 올린 것이라 제외한다(같은 기사가 30시간 안에 다시 잡혀 반복 발행되던 문제 방지).
    """
    queries = _pick_queries(date_str, "benefit", BENEFIT_QUERIES, 4)
    items = []
    for q in queries:
        items += fetch_news(q, 4)

    seen = set(used_titles)
    dedup = []
    for it in items:
        if it["title"] in seen:
            continue
        seen.add(it["title"])
        dedup.append(it)

    scored = [(freshness_score(it), it) for it in dedup]
    scored = [(s, it) for s, it in scored if s >= 3]
    if not scored:
        print(f"[혜택] 신선도 3점 이상 소재 없음(검토 {len(dedup)}건) → 큐로 진행")
        return None

    scored.sort(key=lambda pair: (-pair[0], -(pair[1].get("published_ts") or 0)))
    best_score, best_item = scored[0]
    source_text = f"{best_item['title']} {best_item.get('summary', '')}"
    if not has_application_hint(source_text):
        print(f"[혜택] 신청 방법 정보 없음 — 「{best_item['title']}」 → 큐로 진행")
        return None

    print(f"[혜택] 소재 선정: 「{best_item['title']}」 (신선도 {best_score}점)")
    return best_item


def _gen_benefit_draft(item, extra_prompt=""):
    prompt = f"""당신은 스레드(Threads) 계정 '소담 AI 랩'의 운영자 '소담쌤'입니다.

{PERSONA}

아래는 방금 나온 정부·지자체 AI 지원 관련 기사입니다. 이 기사에 실제로 적힌 내용만 사용해
스레드 게시글 1개를 한국어로 작성하세요. 기사에 없는 숫자·기관명·전화번호·마감일은
절대 지어내지 않습니다.

[기사]
제목: {item['title']}
요약: {item.get('summary', '')}

[오늘의 코너: 혜택 정보]
"놓치면 아까운 정부·지자체 AI 지원 소식을 가장 먼저 전하는 코너"입니다.

[글의 구조 — 반드시 이 순서로]
1) 질문형 도입 한 줄 — 독자 상황을 건드린다 (예: "AI 배우러 학원 알아보셨어요?")
2) 반전 한 줄 — 핵심 혜택을 짧게 (예: "동네에서 공짜로 합니다.")
3) 정체 — 어느 기관의 무슨 사업인지
4) 규모와 내용 — 기사에 있는 숫자만
5) 신청 방법 — 기사에 있는 전화번호·사이트명·문의처를 그대로
6) 팔로우 이유 한 줄 — 예: "이런 지원 놓치지 않게 계속 찾아서 올려요"

[사실성 규칙 — 가장 중요, 절대 위반 금지]
- 기사 제목과 요약에 실제로 적힌 숫자, 금액, 인원, 기관명, 전화번호, 마감일만 옮겨 적습니다
- 기사에 없는 수치나 기관명, 연락처를 추측하거나 지어내지 않습니다
- 신청 방법 정보가 기사에 부분적으로만 있으면 있는 정보(기관명 등)까지만 안내합니다

[어조 규칙]
- 부드럽고 친근한 존댓말, 명령·경고·과장·어그로 금지
- 도입부의 질문 1문장을 제외하면 질문으로 끝내지 않습니다

[분량 규칙 — 반드시 지킬 것]
- 전체 250~400자 (공백 포함). 신청 방법까지 있는 완결된 글이어야 합니다
- 단락은 최대 6개

[가독성 규칙]
- 한 줄은 20자 이내로 끊어서 씁니다
- 단락 사이에는 빈 줄을 넣습니다
- 이모지는 딱 1개만
- 해시태그·링크·인사말 금지
- 게시글 본문만 출력 (설명·따옴표 없이)
{extra_prompt}"""
    text = _call_gemini(prompt)
    return _finalize(text, max_blocks=6)


def write_benefit_post(item, now_kst):
    """혜택 글 초안을 생성하고 환각 검증을 2단으로 통과시킨다. 실패하면 None."""
    source_text = f"{item['title']} {item.get('summary', '')}"

    text = _gen_benefit_draft(item)
    problems = find_fabrications(text, source_text)
    if not problems:
        print("[혜택 검증] 1차 통과")
        return text
    print(f"[혜택 검증] 1차 실패 — 문제: {problems}")

    warn = f"""

[경고 — 직전 시도에서 발견된 문제]
아래 표현은 기사에 근거가 없습니다. 절대 다시 쓰지 마세요: {problems}
숫자, 금액, 인원, 전화번호, 기관명, 마감일은 기사에 글자 그대로 적힌 것만 옮겨 적으세요.
기사에 없으면 아예 언급하지 마세요."""
    text2 = _gen_benefit_draft(item, extra_prompt=warn)
    problems2 = find_fabrications(text2, source_text)
    if not problems2:
        print("[혜택 검증] 2차 통과")
        return text2

    print(f"[혜택 검증] 2차도 실패 — 문제: {problems2} → 혜택 글 포기, 큐로 진행")
    return None


# ── 환각 방어 (혜택 글 전용) ───────────────────────────────────

RISKY_WORDS = ("선착순", "마감 임박", "조기 마감", "한정", "오늘까지", "내일까지", "무상", "전액")

CLAIM_PATTERN = re.compile(
    r"\d[\d,]*\s*(?:만\s*원|원|명|개소|개월|건|퍼센트|%|배)"
    r"|\d+\s*월\s*\d+\s*일"
    r"|\d+\s*일\s*(?:까지|간)"
    r"|\d{2,4}-\d{3,4}-\d{4}"      # 전화번호
    r"|\d{4}-\d{4}"                # 대표번호
)

_ORG_PATTERN = re.compile(r"\w+(?:부|청·처|원|공단|진흥원|센터|시청|도청|군청)")


def _normalize_claim(s):
    return re.sub(r"[\s,]", "", s)


def find_fabrications(text, source_text):
    """기사에 근거 없는 사실 주장을 찾아 목록으로 반환."""
    problems = []
    norm_source = _normalize_claim(source_text)

    for m in CLAIM_PATTERN.finditer(text):
        claim = m.group()
        if _normalize_claim(claim) not in norm_source:
            problems.append(claim)

    for w in RISKY_WORDS:
        if w in text and w not in source_text:
            problems.append(w)

    for m in _ORG_PATTERN.finditer(text):
        org = m.group()
        if org not in source_text:
            problems.append(org)

    return problems


# ── AI 브리핑·정책 카드뉴스 ('briefing') — 주 1회 ─────────────

BRIEFING_QUERIES = [
    # 실제로 써볼 수 있는 AI 신규 출시·기능 업데이트
    "클로드 앤트로픽 출시 when:5d",
    "챗GPT 오픈AI 새 기능 출시 when:5d",
    "제미나이 구글 AI 새 기능 when:5d",
    "AI 서비스 무료 제공 시작 when:5d",
    "AI 요금제 변경 출시 when:5d",
    # 신청·접수할 수 있는 정책·지원
    "AI 바우처 신청 접수 when:5d",
    "AI 교육 무료 수강생 모집 when:5d",
    "소상공인 AI 지원 신청 when:5d",
    "AI 지원사업 공고 접수 when:5d",
    "정부 AI 정책 발표 when:5d",
    "개인정보보호위원회 AI 가이드라인 when:5d",
]


# 브리핑 소재 검증 기준 — "독자가 실제로 써보거나 신청할 수 있는 AI 소식"만 통과시킨다.
# 1) AI 관련 기사여야 한다(도박·게임 같은 엉뚱한 기사가 '변경'이라는 단어만으로 뽑히던 문제 방지)
# 2) 출시·공개·신청·접수 같은 '쓸 수 있는/할 수 있는' 신호가 있어야 한다
_BRIEFING_AI_WORDS = (
    "AI", "인공지능", "챗GPT", "ChatGPT", "클로드", "Claude", "제미나이", "Gemini",
    "오픈AI", "OpenAI", "앤트로픽", "Anthropic", "생성형", "코파일럿", "딥시크",
)
_BRIEFING_USABLE_WORDS = (
    "출시", "공개", "도입", "무료", "베타", "업데이트", "새 기능", "신기능", "요금제", "지원",
    "신청", "접수", "모집", "바우처", "수강", "교육", "시행", "개정", "가이드라인", "발표",
)
_BRIEFING_EXCLUDE_WORDS = (
    "도박", "카지노", "베팅", "토토", "환금성", "주가", "급등", "급락", "목표주가", "증시",
    "코스피", "코스닥", "상장", "인수합병", "소송", "사망", "사고", "성범죄", "선거",
    "연예", "결혼", "이혼", "부고", "여행", "맛집", "분양", "부동산",
)
# 불확실성이 큰 '검토 중' 기사만 있으면 독자에게 쓸모가 없어 점수를 낮춘다
_BRIEFING_VAGUE_WORDS = ("검토", "논의", "전망", "예상", "가능성", "추진 예정")

# 브리핑 소재는 주 1회 발행이라 24~30시간짜리 초단기 뉴스만 보면 소재가 거의 안 잡힌다.
# 대신 정확한 날짜(published_ts)가 있는 기사로만 한정해 "최신 정보"를 최대한 넓게, 그러나
# 검증 가능한 범위 안에서만 확보한다. (benefit 코너는 당일 혜택이라 30시간을 그대로 쓴다)
BRIEFING_MAX_AGE_HOURS = 120


def _briefing_relevance_score(item):
    """독자가 써보거나 신청할 수 있는 AI 소식일수록 높은 점수. AI와 무관하거나 제외어가 있으면 0."""
    text = f"{item.get('title', '')} {item.get('summary', '')}"
    if any(w in text for w in _BRIEFING_EXCLUDE_WORDS):
        return 0
    if not any(w in text for w in _BRIEFING_AI_WORDS):
        return 0
    score = sum(1 for w in _BRIEFING_USABLE_WORDS if w in text)
    score -= sum(1 for w in _BRIEFING_VAGUE_WORDS if w in text)
    return max(score, 0)


def pick_briefing_item(date_str):
    """이번 주 카드뉴스로 쓸 AI 정책·브리핑 소재 1건을 고른다. 마땅한 게 없으면 None.

    검증 절차:
      1) published_ts(정확한 발행 시각)가 확인된 기사만 후보로 삼는다 (fetch_news에서 처리)
      2) 서로 다른 기사가 최소 2건 이상 모여야 한다 — 단독 매체 기사 1건만으로는
         "이번 주 소식"으로 확정하지 않는다 (최소한의 교차 확인)
      3) 실제 정책·서비스 변화를 다룬 기사인지 신호어로 걸러낸다(관련도 0점은 제외)
      4) 관련도 점수 → 최신순으로 정렬해 1건을 고른다
    """
    queries = _pick_queries(date_str, "briefing", BRIEFING_QUERIES, 4)
    items = []
    for q in queries:
        items += fetch_news(q, 4, max_age_hours=BRIEFING_MAX_AGE_HOURS)

    seen = set()
    dedup = []
    for it in items:
        if it["title"] in seen:
            continue
        seen.add(it["title"])
        dedup.append(it)

    if len(dedup) < 2:
        print(f"[브리핑] 교차 확인 가능한 소재 부족(검토 {len(dedup)}건) → howto로 대체")
        return None

    scored = [(_briefing_relevance_score(it), it) for it in dedup]
    scored = [(s, it) for s, it in scored if s >= 1]
    if not scored:
        print("[브리핑] 정책·서비스 변화 신호어가 있는 소재 없음 → howto로 대체")
        return None

    scored.sort(key=lambda pair: (-pair[0], -(pair[1].get("published_ts") or 0)))
    best_score, best = scored[0]
    best = dict(best)
    best["related"] = _related_items(best, [it for _, it in scored[1:]], limit=2)
    print(f"[브리핑] 소재 선정: 「{best['title']}」 (관련도 {best_score}점, 교차확인 {len(dedup)}건, 관련기사 {len(best['related'])}건)")
    return best


def _title_tokens(text):
    return {w for w in re.findall(r"[0-9A-Za-z가-힣]{2,}", text) if w not in ("the", "and")}


def _related_items(best, others, limit=2):
    """같은 소식을 다룬 다른 기사(제목 단어가 2개 이상 겹치는 것)를 골라 근거 자료를 넓힌다."""
    base = _title_tokens(best["title"])
    scored = []
    for it in others:
        overlap = len(base & _title_tokens(it["title"]))
        if overlap >= 2:
            scored.append((overlap, it))
    scored.sort(key=lambda p: -p[0])
    return [it for _, it in scored[:limit]]


BRIEFING_CATEGORIES = ("신규 출시", "신청 가능", "정책 변경", "무료·요금")


def _briefing_source_text(item):
    """사실 검증과 프롬프트에 쓸 근거 자료 전체(대표 기사 + 관련 기사)."""
    parts = [f"{item['title']} {item.get('summary', '')}"]
    for r in item.get("related", []):
        parts.append(f"{r['title']} {r.get('summary', '')}")
    return " ".join(parts)


def _parse_point(raw):
    """'제목 | 설명' 한 줄을 {"title","desc"}로 바꾼다. 형식이 틀리면 None."""
    raw = (raw or "").strip().splitlines()[0].strip() if (raw or "").strip() else ""
    raw = raw.lstrip("-•·0123456789.) ").strip()
    if "|" not in raw:
        return None
    title, desc = [x.strip() for x in raw.split("|", 1)]
    if not title or not desc:
        return None
    return {"title": title, "desc": desc}   # 글자 수로 자르지 않는다(문장 중간 잘림 방지). 길이는 카드 검사에서 본다


def _gen_briefing_draft(item, extra_prompt=""):
    """브리핑 초안을 만든다. 반환: (card_dict, 본문 텍스트). 형식이 깨지면 (None, None)."""
    related_lines = "\n".join(
        f"- {r['title']} {r.get('summary', '')}" for r in item.get("related", [])
    ) or "(없음)"
    prompt = f"""당신은 스레드(Threads) 계정 '소담 AI 랩'의 운영자 '소담쌤'입니다.

{PERSONA}

아래는 이번 주 나온 AI 소식 기사입니다. 기사에 실제로 적힌 내용만 사용해
"읽는 순간 뭐가 달라졌고, 내가 뭘 해보면 되는지" 한눈에 보이는 카드뉴스 문구와
함께 올릴 스레드 게시글을 한국어로 작성하세요.
기사에 없는 숫자·기관명·시행일·가격은 절대 지어내지 않습니다.

[대표 기사]
제목: {item['title']}
요약: {item.get('summary', '')}

[같은 소식을 다룬 다른 기사]
{related_lines}

[출력 형식 — 반드시 아래 마커를 정확히 그대로 사용]
[분류]
(다음 중 하나만: {" / ".join(BRIEFING_CATEGORIES)})
[카드제목]
(카드 맨 위 큰 글씨. 28자 이내. 독자가 궁금해하는 "무료예요? 얼마예요? 어떻게 쓰나요? 어디서 신청하나요?"에 바로 답이 되게 쓰기. 예: "제미나이, 이제 무료로 더 많이 쓸 수 있어요")
[포인트1]
(핵심 제목 | 쉬운 설명)
[포인트2]
(핵심 제목 | 쉬운 설명)
[포인트3]
(핵심 제목 | 쉬운 설명)
[행동라벨]
(다음 중 하나만: 바로 해보기 / 신청 방법 / 확인할 곳)
[행동]
(독자가 오늘 할 수 있는 구체적인 한 가지. 50자 이내)
[본문]
(스레드 게시글 본문)

[카드 작성 규칙]
- 포인트는 세 개, 각각 '핵심 제목 | 쉬운 설명' 형식(세로선 | 한 개). 제목 16자 이내, 설명 26자 이내
- 포인트 세 개는 서로 다른 내용: ① 무엇이 나왔나/바뀌었나 ② 누가·어디서 쓸 수 있나(대상·요금제·조건) ③ 알아둘 점이나 한계
- 기사에 구독료(월 요금·할인·인상), 사용 한도(횟수·시간 제한·초기화), 새 모델 이름이 있으면 그 정보를 포인트에 꼭 넣는다.
  독자(40~50대)가 "내 요금제에서 뭐가 달라지나"를 바로 알 수 있어야 한다
- 모든 문구는 맞춤법·띄어쓰기를 지키고, 문장을 중간에 끊거나 말줄임(…)으로 끝내지 않는다
- 기사에 해당 정보가 없으면 지어내지 말고 "제공 범위는 계정·국가에 따라 달라요"처럼 일반적인 안내로 쓴다
- [분류]가 '신청 가능'이면 [행동라벨]은 '신청 방법' 또는 '확인할 곳'. 접수 기간·대상·금액은 기사에 적힌 것만 쓰고,
  없으면 [행동]에 "공식 공고문에서 접수 기간과 대상을 꼭 확인하세요"라고 쓴다
- [분류]가 '신규 출시'나 '무료·요금'이면 [행동라벨]은 '바로 해보기'. [행동]은 AI에게 실제로 부탁해볼 문장 예시를 따옴표로 담는다
- 어려운 영어·전문용어 대신 쉬운 말. 제품명(예: Claude, ChatGPT)은 그대로 둔다

[본문 구조 — 반드시 이 순서로]
1) 가장 중요한 변화 한 줄(첫 줄에서 바로 결과를 말하기)
2) 무엇이 달라지는지 — 기사에 있는 사실만 두세 줄
3) 나(독자)에게 어떤 의미인지, 오늘 해볼 한 가지
4) 마무리 한 줄 — 정확히 이 문장으로: "{BRIEFING_FOLLOW_LINE}"

[사실성 규칙 — 가장 중요, 절대 위반 금지]
- 기사 제목과 요약에 실제로 적힌 숫자, 기관명, 날짜, 가격만 옮겨 적습니다
- 기사가 "~할 예정", "~검토 중"처럼 확정되지 않은 톤이면 글도 그 불확실성을 살려 씁니다
- 시행일·접수기간은 기사에 명시된 경우에만 언급합니다

[어조 규칙]
- 부드럽고 친근한 존댓말, 명령·경고·과장·어그로 금지, 질문으로 끝내지 않기
- [본문]은 250~400자(공백 포함), 한 줄 20자 이내, 단락 사이 빈 줄, 이모지 1개, 해시태그·링크·인사말 금지
{extra_prompt}"""
    raw = _call_gemini(prompt, max_tokens=1400)
    parts = _split_markers(raw, ("분류", "카드제목", "포인트1", "포인트2", "포인트3", "행동라벨", "행동", "본문"))

    points = [pt for pt in (_parse_point(parts[k]) for k in ("포인트1", "포인트2", "포인트3")) if pt]
    body = parts["본문"].strip()
    headline = parts["카드제목"].strip().splitlines()[0].strip() if parts["카드제목"].strip() else ""
    if len(points) < 2 or not body or not headline:
        print(f"[브리핑] 초안 형식 불량(포인트 {len(points)}개, 제목 {'있음' if headline else '없음'}, 본문 {'있음' if body else '없음'})")
        return None, None

    category = parts["분류"].strip().splitlines()[0].strip() if parts["분류"].strip() else ""
    if category not in BRIEFING_CATEGORIES:
        category = "AI 소식"
    label = parts["행동라벨"].strip().splitlines()[0].strip() if parts["행동라벨"].strip() else ""
    if label not in ("바로 해보기", "신청 방법", "확인할 곳"):
        label = "바로 해보기"

    card = {
        "category": category,
        "headline": headline,
        "points": points,
        "action_label": label,
        "action": parts["행동"].strip().splitlines()[0].strip() if parts["행동"].strip() else "",
    }
    return card, _finalize(body, max_blocks=6)


def _proofread_card(card):
    """카드 글자(제목·포인트·행동)의 맞춤법·띄어쓰기·오타를 Gemini로 한 번 교정한다.
    숫자가 바뀌거나 길이가 크게 달라진 교정은 버리고 원문을 쓴다."""
    fields = [card.get("headline", ""), card.get("action", "")]
    for p in card.get("points", []):
        fields += [p.get("title", ""), p.get("desc", "")]
    fixed = proofread.proofread_fields(fields, lambda pr: _call_gemini(pr, max_tokens=800))
    out = dict(card)
    out["headline"], out["action"] = fixed[0], fixed[1]
    out["points"] = [{"title": fixed[2 + i * 2], "desc": fixed[3 + i * 2]} for i in range(len(card.get("points", [])))]
    changed = [f"{a} → {b}" for a, b in zip(fields, fixed) if a != b]
    if changed:
        print(f"[교정] 카드 문구 {len(changed)}곳 고침: {changed}")
    return out


def _card_text(card):
    chunks = [card.get("headline", ""), card.get("action", "")]
    for p in card.get("points", []):
        chunks += [p.get("title", ""), p.get("desc", "")]
    return " ".join(chunks)


def run_briefing(date_str, now_kst, state=None, hot_only=False):
    """브리핑 소재 선정 → 카드 이미지 생성·공개 → 발행용 데이터 구성까지 한 번에 처리한다.

    성공하면 {"text", "image_url", "topic"} 딕셔너리, 이번 주 소재가 없으면 None.
    (호출부에서 None이면 howto로 대체한다.)
    """
    briefing_item = None
    if state is not None:
        briefing_item = hotnews.pick_hot_item(used_titles=state.get("news_used", []),
                                              prefer_kind=hotnews.opposite(state.get("last_news_kind")))
        if briefing_item:
            briefing_draft = write_briefing_post(briefing_item, now_kst)
            if briefing_draft:
                return _finish_briefing(briefing_item, briefing_draft, date_str)
            print("[핫뉴스] 글 검증을 통과하지 못해 포기합니다")
        if hot_only:
            return None
    briefing_item = pick_briefing_item(date_str)
    if not briefing_item:
        return None
    briefing_draft = write_briefing_post(briefing_item, now_kst)
    if not briefing_draft:
        return None
    return _finish_briefing(briefing_item, briefing_draft, date_str)


def _finish_briefing(briefing_item, briefing_draft, date_str):
    """검증을 통과한 초안에 날짜·출처를 붙이고 카드 이미지를 만들어 공개한다."""

    card, briefing_text = briefing_draft

    # 기사 발행일은 코드에서 직접 계산해 붙인다(Gemini가 날짜를 잘못 말할 위험 원천 차단).
    pub_ts = briefing_item.get("published_ts")
    if pub_ts:
        pub_dt_kst = datetime.datetime.fromtimestamp(pub_ts, tz=KST)
        card["date"] = f"{pub_dt_kst.month}월 {pub_dt_kst.day}일"
        pub_date = card["date"]
        briefing_text = proofread.cut_at_sentence(briefing_text, 495, tail=f"※ {pub_date} 기사 기준 소식이에요")
    if briefing_item.get("source"):
        suffix = f" ({pub_dt_kst.month}/{pub_dt_kst.day})" if pub_ts else ""
        card["source"] = f"{briefing_item['source']}{suffix}"

    local_path = os.path.join(_card_dir(), f"briefing_{date_str}.png")
    card_news.generate_news_card(card, local_path)
    png_url, jpg_url = _publish_card_files([local_path, card_news.save_jpeg_copy(local_path)])
    return {"text": briefing_text, "image_url": png_url, "ig_image_url": jpg_url,
            "topic": briefing_item["title"], "kind": briefing_item.get("kind"), "tags": briefing_item.get("tags")}


def write_briefing_post(item, now_kst):
    """브리핑 초안(카드 데이터 + 본문)을 만들고 환각 검증을 2단으로 통과시킨다.

    카드에 들어가는 글자와 본문 모두 근거 자료(대표 기사 + 관련 기사)와 대조한다.
    실패하면 None (호출부에서 howto로 대체).
    """
    source_text = _briefing_source_text(item)

    problems = []
    for attempt in (1, 2, 3):
        extra = ""
        if attempt >= 2:
            extra = f"""

[경고 — 직전 시도에서 발견된 문제]
아래는 직전 글의 문제입니다(근거 없는 표현, 형식 오류, 카드 칸을 넘는 긴 문구, 잘린 문장 등). 모두 고쳐서 다시 쓰세요: {problems}
카드 칸을 넘는다는 지적이 있으면 그 문구를 뜻은 살리고 더 짧게 쓰세요. 말줄임(…)으로 끝내지 마세요.
숫자, 기관명, 날짜, 가격은 기사에 글자 그대로 적힌 것만 옮겨 적으세요. 기사에 없으면 언급하지 마세요."""
        card, text = _gen_briefing_draft(item, extra_prompt=extra)
        if not card:
            problems = ["출력 형식(마커·포인트 '제목 | 설명')을 정확히 지킬 것"]
            continue
        card = _proofread_card(card)
        problems = find_fabrications(text + " " + _card_text(card), source_text)
        problems += proofread.card_text_issues(card)
        problems += proofread.find_text_issues(text, "본문")
        problems += card_news.news_card_problems(card)
        if not problems:
            print(f"[브리핑 검증] {attempt}차 통과")
            return card, text
        print(f"[브리핑 검증] {attempt}차 실패 — 문제: {problems}")

    print(f"[브리핑 검증] 3차도 실패 — 문제: {problems} → 브리핑 포기, howto로 대체")
    return None


def _dry_run():
    """DRY_RUN=yes면 글·카드를 만들어 previews/에만 저장하고, 발행·상태 기록은 하지 않는다."""
    return os.environ.get("DRY_RUN", "").strip().lower() in ("1", "y", "yes", "true")


def _card_dir():
    """카드 이미지 저장 폴더. 미리보기 모드에서는 공개 폴더(cards/)를 건드리지 않는다."""
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), "previews" if _dry_run() else "cards")


def _publish_card_files(local_paths):
    """카드 이미지(여러 장 가능)를 저장소에 한 번에 커밋·푸시해 raw.githubusercontent.com URL 목록으로 공개한다.

    Threads가 image_url을 가져오는 시점(컨테이너 생성)보다 먼저 GitHub에 반영되어
    있어야 하므로, Threads 발행 API를 부르기 전에 이 함수로 push까지 끝낸다.
    미리보기 모드에서는 아무것도 올리지 않고 저장 경로만 돌려준다.
    """
    repo_dir = os.path.dirname(os.path.abspath(__file__))
    rel_paths = [os.path.relpath(p, repo_dir).replace(os.sep, "/") for p in local_paths]
    if _dry_run():
        return rel_paths
    if card_host.enabled():      # 그림 전용 공개 저장소(소담봇 저장소는 비공개로 둘 수 있다)
        return card_host.publish(local_paths, repo_dir)
    branch = os.environ.get("GITHUB_REF_NAME", "main")

    def run(*args, check=True):
        return subprocess.run(args, cwd=repo_dir, check=check,
                               capture_output=True, text=True)

    run("git", "config", "user.name", "auto-post-bot")
    run("git", "config", "user.email", "bot@users.noreply.github.com")
    run("git", "add", *rel_paths)
    staged = run("git", "diff", "--cached", "--quiet", check=False)
    if staged.returncode == 0:
        raise RuntimeError(f"카드 이미지({rel_paths})에 커밋할 변경 사항이 없습니다")
    run("git", "commit", "-m", "봇: 카드뉴스 이미지 추가")
    run("git", "pull", "--rebase", "origin", branch, check=False)
    run("git", "push", "origin", branch)

    owner_repo = os.environ.get("GITHUB_REPOSITORY", "sodamsam/sodam-bot")
    urls = [f"https://raw.githubusercontent.com/{owner_repo}/{branch}/{rp}" for rp in rel_paths]
    print(f"[카드] 이미지 {len(urls)}장 공개 완료 → {urls[0]}")
    time.sleep(8)  # raw.githubusercontent.com CDN 반영 대기
    return urls


def _publish_card_image(local_path):
    """카드 이미지 한 장을 공개하고 URL을 돌려준다."""
    return _publish_card_files([local_path])[0]


# ── 프롬프트 나눔 ('prompt') — 봇의 주력 ─────────────────────

PROMPT_BANK = {
    "office": [
        ("회의록 정리하기", "회의"),
        ("받은 메일에 답장 쓰기", "메일"),
        ("엑셀 수식 만들기", "엑셀"),
        ("긴 보고서 핵심만 뽑기", "요약"),
        ("발표자료 목차 잡기", "발표"),
        ("주간 업무보고 쓰기", "주보"),
        ("자료 비교표 만들기", "비교"),
        ("하루 할 일 우선순위 정하기", "할일"),
        ("외국어 메일 번역하고 답장하기", "번역"),
        ("면접 예상질문 뽑기", "면접"),
        ("업무 인수인계서 쓰기", "인수"),
        ("자기소개서 다듬기", "자소서"),
        ("업무 매뉴얼 초안 쓰기", "매뉴얼"),
    ],
    "biz": [
        ("상세페이지 문구 쓰기", "상세"),
        ("고객 리뷰에 답글 달기", "리뷰"),
        ("클레임 응대 문구 만들기", "클레임"),
        ("SNS 홍보 문구 쓰기", "홍보"),
        ("가격 인상 안내문 쓰기", "인상"),
        ("블로그 포스팅 초안 쓰기", "블로그"),
        ("단골 감사 메시지 쓰기", "단골"),
        ("직원 공지문 쓰기", "공지"),
        ("매출 메모 정리하기", "매출"),
        ("경쟁사와 비교해 정리하기", "경쟁"),
        ("사업계획서 개요 잡기", "사업"),
        ("지원사업 신청서 초안 쓰기", "신청"),
    ],
    "life": [
        ("일주일 식단 짜기", "식단"),
        ("아이 숙제 봐주기", "숙제"),
        ("어려운 공문서 쉬운 말로 풀기", "공문"),
        ("여행 일정 짜기", "여행"),
        ("병원 가기 전 질문 정리하기", "병원"),
        ("가계부 항목 정리하기", "가계부"),
        ("중고거래 판매글 쓰기", "중고"),
        ("경조사 문구 쓰기", "경조사"),
        ("선물 고르기", "선물"),
        ("집안일 계획 세우기", "집안일"),
        ("계약서에서 확인할 점 찾기", "계약"),
        ("부모님께 쉽게 설명하기", "설명"),
        ("이사 준비 체크리스트 만들기", "이사"),
        ("자녀와 대화 주제 찾기", "대화"),
        ("반려동물 돌봄 메모 정리하기", "반려"),
        ("산책·스트레칭 습관 계획 세우기", "습관"),
    ],
}
AREAS = ["office", "biz", "life"]

# 요일별 아침 발행 타입 — 월요일=0 ... 일요일=6 (파이썬 datetime.weekday() 기준)
# OPEN(주 4일: 월화목금) = 프롬프트 전문 공개, LEAD(주 3일: 수토일) = 맛보기+신청 유도
# 소담쌤이 나중에 요일 배분을 바꾸고 싶으면 이 딕셔너리만 고치면 된다.
WEEKDAY_TYPE_MAP = {
    0: "open",   # 월
    1: "open",   # 화
    2: "lead",   # 수
    3: "open",   # 목
    4: "open",   # 금
    5: "lead",   # 토
    6: "lead",   # 일
}
_WEEKDAY_NAMES_KO = ["월", "화", "수", "목", "금", "토", "일"]

# LEAD(맛보기+신청 유도)는 "댓글에 키워드 남기면 노션 자료 보내드려요"를 실제로 지킬 수
# 있어야 성립한다. 지금은 노션에 새 소재를 채울 여력이 없는 상태라 꺼둔다 — 이 값만
# True로 되돌리면 WEEKDAY_TYPE_MAP 배분이 그대로 다시 살아난다. 꺼져 있는 동안은
# LEAD로 분류돼 있던 글감도 전부 OPEN(프롬프트 전문 공개)으로 나간다.
LEAD_ENABLED = False


def _active_lead_keywords():
    """LEAD_ENABLED가 꺼져 있으면 빈 집합을 돌려줘 모든 글감이 OPEN 큐로 합쳐지게 한다."""
    if not LEAD_ENABLED:
        return set()
    return notion_api.get_lead_ready_keywords()


def determine_prompt_type(now_kst):
    """오늘 아침 발행이 OPEN인지 LEAD인지 정한다.

    POST_TYPE 환경변수가 open/lead로 지정돼 있으면 요일과 무관하게 그 값을 강제로 쓴다
    (테스트용). 지정이 없으면 KST 기준 오늘 요일로 WEEKDAY_TYPE_MAP을 따른다.
    LEAD_ENABLED가 꺼져 있으면 LEAD로 나온 요일도 write_queued_prompt_post()의
    "LEAD 큐 비어있음 → OPEN 대체" 로직에 의해 자동으로 OPEN이 된다.
    """
    forced = os.environ.get("POST_TYPE", "").strip().lower()
    if forced in ("open", "lead"):
        print(f"[타입 강제 지정] POST_TYPE={forced}")
        return forced
    weekday = now_kst.weekday()
    post_type = WEEKDAY_TYPE_MAP[weekday]
    print(f"[타입 결정] {_WEEKDAY_NAMES_KO[weekday]}요일 → {post_type.upper()} 타입")
    return post_type


_PROMPT_QUALITY_RULES = """[프롬프트 품질 규칙 — 반드시 지킬 것]
- 각 프롬프트는 6줄 이내, 그대로 복사해 쓸 수 있는 완성형 문장으로 작성
- 사용자가 바꿔 넣을 자리는 반드시 [여기에 회의 내용 붙여넣기]처럼 대괄호로 표시
- 출력 형식을 반드시 지정 (표로/3줄로/번호를 붙여서/글자 수 제한/말투 등). 빠지면 결과가 매번 달라집니다
- "잘 써줘", "좋게 만들어줘" 같은 막연한 지시 금지
- 전문용어 금지. 컴퓨터를 잘 모르는 사람도 읽을 수 있는 말로
- 각 프롬프트 마지막 줄에 "없는 내용은 지어내지 마" 류의 제약을 넣을 것"""


def _split_markers(raw, markers):
    """raw 텍스트를 [마커] 단위로 분리."""
    pattern = re.compile(r"\[(" + "|".join(re.escape(m) for m in markers) + r")\]")
    parts = {m: "" for m in markers}
    matches = list(pattern.finditer(raw))
    for i, m in enumerate(matches):
        key = m.group(1)
        start = m.end()
        end = matches[i + 1].start() if i + 1 < len(matches) else len(raw)
        parts[key] = raw[start:end].strip()
    return parts


def _gen_prompt_bundle(topic, closing_line):
    prompt = f"""당신은 스레드(Threads) 계정 '소담 AI 랩'의 운영자 '소담쌤'입니다.

{PERSONA}

오늘의 프롬프트 나눔 주제: "{topic}"

이 주제를 시간 순서로 쪼개 실전 프롬프트 3개를 만드세요.
(예: 재료 정리 → 본작업 → 다듬기·확장·점검처럼, 같은 작업을 단계별로 쪼갠 것입니다.
서로 다른 5개를 모으는 것이 아니라, 하나의 상황을 시간순으로 쪼갭니다.)

{_PROMPT_QUALITY_RULES}

[게시글 본문 — [본문] 마커 뒤에 이 구조로 작성]
1줄) 상황 — 독자가 겪는 불편함 한 줄
2줄) 해결 — 이 프롬프트로 뭐가 되는지
3~4줄) 프롬프트 1번 본문 — 위 품질 규칙을 지킨 완성형 프롬프트
1줄) 마무리 — 정확히 이 문장을 그대로 쓰세요: "{closing_line}"

[분량 규칙]
- [본문] 전체 200~300자 (공백 포함)
- 질문으로 끝내지 않습니다
- 첫 줄은 25자 이내, 배경 설명으로 시작하지 않습니다
- 부드러운 존댓말, 명령·경고·과장 금지
- 이모지는 [본문]에 딱 1개만
- 해시태그·링크·인사말 금지

[출력 형식 — 반드시 아래 마커를 정확히 그대로 사용]
[본문]
(위 구조를 따른 게시글 본문)
[댓글2]
(2번 프롬프트 — 완성형, 대괄호 자리표시, 출력형식 지정, 6줄 이내)
[댓글3]
(3번 프롬프트 — 완성형, 대괄호 자리표시, 출력형식 지정, 6줄 이내)

마커 외의 다른 설명·따옴표는 출력하지 마세요."""
    return _call_gemini(prompt)


# v2.3부터 아침 발행은 write_queued_prompt_post()(OPEN/LEAD 큐)로 대체됨.
# main()에서는 더 이상 호출하지 않지만, 롤백 대비로 함수와 테스트를 그대로 남겨둔다.
def write_prompt_post(state, now_kst):
    """프롬프트 나눔 글을 작성한다. (본문, 댓글로 이어붙일 프롬프트 목록, 키워드 매칭 여부) 반환."""
    seq = state.get("prompt_seq", 0)
    area = AREAS[seq % 3]
    bank = PROMPT_BANK[area]
    idx = (seq // 3) % len(bank)
    topic, keyword = bank[idx]

    has_kw = notion_api.has_keyword(keyword)

    date_str = now_kst.strftime("%Y-%m-%d")
    has_material = _get_has_material(state, date_str)
    cta_seq = state.get("cta_seq", 0)
    closing_line = pick_closing_line("prompt", has_kw, keyword, cta_seq, has_material)
    print(f"[마무리 문구] {closing_line}")

    raw = _gen_prompt_bundle(topic, closing_line)
    parts = _split_markers(raw, ("본문", "댓글2", "댓글3"))

    body = parts["본문"] or raw
    text = _finalize(body, max_blocks=4)

    extra_comments = []
    for k in ("댓글2", "댓글3"):
        c = parts.get(k, "").strip()
        if c:
            extra_comments.append(_finalize(c, max_blocks=2))

    print(f"[프롬프트] 영역={area} 주제={topic} 키워드매칭={has_kw}")
    return text, extra_comments, has_kw


# ── 아침 발행: OPEN/LEAD 글감 큐 ('open' / 'lead') ─────────────

_last_open_card = {}   # 가장 최근에 만든 OPEN 글의 카드 재료 (_gen_open_post가 채운다)


def _gen_open_post(topic, closing_line):
    """OPEN 글(프롬프트 전문 공개)의 재료(후킹/프롬프트 전문/예시)를 Gemini로 생성한다."""
    prompt = f"""당신은 스레드(Threads) 계정 '소담 AI 랩'의 운영자 '소담쌤'입니다.

{PERSONA}

오늘의 프롬프트 나눔 주제: "{topic}"

{_PROMPT_QUALITY_RULES}

[출력 형식 — 반드시 아래 마커를 정확히 그대로 사용]
[후킹]
(이 프롬프트가 필요한 문제 상황을 짚는 한 줄. 25자 이내, 배경 설명 없이 바로)
[프롬프트]
(위 품질 규칙을 지킨, 그대로 복사해 쓸 수 있는 완성형 프롬프트 본문)
[예시]
(이 프롬프트를 쓰면 실제로 어떤 결과가 나오는지 2~3줄 예시. 과장 없이 담백하게)

[어조 규칙]
- 부드러운 존댓말, 명령·경고·과장 금지
- 질문으로 끝내지 않습니다

마커 외의 다른 설명·따옴표는 출력하지 마세요."""
    raw = _call_gemini(prompt)
    parts = _split_markers(raw, ("후킹", "프롬프트", "예시"))

    hook = parts["후킹"].strip() or topic
    prompt_body = parts["프롬프트"].strip() or raw
    example = parts["예시"].strip() or "(예시 생략)"
    # 인스타용 카드(4장)를 만들 재료. 글과 같은 문장을 그대로 쓴다(새로 지어내지 않는다).
    _last_open_card.clear()
    _last_open_card.update({
        "series": "무료 프롬프트 나눔", "headline": topic, "situation": hook,
        "prompt": prompt_body, "example": example,
        "tip": "[ ] 안의 내용만 내 상황에 맞게 바꿔 쓰세요. 결과가 아쉬우면 \"더 짧게\", \"표로 정리해서\"처럼 한 번 더 부탁해 보세요.",
    })

    text = (
        f"{hook}\n\n"
        "이거 그대로 복사해서 쓰세요 👇\n\n"
        "━━━━━━━━━━\n"
        f"{prompt_body}\n"
        "━━━━━━━━━━\n\n"
        "이렇게 나와요:\n"
        f"{example}\n\n"
        f"{closing_line}"
    )
    return _finalize(text, max_blocks=6)


def _gen_lead_post(topic, closing_line):
    """LEAD 글(맛보기+신청 유도)의 재료(후킹/필요한 이유/맛보기)를 Gemini로 생성한다."""
    prompt = f"""당신은 스레드(Threads) 계정 '소담 AI 랩'의 운영자 '소담쌤'입니다.

{PERSONA}

오늘의 프롬프트 나눔 주제: "{topic}"

이 주제로 "맛보기" 글을 씁니다. 전체 프롬프트를 다 공개하지 않고, 필요성과
핵심 일부만 보여줘서 "전체본을 받고 싶다"는 마음이 들게 씁니다.

[출력 형식 — 반드시 아래 마커를 정확히 그대로 사용]
[후킹]
(독자 상황을 짚는 한 줄. 25자 이내)
[이유]
(이 프롬프트/자료가 왜 필요한지 2~3줄)
[맛보기]
(핵심 내용의 아주 일부만 3줄. 전문을 주지 않고 일부러 궁금하게 남깁니다)

[어조 규칙]
- 부드러운 존댓말, 명령·경고·과장 금지
- 질문으로 끝내지 않습니다
- 전문용어 금지, 컴퓨터를 잘 모르는 사람도 읽을 수 있는 말로

마커 외의 다른 설명·따옴표는 출력하지 마세요."""
    raw = _call_gemini(prompt)
    parts = _split_markers(raw, ("후킹", "이유", "맛보기"))

    hook = parts["후킹"].strip() or topic
    reason = parts["이유"].strip()
    teaser = parts["맛보기"].strip()

    text = f"{hook}\n\n{reason}\n\n{teaser}\n\n{closing_line}"
    return _finalize(text, max_blocks=6)


def write_queued_prompt_post(state, now_kst, forced_type=None):
    """OPEN/LEAD 큐에서 오늘 쓸 글감을 뽑아 글을 작성한다.

    LEAD 요일인데 LEAD 큐가 비어 있으면 OPEN으로 자동 대체하고 경고 로그를 남긴다.
    반환: {"text", "post_type", "topic", "keyword", "cta_idx", "queue_left", "card"}
    """
    prompt_queue.migrate_legacy_published_keywords(state, PROMPT_BANK, AREAS)

    post_type = forced_type or determine_prompt_type(now_kst)

    lead_keywords = _active_lead_keywords()
    published = set(state.get("published_keywords", []))
    queues = prompt_queue.build_queues(PROMPT_BANK, AREAS, lead_keywords, published)

    if post_type == "lead" and not queues["lead_remaining"]:
        print("[경고] LEAD 큐가 비어 OPEN으로 대체 발행합니다. Notion 자료 추가 필요")
        post_type = "open"

    seq_key = f"{post_type}_seq"
    seq = state.get(seq_key, 0)

    if post_type == "lead":
        item, left, _wrapped = prompt_queue.pick_from_queue(
            queues["lead_all"], queues["lead_remaining"], seq, "LEAD")
    else:
        item, left, _wrapped = prompt_queue.pick_from_queue(
            queues["open_all"], queues["open_remaining"], seq, "OPEN")

    if item is None:
        raise RuntimeError(f"[{post_type.upper()} 큐] 글감이 하나도 없습니다. PROMPT_BANK 구성을 확인하세요")

    if post_type == "lead" and left <= 3:
        print(f"[알림] LEAD 큐 잔여 {left}개. Notion 자료를 보충하세요")

    weekday_name = _WEEKDAY_NAMES_KO[now_kst.weekday()]
    print(f"[아침발행] {weekday_name}요일 → {post_type.upper()} 타입 / "
          f"글감: {item['topic']} / {post_type.upper()} 큐 잔여 {left}개")

    closing_line, cta_idx = cta.pick_cta(post_type, keyword=item["keyword"])

    card = None
    if post_type == "open":
        _last_open_card.clear()
        text = _gen_open_post(item["topic"], closing_line)
        card = dict(_last_open_card) or None
    else:
        text = _gen_lead_post(item["topic"], closing_line)

    state[seq_key] = seq + 1
    published.add(item["keyword"])
    state["published_keywords"] = sorted(published)

    return {
        "text": text,
        "post_type": post_type,
        "topic": item["topic"],
        "keyword": item["keyword"],
        "cta_idx": cta_idx,
        "queue_left": left,
        "card": card,          # OPEN 글만: 인스타용 카드 4장을 만들 재료 (없으면 None)
    }


# ── 업무 활용법 ('howto') ─────────────────────────────────────

def _upcoming_open_lead_counts(now_kst, days=7):
    """내일부터 `days`일 동안 OPEN/LEAD 요일이 각각 며칠 있는지 센다.

    7일 창에는 모든 요일이 정확히 한 번씩 들어가므로, WEEKDAY_TYPE_MAP 배분이
    바뀌지 않는 한 결과는 항상 고정(LEAD 3일/OPEN 4일)이다. POST_CYCLE에서
    그중 일부가 howto로 빠질 수 있다는 점은 고려하지 않아 다소 넉넉하게(안전하게)
    예약하게 된다.
    """
    counts = {"open": 0, "lead": 0}
    for i in range(1, days + 1):
        weekday = (now_kst + datetime.timedelta(days=i)).weekday()
        counts[WEEKDAY_TYPE_MAP[weekday]] += 1
    return counts


def _pick_howto_candidate(state, now_kst, all_topics):
    """howto 후보를 published_keywords / howto_used / 앞으로 7일 안에 OPEN·LEAD로
    나갈 큐 잔여 키워드와 안 겹치게 좁혀서 고른다.

    후보가 하나도 안 남으면 howto_used만 초기화하고 다시 좁힌다(published_keywords와
    7일 예약분은 계속 제외). 그래도 없으면 크래시를 막기 위해 전체 목록에서 고른다.
    """
    published = set(state.get("published_keywords", []))

    lead_keywords = _active_lead_keywords()
    queues = prompt_queue.build_queues(PROMPT_BANK, AREAS, lead_keywords, published)

    counts = _upcoming_open_lead_counts(now_kst)
    reserved = {t["keyword"] for t in queues["lead_remaining"][: counts["lead"]]} | \
        {t["keyword"] for t in queues["open_remaining"][: counts["open"]]}

    howto_used = set(state.get("howto_used", []))
    candidates = [
        t for t in all_topics
        if t[1] not in published and t[1] not in howto_used and t[1] not in reserved
    ]

    if not candidates:
        print("[알림] howto 후보가 소진되어 howto_used를 초기화하고 다시 고릅니다")
        state["howto_used"] = []
        candidates = [
            t for t in all_topics
            if t[1] not in published and t[1] not in reserved
        ]

    if not candidates:
        print("[경고] howto 후보가 하나도 없어 제외 규칙 없이 전체 글감에서 고릅니다")
        candidates = all_topics

    return candidates


def write_howto_post(state, now_kst):
    date_str = now_kst.strftime("%Y-%m-%d")
    all_topics = [t for area in AREAS for t in PROMPT_BANK[area]]
    candidates = _pick_howto_candidate(state, now_kst, all_topics)

    seed = int(hashlib.sha256(f"{date_str}-howto".encode()).hexdigest(), 16)
    topic, keyword = candidates[seed % len(candidates)]

    hook_seed = int(hashlib.sha256(f"{date_str}-howto-hook".encode()).hexdigest(), 16)
    hook = HOOK_PATTERNS[hook_seed % len(HOOK_PATTERNS)]

    has_material = _get_has_material(state, date_str)
    cta_seq = state.get("cta_seq", 0)
    closing_line = pick_closing_line("howto", False, None, cta_seq, has_material)
    print(f"[마무리 문구] {closing_line}")

    prompt = f"""당신은 스레드(Threads) 계정 '소담 AI 랩'의 운영자 '소담쌤'입니다.

{PERSONA}

오늘의 업무 활용법 주제: "{topic}"

[글의 구조 — 반드시 이 4단으로]
1단락) 이런 상황 있으시죠 — 공감 가는 장면
2단락) 이렇게 해보세요 — AI로 해결하는 방법. 어느 서비스에 뭐라고 입력하는지까지 구체적으로
3단락) 이렇게 하면 — 얻는 결과나 절약되는 시간
4줄째) 마지막 줄은 정확히 이 문장으로 마무리하세요: "{closing_line}"
  "팔로우 해주세요" 같은 직접적인 요청은 쓰지 않습니다

[첫 줄 — 가장 중요]
첫 줄은 이 패턴을 참고해서: {hook}
배경 설명으로 시작하지 말고, 25자 이내로 짧게.

[사실성 규칙]
- 지어낸 통계·수치·사례를 사실인 것처럼 쓰지 않습니다
- 확신할 수 없는 부분은 일반적인 조언 톤으로 씁니다

[어조 규칙]
- 부드럽고 친근한 존댓말, 옆에서 알려주는 느낌
- 명령, 경고, 단정, 과장, 어그로 표현 금지
- 질문으로 끝내지 않습니다

[분량 규칙 — 반드시 지킬 것]
- 전체 200~280자 (공백 포함)
- **단락은 정확히 4개.**
- 각 단락은 짧게: 2문장 이내

[가독성 규칙]
- 한 줄은 20자 이내로 끊어서 씁니다
- 단락 사이에는 빈 줄을 넣어 시각적으로 구분합니다
- 이모지는 글 전체에 딱 1개만 사용
- 해시태그·링크·인사말("안녕하세요" 등) 금지
- 게시글 본문만 출력 (설명·따옴표 없이)"""

    text = _call_gemini(prompt)
    return {"text": _finalize(text, max_blocks=4), "keyword": keyword}


# ── 저녁 코너 · 발행 · 미리보기 ─────────────────────────────────

def run_evening(state, now_kst, date_str, forced=None):
    """저녁 코너 글을 만들고(카드면 이미지까지 만들어 공개) 발행용 데이터로 돌려준다. 실패하면 None."""
    result = corners.write_evening_post(state, now_kst, forced=forced)
    if not result:
        return None
    image_urls, ig_image_urls = [], []
    if result["card"]:
        out_dir = os.path.join(_card_dir(), f"{result['kind']}_{date_str}")
        paths = card_news.generate_prompt_slides(result["card"], out_dir, stem=result["kind"])
        jpgs = [card_news.save_jpeg_copy(pth) for pth in paths]
        urls = _publish_card_files(paths + jpgs)
        image_urls, ig_image_urls = urls[:len(paths)], urls[len(paths):]
        result["ig_local_paths"] = jpgs
    result["image_urls"] = image_urls
    result["ig_image_urls"] = ig_image_urls
    return result


def make_open_cards(card, date_str):
    """무료 프롬프트 나눔(OPEN) 글을 인스타용 카드 4장으로 만들어 공개한다.

    스레드에는 지금처럼 글만 나가고, 이 카드는 인스타에만 쓴다(그래서 JPEG만 올린다).
    반환: (JPEG 공개 URL 목록, 로컬 JPEG 경로 목록)
    """
    out_dir = os.path.join(_card_dir(), f"open_{date_str}")
    paths = card_news.generate_prompt_slides(card, out_dir, stem="open")
    jpgs = [card_news.save_jpeg_copy(pth) for pth in paths]
    for pth in paths:          # PNG 원본은 저장소에 올리지 않는다
        os.remove(pth)
    return _publish_card_files(jpgs), jpgs


def _publish_video_file(local_path):
    """릴스 영상(mp4)을 저장소에 올리고, 인스타가 가져갈 수 있는 주소 후보를 돌려준다.

    1순위는 jsDelivr(영상 형식으로 내려줘서 인스타가 잘 받는다. 커밋 번호로 주소를 고정해 바로 열린다),
    2순위는 raw.githubusercontent.com 이다.
    """
    raw_url = _publish_card_files([local_path])[0]
    if card_host.enabled():
        return [card_host.jsdelivr_url(raw_url), raw_url]
    repo_dir = os.path.dirname(os.path.abspath(__file__))
    rel = os.path.relpath(local_path, repo_dir).replace(os.sep, "/")
    owner_repo = os.environ.get("GITHUB_REPOSITORY", "sodamsam/sodam-bot")
    sha = subprocess.run(["git", "rev-parse", "HEAD"], cwd=repo_dir, capture_output=True, text=True).stdout.strip()
    urls = [raw_url]
    if sha:
        urls.insert(0, f"https://cdn.jsdelivr.net/gh/{owner_repo}@{sha}/{rel}")
    return urls


REELS_ENABLED = True          # 여러 장 카드를 릴스(세로 영상+배경음악)로도 올린다. 끄려면 False
REEL_SHARE_TO_FEED = False    # False: 릴스 탭에만 노출(피드 격자에 같은 내용이 두 번 보이지 않게). True: 피드에도 노출


def publish_reel_from_cards(jpg_paths, text, content_type, date_str, tags=None):
    """카드 JPEG들을 릴스 영상으로 만들어 인스타에 올린다. 성공하면 media id, 조건이 안 되면 None."""
    if not (REELS_ENABLED and len(jpg_paths) >= 2):
        return None
    out_path = os.path.join(_card_dir(), f"reel_{content_type}_{date_str}.mp4")
    reel_maker.make_reel(jpg_paths, out_path, seed=date_str)
    if _dry_run():
        print(f"[미리보기] 릴스 영상 저장 → {out_path}")
        return None
    caption = instagram_api.build_caption(text, content_type, tags)
    last_error = None
    for url in _publish_video_file(out_path):
        try:
            return instagram_api.publish_reel(url, caption, share_to_feed=REEL_SHARE_TO_FEED)
        except Exception as e:   # 다음 주소로 한 번 더 시도
            last_error = e
            print(f"[릴스] 이 주소로는 실패, 다음 주소로 시도합니다: {e}")
    raise last_error


def publish_post(text, image_urls, topic_tag):
    """이미지 수에 맞춰 발행한다. 여러 장 카드가 실패하면 글만이라도 올린다(본문에 핵심이 들어 있다)."""
    if len(image_urls) >= 2:
        try:
            return threads_api.publish_carousel(image_urls, text, topic_tag=topic_tag)
        except Exception as e:
            print(f"[경고] 여러 장 카드 발행 실패 → 글만 발행합니다: {e}")
            return threads_api.publish_text(text, topic_tag=topic_tag)
    if len(image_urls) == 1:
        return threads_api.publish_image(image_urls[0], text, topic_tag=topic_tag)
    return threads_api.publish_text(text, topic_tag=topic_tag)


def _write_preview(content_type, text, images, tag, now_kst):
    """미리보기 모드: 발행하지 않고 만들어진 글을 previews/ 폴더에 저장한다."""
    folder = os.path.join(os.path.dirname(os.path.abspath(__file__)), "previews")
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, f"{now_kst.strftime('%Y%m%d-%H%M%S')}_{content_type}.txt")
    with open(path, "w", encoding="utf-8") as f:
        f.write(f"[종류] {content_type}\n[주제 태그] {tag}\n[이미지] {', '.join(images) if images else '없음'}\n"
                f"[글자수] {len(text)}\n\n{text}\n")
    print(f"[미리보기] 발행하지 않고 저장했습니다 → {path}")


# ── 메인 ─────────────────────────────────────────────────────

def main():
    config.validate()
    if not config.GEMINI_API_KEY:
        raise SystemExit("[설정 오류] GEMINI_API_KEY가 비어 있습니다. (aistudio.google.com에서 무료 발급)")

    now_kst = datetime.datetime.now(KST)
    date_str = now_kst.strftime("%Y-%m-%d")
    force = os.environ.get("FORCE_WINDOW", "").strip()
    dry = _dry_run()
    forced_type = os.environ.get("POST_TYPE", "").strip().lower()

    state = load_posted()

    if force:
        slot = "evening" if forced_type in corners.EVENING_KINDS else "morning"
        key = f"{date_str}-evening" if slot == "evening" else date_str
        print(f"[강제 실행] 시간 판단 없이 즉시 발행합니다. (FORCE_WINDOW={force}, 슬롯={slot})")
    else:
        window = current_window(now_kst)
        if not window:
            print(f"[대기] 지금({now_kst.strftime('%H:%M')} KST)은 발행 시간대가 아닙니다.")
            return
        slot, key, reason = decide_slot(now_kst, state, window)
        print(f"[판단] ({window}) {reason}")
        if not slot:
            return
    if dry:
        print("[미리보기 모드] 글과 카드만 만들어 previews/에 저장하고, 발행·상태 기록은 하지 않습니다.")

    content_type = None
    text = None
    image_urls = []          # 카드뉴스 이미지 공개 URL (브리핑 1장 / 프롬프트 카드 4장)
    ig_image_urls = []       # 같은 카드의 JPEG 사본 URL (인스타용)
    ig_local_paths = []      # 같은 JPEG의 로컬 경로 (릴스 영상 재료)
    ig_tags = None           # 인스타 해시태그(뉴스 카드는 소식 내용에서 만든다)
    news_kind = None         # 뉴스 카드의 종류(tool/support) — 번갈아 내기 위해 기록
    briefing_topic = None    # briefing일 때만 채워짐 (발행 기록용)
    log_topic = ""           # 저녁 코너 주제 (발행 기록용)
    evening_kind = None      # 저녁 코너로 발행됐을 때만 채워짐 (연재 번호 증가용)
    extra_comments = []
    queue_result = None      # open/lead일 때만 채워짐 (발행 기록용 topic/keyword/cta_idx/queue_left)
    howto_keyword = None     # howto일 때만 채워짐 (발행 성공 시 howto_used에 기록)
    news_inserted = False    # 순환 큐와 별개로 끼워 넣은 핫뉴스 카드 (순환 큐 순서를 밀지 않는다)

    if slot == "evening":
        ev = run_evening(state, now_kst, date_str,
                         forced=forced_type if forced_type in corners.EVENING_KINDS else None)
        if ev:
            text, content_type, image_urls = ev["text"], ev["kind"], ev["image_urls"]
            ig_image_urls = ev.get("ig_image_urls", [])
            ig_local_paths = ev.get("ig_local_paths", [])
            log_topic, evening_kind = ev["topic"], ev["kind"]
        else:
            print("[저녁 코너] 이번엔 만들지 못해 검증된 프롬프트 글로 대체합니다")
            queue_result = write_queued_prompt_post(state, now_kst, forced_type="open")
            text = queue_result["text"]
            content_type = queue_result["post_type"]
    elif forced_type in ("open", "lead"):
        # 테스트/수동 지정 목적: 혜택·업무활용법 판단을 건너뛰고 곧장 OPEN/LEAD로 발행
        print(f"[강제 지정] POST_TYPE={forced_type} — 혜택/활용법 판단 없이 곧장 진행")
        queue_result = write_queued_prompt_post(state, now_kst, forced_type=forced_type)
        text = queue_result["text"]
        content_type = queue_result["post_type"]
    elif forced_type == "briefing":
        # 테스트/수동 지정 목적: 순환 큐를 기다리지 않고 곧장 브리핑 카드뉴스로 발행
        print("[강제 지정] POST_TYPE=briefing — 혜택/순환 큐 판단 없이 곧장 진행")
        briefing_result = run_briefing(date_str, now_kst, state=state)
        if not briefing_result:
            raise SystemExit("[브리핑 테스트 실패] 이번 주 조건에 맞는 AI 정책·브리핑 소재를 찾지 못했습니다")
        text = briefing_result["text"]
        image_urls = [briefing_result["image_url"]]
        ig_image_urls = [briefing_result["ig_image_url"]]
        ig_tags, news_kind = briefing_result.get("tags"), briefing_result.get("kind")
        briefing_topic = briefing_result["topic"]
        content_type = "briefing"
    else:
        benefit_item = pick_benefit_item(date_str, used_titles=state["used_titles"])
        if benefit_item:
            benefit_text = write_benefit_post(benefit_item, now_kst)
            if benefit_text:
                content_type = "benefit"
                text = benefit_text
                state["used_titles"].append(benefit_item["title"])

        if not content_type and hotnews.news_due(state, now_kst.date()):
            hot = run_briefing(date_str, now_kst, state=state, hot_only=True)
            if hot:
                text = hot["text"]
                image_urls = [hot["image_url"]]
                ig_image_urls = [hot["ig_image_url"]]
                ig_tags, news_kind = hot.get("tags"), hot.get("kind")
                briefing_topic = hot["topic"]
                content_type = "briefing"
                news_inserted = True

        if not content_type:
            kind = POST_CYCLE[state["cycle_index"] % len(POST_CYCLE)]
            if kind == "prompt":
                queue_result = write_queued_prompt_post(state, now_kst)
                text = queue_result["text"]
                content_type = queue_result["post_type"]
            elif kind == "briefing":
                briefing_result = run_briefing(date_str, now_kst, state=state)
                if briefing_result:
                    text = briefing_result["text"]
                    image_urls = [briefing_result["image_url"]]
                    ig_image_urls = [briefing_result["ig_image_url"]]
                    ig_tags, news_kind = briefing_result.get("tags"), briefing_result.get("kind")
                    briefing_topic = briefing_result["topic"]
                    content_type = "briefing"
                else:
                    print("[브리핑] 이번 주는 건너뛰고 howto로 대체 발행합니다")
                    howto_result = write_howto_post(state, now_kst)
                    text = howto_result["text"]
                    howto_keyword = howto_result["keyword"]
                    content_type = "howto"
            else:
                howto_result = write_howto_post(state, now_kst)
                text = howto_result["text"]
                howto_keyword = howto_result["keyword"]
                content_type = "howto"

    # 무료 프롬프트 나눔(OPEN): 스레드는 지금처럼 글만, 인스타에는 같은 내용을 카드 4장으로 함께 올린다.
    open_card = (queue_result or {}).get("card") if content_type == "open" else None
    if open_card and not ig_image_urls and (dry or instagram_api.enabled()):
        try:
            ig_image_urls, ig_local_paths = make_open_cards(open_card, date_str)
        except Exception as e:   # 카드를 못 만들어도 스레드 글은 그대로 나간다
            print(f"::warning::OPEN 글 인스타 카드 생성 실패 (스레드 글은 정상 진행): {e}")
            ig_image_urls, ig_local_paths = [], []

    topic_tag = (corners.CORNERS[evening_kind]["tag"] if evening_kind
                 else corners.MORNING_TAGS.get(content_type))
    print(f"[유형] {content_type} (주제 태그: {topic_tag}, 이미지 {len(image_urls)}장)")
    print(f"[초안] {text[:80]}...")

    if dry:
        _write_preview(content_type, text, image_urls or ig_image_urls, topic_tag, now_kst)
        try:
            publish_reel_from_cards(ig_local_paths, text, content_type, date_str, tags=ig_tags)
        except Exception as e:
            print(f"::warning::릴스 미리보기 생성 실패: {e}")
        return

    post_id = publish_post(text, image_urls, topic_tag)
    print(f"[발행 완료] post id: {post_id}")

    instagram_id = None
    if ig_image_urls and instagram_api.enabled():
        try:
            instagram_id = instagram_api.publish_cards(ig_image_urls, text, content_type, tags=ig_tags)
            print(f"[인스타 발행 완료] media id: {instagram_id}")
        except Exception as e:   # 스레드 글은 이미 나갔으므로 인스타 실패가 하루 발행을 실패로 만들지 않는다
            print(f"::warning::인스타 발행 실패 (스레드 글은 정상 발행됨): {e}")

    reel_id = None
    if ig_local_paths and instagram_api.enabled():
        try:
            reel_id = publish_reel_from_cards(ig_local_paths, text, content_type, date_str, tags=ig_tags)
            if reel_id:
                print(f"[인스타 릴스 발행 완료] media id: {reel_id}")
        except Exception as e:   # 릴스는 덤이다. 실패해도 글·카드 발행에는 영향이 없다
            print(f"::warning::인스타 릴스 발행 실패 (글·카드는 정상 발행됨): {e}")

    append_posted_log({
        "date_kst": now_kst.isoformat(),
        "post_type": content_type,
        "topic": (queue_result or {}).get("topic", "") or briefing_topic or log_topic or "",
        "keyword": (queue_result or {}).get("keyword", ""),
        "cta_id": (queue_result or {}).get("cta_idx", ""),
        "queue_left": (queue_result or {}).get("queue_left", ""),
        "thread_id": post_id,
        "is_draft": False,
    })
    update_topic_doc(state, now_kst)

    if content_type == "prompt":
        for i, c in enumerate(extra_comments, start=2):
            try:
                time.sleep(3)
                threads_api.reply_to(post_id, c)
                print(f"[댓글 {i}] 발행 완료")
            except Exception as e:
                print(f"[경고] 댓글 {i} 발행 실패 (본문은 정상 발행됨): {e}")

    state["posted"][key] = {"time": now_kst.isoformat(), "post_id": post_id, "type": content_type}
    if instagram_id:
        state["posted"][key]["instagram_id"] = instagram_id
    if reel_id:
        state["posted"][key]["reel_id"] = reel_id
    if slot == "morning":
        if content_type != "benefit" and not news_inserted:
            state["cycle_index"] = (state["cycle_index"] + 1) % len(POST_CYCLE)
        if content_type == "prompt":
            state["prompt_seq"] = state.get("prompt_seq", 0) + 1
        if content_type == "howto" and howto_keyword:
            state.setdefault("howto_used", []).append(howto_keyword)
    elif evening_kind:
        seqs = state.setdefault("corner_seq", {})
        seqs[evening_kind] = seqs.get(evening_kind, 0) + 1
    if content_type == "briefing":
        state["last_news_date"] = date_str
        if news_kind:
            state["last_news_kind"] = news_kind
        state.setdefault("news_used", []).append(briefing_topic or "")
    state["cta_seq"] = state.get("cta_seq", 0) + 1
    save_posted(state)


if __name__ == "__main__":
    main()
