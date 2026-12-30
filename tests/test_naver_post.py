# -*- coding: utf-8 -*-
"""네이버 블로그 글 준비(naver_post.py) — 검색어 선정, 형식·근거 검사, HTML 조립."""
import naver_post


def good_draft():
    return {
        "title": "챗GPT 사용법 엑셀 수식 쉽게 만드는 법",
        "intro": "엑셀 수식이 어려워서 미뤄두셨죠. " * 6,
        "sections": [
            {"heading": f"소제목 {n}", "paragraphs": ["차근차근 따라 하시면 됩니다. " * 12, "두 번째 문단입니다. " * 8],
             "steps": ["1. 챗GPT를 엽니다", "입력칸을 누릅니다"]}
            for n in (1, 2, 3)
        ],
        "prompt": "아래 표에서 [원하는 계산]을 하는 엑셀 수식을 알려줘.\n수식을 한 줄씩 쉬운 말로 풀이해줘.",
        "prompt_situation": "수식을 어떻게 써야 할지 모를 때 씁니다.",
        "example": "=SUMIF(A:A, \"사과\", B:B)",
        "tip": "틀리면 오류 글자를 그대로 붙여넣어 다시 물어보세요.",
        "closing": "오늘은 수식 하나만 물어보세요. 그것으로 충분합니다.",
        "tags": ["챗GPT", "엑셀", "#AI 활용"],
        "card_points": [{"title": "표를 붙여넣기", "desc": "있는 그대로 복사"}] * 3,
    }


def test_keyword_score_filters_money_and_short_words():
    assert naver_post.keyword_score("챗GPT 요금제 비교") == 0
    assert naver_post.keyword_score("챗GPT") == 0
    assert naver_post.keyword_score("챗GPT 사용법 엑셀") > naver_post.keyword_score("챗GPT 지브리 스타일")


def test_pick_keyword_skips_used_and_prefers_practical():
    fake = lambda seed: ["챗GPT 주가 전망", "챗GPT 사용법 엑셀", "챗GPT 보고서 요약 방법"]
    assert naver_post.pick_keyword([], suggest=fake) == "챗GPT 보고서 요약 방법"
    assert naver_post.pick_keyword(["챗GPT 보고서 요약 방법"], suggest=fake) == "챗GPT 사용법 엑셀"
    assert naver_post.pick_keyword(["챗GPT보고서요약방법", "챗GPT 사용법 엑셀"], suggest=fake) is None


def test_good_draft_passes_and_claims_are_caught():
    d = good_draft()
    assert naver_post.check_shape(d, "howto") == []
    assert naver_post.find_claims(naver_post.draft_text(d)) == []
    d["tip"] = "한 달에 29,000원이면 됩니다. 선착순입니다."
    assert naver_post.find_claims(naver_post.draft_text(d)) == ["29,000원", "선착순"]
    assert naver_post.find_claims("3월 5일까지 신청", "접수는 3월 5일까지") == []


def test_write_post_retries_then_fails_closed():
    calls = []

    def bad(prompt):
        calls.append(prompt)
        d = good_draft()
        d["tip"] = "50% 할인됩니다."
        return d

    assert naver_post.write_post("howto", keyword="챗GPT 사용법 엑셀", llm=bad) is None
    assert len(calls) == 2 and "다시 쓰기" in calls[1]
    assert naver_post.write_post("howto", keyword="챗GPT 사용법 엑셀", llm=lambda p: good_draft())["title"]


def test_html_escapes_and_places_images():
    d = good_draft()
    d["intro"] = "<script>alert(1)</script> 안녕하세요"
    out = naver_post.build_html(d, "howto", ["https://x/1.jpg", "https://x/2.jpg", "https://x/3.jpg", "https://x/4.jpg"])
    assert "<script>" not in out and "&lt;script&gt;" in out
    assert out.count("<img ") == 4 and out.count("<h3>") == 6
    assert "1. 챗GPT를 엽니다<br>2. 입력칸을 누릅니다" in out
    assert "<blockquote>" in out
    news = naver_post.build_html(d, "news", ["https://x/1.jpg"])
    assert news.count("<img ") == 1 and "<blockquote>" not in news
    assert "■ 소제목 1" in naver_post.build_text(d, "howto")


def test_cta_is_added_when_saved(monkeypatch):
    d = good_draft()
    monkeypatch.setattr(naver_post, "load_cta", lambda: {"text": "강의 문의는 여기로", "url": "https://example.com"})
    assert "강의 문의는 여기로<br>https://example.com" in naver_post.build_html(d, "howto", [])
    assert naver_post.build_text(d, "howto").endswith("강의 문의는 여기로\nhttps://example.com")
    monkeypatch.setattr(naver_post, "load_cta", lambda: {})
    assert "강의 문의" not in naver_post.build_html(d, "howto", [])


# ── 「소담쌤 따라하기」(2026-12-18) ─────────────────────────

