# -*- coding: utf-8 -*-
"""발행 전 글 검수: 오타·잘린 문장·깨진 글자를 잡는다.

두 단계로 본다.
  1) find_text_issues(): 코드로 확실히 잡을 수 있는 문제 (말줄임으로 끝난 글, 짝이 안 맞는 따옴표·괄호,
     깨진 글자, 같은 낱말 반복, 남은 마크다운·마커, 문장이 끝나지 않은 마지막 줄 등)
  2) proofread_fields(): Gemini에게 맞춤법·띄어쓰기·오타만 고치게 한다. 뜻·숫자·이름은 바꾸지 않게 하고,
     고친 결과가 원문과 너무 달라지면(숫자가 바뀌거나 길이가 크게 변하면) 원문을 그대로 쓴다.

cut_at_sentence()는 글자 수 제한 때문에 줄여야 할 때 문장 중간이 아니라 문장·단락 끝에서 자른다.
"""
import re

# 문장이 제대로 끝났다고 볼 수 있는 끝 글자
_SENT_END = re.compile(r"[.!?。…~)\]」』\"'”’]$|[요다죠네까음함됨임것]$|[\U0001F300-\U0001FAFF☀-➿]$")
_BROKEN_CHARS = re.compile(r"[�\u0000-\u0008]|[ㄱ-ㅎㅏ-ㅣ]{2,}")
_LEFTOVER = re.compile(r"\*\*|^#{1,6}\s|\[(분류|카드제목|포인트\d|행동라벨|행동|본문)\]", re.M)
_DUP_WORD = re.compile(r"(?<![가-힣A-Za-z0-9])([가-힣A-Za-z]{2,})\s+\1(?![가-힣A-Za-z0-9])")
_PAIRS = [("(", ")"), ("[", "]"), ("“", "”"), ("‘", "’"), ("「", "」"), ("『", "』")]


def find_text_issues(text, label="글", need_sentence_end=True):
    """기계적으로 확인할 수 있는 문제를 목록으로 돌려준다. 빈 목록이면 통과."""
    issues = []
    s = (text or "").strip()
    if not s:
        return [f"{label}이(가) 비어 있음"]
    if s.endswith("…") or s.endswith("..."):
        issues.append(f"{label}이(가) 말줄임(…)으로 끝남 — 문장이 잘렸을 수 있음")
    if _BROKEN_CHARS.search(s):
        issues.append(f"{label}에 깨진 글자나 자음·모음만 있는 글자가 있음")
    if _LEFTOVER.search(s):
        issues.append(f"{label}에 마크다운 기호나 출력 마커가 남아 있음")
    m = _DUP_WORD.search(s)
    if m:
        issues.append(f"{label}에 같은 낱말이 연달아 반복됨: '{m.group(0)}'")
    for a, b in _PAIRS:
        if s.count(a) != s.count(b):
            issues.append(f"{label}의 괄호·따옴표 짝이 안 맞음({a}{b})")
    if s.count('"') % 2:
        issues.append(f'{label}의 큰따옴표(") 짝이 안 맞음')
    if need_sentence_end:
        last = [ln.strip() for ln in s.splitlines() if ln.strip()][-1]
        if not _SENT_END.search(last):
            issues.append(f"{label}의 마지막 문장이 끝나지 않음: '{last[-15:]}'")
    return issues


def card_text_issues(card):
    """뉴스 카드 데이터의 글자 문제. 제목·포인트는 명사로 끝나도 되므로 문장 끝 검사는 행동 문장만."""
    issues = []
    issues += find_text_issues(card.get("headline", ""), "카드제목", need_sentence_end=False)
    for i, p in enumerate(card.get("points", []), 1):
        issues += find_text_issues(p.get("title", ""), f"포인트{i} 제목", need_sentence_end=False)
        issues += find_text_issues(p.get("desc", ""), f"포인트{i} 설명", need_sentence_end=False)
    if card.get("action"):
        issues += find_text_issues(card["action"], "행동", need_sentence_end=False)
    return issues


def cut_at_sentence(text, limit, tail=""):
    """limit자 안으로 줄이되 문장(또는 단락) 끝에서 자른다. 말줄임표를 붙이지 않는다.

    tail(예: 출처 안내 한 줄)은 항상 끝에 붙인다.
    """
    text = (text or "").strip()
    full = f"{text}\n\n{tail}" if tail else text
    if len(full) <= limit:
        return full
    room = limit - (len(tail) + 2 if tail else 0)
    head = text[:room]
    # 단락 끝 → 줄 끝 → 문장부호 끝 순으로 가장 뒤쪽 경계를 찾는다
    cut = -1
    for m in re.finditer(r"\n\s*\n|[.!?。]\s|(?<=[요다죠])\s|\n", head + " "):
        if m.start() <= room:
            cut = m.start() + (1 if head[m.start():m.start() + 1] in ".!?。" else 0)
    if cut <= room * 0.5:   # 경계가 너무 앞이면 단락 단위로라도 남긴다
        paras = [p for p in re.split(r"\n\s*\n", text) if p.strip()]
        kept = []
        for p in paras:
            if len("\n\n".join(kept + [p])) > room:
                break
            kept.append(p)
        head = "\n\n".join(kept)
    else:
        head = head[:cut]
    head = head.rstrip(" ,·\n")
    return f"{head}\n\n{tail}" if tail else head


_PROOF_PROMPT = """아래 글들은 SNS 카드뉴스에 그대로 실릴 문구입니다. 교정 담당자로서
맞춤법·띄어쓰기·오타·어색한 조사만 고치세요.

[절대 규칙]
- 뜻, 숫자, 날짜, 가격, 제품·기관 이름은 한 글자도 바꾸지 않습니다
- 내용을 더하거나 빼지 않습니다. 길이를 늘리지 않습니다
- 고칠 게 없으면 원문 그대로 돌려줍니다
- 각 줄은 '번호) 문구' 형식으로, 받은 순서·번호 그대로 한 줄씩 출력합니다. 설명은 쓰지 않습니다

{items}"""

_NUM_RE = re.compile(r"\d[\d,.]*")


def _safe_fix(orig, fixed):
    """교정 결과가 안전한지 본다: 숫자가 같고 길이 변화가 작아야 받아들인다."""
    fixed = (fixed or "").strip().strip('"').strip()
    if not fixed:
        return orig
    if _NUM_RE.findall(orig) != _NUM_RE.findall(fixed):
        return orig
    if abs(len(fixed) - len(orig)) > max(4, len(orig) * 0.2):
        return orig
    return fixed


def proofread_fields(fields, call):
    """fields(문자열 목록)를 Gemini(call(prompt) → str)로 교정한다. 실패하면 원문을 그대로 돌려준다."""
    if not fields:
        return list(fields)
    items = "\n".join(f"{i + 1}) {f.replace(chr(10), ' / ')}" for i, f in enumerate(fields))
    try:
        raw = call(_PROOF_PROMPT.format(items=items))
    except Exception as e:   # 교정이 실패해도 발행 자체는 막지 않는다 (기계 검사는 따로 통과해야 함)
        print(f"[교정] Gemini 교정 실패, 원문 사용: {e}")
        return list(fields)
    got = {}
    for line in (raw or "").splitlines():
        m = re.match(r"\s*(\d+)\)\s*(.*)$", line)
        if m:
            got[int(m.group(1))] = m.group(2)
    out = []
    for i, f in enumerate(fields):
        if "\n" in f:   # 여러 줄 본문은 줄 구조를 지키기 위해 교정하지 않는다
            out.append(f)
            continue
        out.append(_safe_fix(f, got.get(i + 1, "")))
    return out
