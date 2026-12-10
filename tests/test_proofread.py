# -*- coding: utf-8 -*-
"""발행 전 검수(오타·잘림) 테스트."""
import auto_post
import card_news
import hotnews
import instagram_api
import proofread


def test_ellipsis_ending_is_flagged():
    assert any("말줄임" in i for i in proofread.find_text_issues("요금제가 이번 달부터 바뀌…"))


def test_unfinished_sentence_is_flagged():
    assert any("끝나지 않음" in i for i in proofread.find_text_issues("설정에서 사용량을 확인하고"))
    assert proofread.find_text_issues("설정에서 사용량을 확인해 보세요.") == []


def test_broken_chars_markers_and_pairs():
    assert proofread.find_text_issues("ㅇㅋ 좋아요.")
    assert proofread.find_text_issues("[본문] 좋아요.")
    assert proofread.find_text_issues("“무료로 써요.")
    assert proofread.find_text_issues("무료 무료 로 써요.")


def test_cut_at_sentence_never_cuts_mid_sentence():
    text = "첫 문장이에요.\n두 번째 문장도 있어요.\n\n" + "세 번째 단락은 아주 길게 이어지는 문장이에요. " * 20
    out = proofread.cut_at_sentence(text, 120, tail="※ 12월 9일 기사 기준 소식이에요")
    assert len(out) <= 120
    assert out.endswith("※ 12월 9일 기사 기준 소식이에요")
    body = out.split("\n\n※")[0]
    assert body.rstrip()[-1] in ".요"
    assert "…" not in out


def test_finalize_does_not_add_ellipsis():
    long = "\n\n".join(["이건 꽤 긴 문장이라서 줄바꿈이 여러 번 생겨요." * 3] * 8)
    out = auto_post._finalize(long, max_blocks=8)
    assert len(out) <= 495 and not out.endswith("…")


def test_safe_fix_rejects_number_changes():
    assert proofread._safe_fix("월 2만9천원, 5시간마다", "월 2만8천원, 5시간마다") == "월 2만9천원, 5시간마다"
    assert proofread._safe_fix("한도가 하나로 합처져요", "한도가 하나로 합쳐져요") == "한도가 하나로 합쳐져요"


def test_proofread_fields_uses_numbered_reply():
    out = proofread.proofread_fields(["합처져요", "그대로"], lambda p: "1) 합쳐져요\n2) 그대로")
    assert out == ["합쳐져요", "그대로"]
    assert proofread.proofread_fields(["원문"], lambda p: (_ for _ in ()).throw(RuntimeError("x"))) == ["원문"]


def test_parse_point_keeps_full_text():
    p = auto_post._parse_point("플러스 한도가 코덱스와 합쳐져요 | 인스턴트 채팅은 한도에서 빠지고 나머지는 함께 줄어요")
    assert p["desc"].endswith("줄어요")


def _card(**kw):
    c = {"category": "요금·한도", "headline": "챗GPT 한도, 12월부터 하나로 합쳐져요",
         "points": [{"title": "무엇이 바뀌나", "desc": "채팅과 코덱스가 한도를 함께 써요"}] * 3,
         "action_label": "확인할 곳", "action": "설정 > 사용량에서 남은 양을 확인하세요", "source": "OpenAI 도움말"}
    c.update(kw)
    return c


def test_news_card_fits_and_overflow_detected(tmp_path):
    assert card_news.news_card_problems(_card()) == []
    long_desc = "아주 긴 설명이 계속 이어져서 카드 칸 두 줄을 훌쩍 넘어가 버리는 상황을 일부러 만들어 봅니다 정말로 깁니다 " * 2
    probs = card_news.news_card_problems(_card(points=[{"title": "제목", "desc": long_desc}] * 3))
    assert probs and "포인트" in probs[0]
    card_news.generate_news_card(_card(), str(tmp_path / "c.png"))


def test_caption_cut_at_sentence():
    cap = instagram_api.build_caption("좋은 소식이에요. " * 400, "briefing", tags="#AI")
    assert len(cap) <= 2200 and "…" not in cap


def test_price_and_limit_news_ranked_up():
    price, _ = hotnews.score_item("챗GPT 플러스 사용 한도 12월부터 코덱스와 통합")
    generic, _ = hotnews.score_item("오픈AI, 새 기능 공개")
    assert price > generic
    cut, why = hotnews.score_item("클로드 요금 20% 인하")
    assert "의견·분석(감점)" not in why