def guide_draft(**over):
    d = {
        "title": "제미나이 캔버스로 발표 자료 초안 만들기",
        "tool": "제미나이",
        "what_new": "제미나이에 캔버스가 생겨서 글과 자료를 옆 칸에서 바로 고칠 수 있게 됐습니다. 오늘은 발표 자료 뼈대를 함께 만들어 봅니다.",
        "when_to_use": ["회의 전 발표 뼈대가 필요할 때", "긴 글을 나눠 고치고 싶을 때"],
        "ready": ["구글 계정"],
        "steps": [
            {"do": "캔버스 켜기", "where": "입력칸 아래 도구 버튼", "check": "입력칸 위에 캔버스 표시", "detail": "도구 버튼을 누르면 목록이 열립니다."},
            {"do": "자료를 한 줄로 부탁하기", "where": "화면 아래 입력칸", "check": "오른쪽에 문서 칸이 열림", "detail": "주제와 장수를 같이 적습니다."},
            {"do": "고칠 문장 다시 부탁하기", "where": "오른쪽 문서 칸", "check": "고친 문장만 바뀜", "detail": "바꿀 문장을 마우스로 긁고 부탁합니다."},
        ],
        "prompt": "[주제]로 발표 자료 초안을 만들어 줘.\n- 듣는 사람: [동료]\n- 장마다 제목과 핵심 세 줄\n- 마지막 장은 할 일 정리",
        "prompt_situation": "회의 전날 발표 뼈대가 급할 때 씁니다.",
        "example": "1장 오늘 이야기할 것\n2장 지금 상황\n3장 바꿀 점",
        "trouble": [{"q": "캔버스가 안 보여요", "a": "화면을 새로 고친 뒤 도구 버튼을 다시 눌러 보세요."}],
        "closing": "오늘은 다음 회의 주제 하나로 초안을 만들어 보세요. 한 번 해 보면 다음부터는 금방입니다.",
        "tags": ["제미나이", "캔버스"],
    }
    for st in d["steps"]:
        st["detail"] += " 처음에는 천천히 한 칸씩 눌러 보시면 됩니다. 화면이 조금 달라 보여도 같은 자리에 같은 버튼이 있습니다. 잘 모르겠으면 한 단계 앞으로 돌아가서 다시 해 보세요."
    d.update(over)
    return d


def test_guide_shape_and_claims():
    d = naver_post.clean_guide(guide_draft())
    assert naver_post.check_guide(d) == []
    assert naver_post.find_claims(naver_post.guide_text(d)) == []
    bad = naver_post.clean_guide(guide_draft(steps=guide_draft()["steps"][:2], prompt=""))
    probs = naver_post.check_guide(bad)
    assert "단계 수(2)" in probs and "복붙 지시문 없음" in probs


def test_write_guide_fails_closed_on_made_up_price():
    priced = guide_draft(what_new=guide_draft()["what_new"] + " 한 달 29,000원입니다.")
    assert naver_post.write_guide(keyword="제미나이 사용법", llm=lambda p: dict(priced)) is None
    news = {"title": "제미나이 캔버스 출시", "summary": ""}
    ok = naver_post.write_guide(news=news, notes="요금은 한 달 29,000원", llm=lambda p: dict(priced))
    assert ok and ok["tool"] == "제미나이"


def test_ai_updates_split_and_pick():
    import datetime
    import ai_updates
    src = ai_updates.SOURCES[1]
    lines = ["메뉴", "Dec 17, 2026", "Dec 17, 2026", "Claude Sheets is now generally available",
             "Ask for a tracker and Claude builds a working sheet that you and Claude can edit together.",
             "Dec 16, 2026", "Rust SDK for the Claude API is now available",
             "Developers can now call the Claude API from Rust with a new official SDK package today.",
             "Nov 1, 2026", "Old thing", "x" * 80]
    items = ai_updates.split_entries(lines, src, datetime.date(2026, 12, 4))
    assert [i["title"] for i in items] == ["Claude Sheets is now generally available", "Rust SDK for the Claude API is now available"]
    seen = []
    def judge(p):
        seen.append(p)
        return {"suitable": True, "reason": "ok", "feature": "클로드 시트", "steps_known": True,
                "notes": "무엇이 됐나: 표를 만들어 줌. " * 5}
    it, j = ai_updates.pick_update([], judge, items=items)
    assert it["title"].startswith("Claude Sheets") and len(seen) == 1      # SDK는 판단 전에 걸러짐
    assert ai_updates.pick_update([it["key"]], judge, items=items) == (None, None)


def test_guide_html_puts_step_images_and_copyable_prompt():
    d = naver_post.clean_guide(guide_draft())
    imgs = {"cover": "https://x/c.jpg", "step1": "https://x/1.jpg", "step2": "https://x/2.jpg",
            "step3": "https://x/3.jpg", "prompt": "https://x/p.jpg", "summary": "https://x/s.jpg"}
    out = naver_post.build_guide_html(d, imgs, ["openai.com"])
    assert out.index("c.jpg") < out.index("1단계") < out.index("1.jpg") < out.index("2단계")
    assert "<blockquote>[주제]로 발표 자료" in out and "참고한 곳: openai.com" in out
    assert out.count("<img") == 6
    assert "■ 2단계. 자료를 한 줄로 부탁하기" in naver_post.build_guide_text(d)


def test_guide_images_are_wide(tmp_path):
    import naver_cards
    from PIL import Image
    d = naver_post.clean_guide(guide_draft())
    made = naver_cards.make_all(d, str(tmp_path), "t")
    assert [r for r, _ in made] == ["cover", "step1", "step2", "step3", "prompt", "summary"]
    assert all(Image.open(p).size == (1280, 720) for _, p in made)


def test_ai_updates_alternate_services():
    import ai_updates
    mk = lambda sv, d, n: {"key": f"{sv}{n}", "service": sv, "date": d, "title": f"{sv}{n}", "body": "b"}
    c = [mk("클로드", "2026-12-17", i) for i in range(5)] + [mk("챗GPT", "2026-12-15", 1), mk("제미나이", "2026-12-14", 1)]
    order = [i["service"] for i in ai_updates.order_candidates(c)][:4]
    assert order == ["클로드", "챗GPT", "제미나이", "클로드"]
    assert ai_updates.order_candidates(c, last_service="클로드")[0]["service"] == "챗GPT"


def test_guide_rejects_mixed_foreign_script():
    d = naver_post.clean_guide(guide_draft(what_new=guide_draft()["what_new"] + " 예산이나 트래ッカー를 만듭니다."))
    assert any("한국어가 아닌 글자" in p for p in naver_post.check_guide(d))


def test_pick_update_skips_when_official_text_has_no_steps():
    import ai_updates
    items = [{"key": "k1", "service": "클로드", "date": "2026-12-18", "title": "Privacy mode for Personal Finance",
              "body": "You can now open Personal Finance without showing balances.", "url": "u"}]
    judge = lambda p: {"suitable": True, "reason": "ok", "feature": "잔액 숨김", "steps_known": False,
                       "notes": "무엇이 됐나: 잔액을 숨김. " * 6}
    assert ai_updates.pick_update([], judge, items=items) == (None, None)


def test_pick_update_retries_once_on_busy_error():
    import ai_updates
    items = [{"key": "k1", "service": "클로드", "date": "2026-12-17", "title": "Claude Sheets", "body": "b", "url": "u"}]
    calls = []
    def judge(p):
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("Gemini 호출 실패: 503")
        return {"suitable": True, "reason": "ok", "feature": "시트", "steps_known": True, "notes": "켜는 곳: 왼쪽 메뉴. " * 9}
    it, j = ai_updates.pick_update([], judge, items=items)
    assert it["key"] == "k1" and len(calls) == 2


def test_keyword_needs_a_real_task_word():
    assert naver_post.keyword_score("ai 활용능력") == 0          # 자격시험 이름
    assert naver_post.keyword_score("챗GPT 프롬프트 뜻") == 0
    assert naver_post.keyword_score("ai 활용법 초보") == 0        # 일거리 말이 없음
    assert naver_post.keyword_score("챗GPT 엑셀 수식") > 0


def test_pick_keyword_rotates_away_from_recent_task():
    fake = lambda seed: ["챗GPT 글쓰기 방법", "챗GPT 엑셀 정리"]
    recent = ["ai 글쓰기 순서", "챗GPT 글쓰기 공식"]
    assert naver_post.pick_keyword(recent, suggest=fake) == "챗GPT 엑셀 정리"


def test_pick_update_stops_on_quota_error():
    import ai_updates
    items = [{"key": f"k{n}", "service": "클로드", "date": "2026-12-17", "title": f"T{n}", "body": "b", "url": "u"} for n in range(5)]
    calls = []
    def judge(p):
        calls.append(1)
        raise RuntimeError("Gemini 호출 실패: 429 quota")
    assert ai_updates.pick_update([], judge, items=items) == (None, None)
    assert len(calls) == 1


def test_paused_daily_post_makes_nothing(monkeypatch):
    """쉬는 중이면 강제 실행이어도 글을 만들거나 기록을 남기지 않는다."""
    def boom(*a, **k):
        raise AssertionError("쉬는 중에는 실행되면 안 됨")
    monkeypatch.setattr(naver_post.config, "NAVER_DAILY_ENABLED", False)
    monkeypatch.setenv("FORCE", "yes")
    monkeypatch.delenv("DRY_RUN", raising=False)
    for name in ("load_state", "save_json", "_commit_push"):
        monkeypatch.setattr(naver_post, name, boom)
    assert naver_post.main() == 0
