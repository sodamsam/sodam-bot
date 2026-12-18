# -*- coding: utf-8 -*-
"""네이버 블로그 「소담쌤 따라하기」 그림 (가로 1280×720, 흰 바탕 + 초록 단계 표시).

인스타 카드(세로 크림·검정)와 겹치지 않게 따로 그린다. 기획: docs/09_네이버_따라하기_기획.md

  cover()   대표 그림 — 연재 이름, 도구 이름, 제목, 단계 수
  step()    단계 그림 — 큰 단계 번호 / 무엇을 하나 / 화면 어디 / 이렇게 되면 성공
  prompt()  복붙 지시문 그림
  summary() 한눈에 정리(체크리스트)

가짜 화면 캡처는 그리지 않는다. 글꼴·줄바꿈 도구는 card_news 것을 빌려 쓴다(2배로 그려 줄여 저장).
"""
import os

from PIL import Image, ImageDraw

from card_news import S, _fit, _fit_block, _font, _rr, _text, _tw

W, H = 1280, 720
PAD = 72
SERIES = "소담쌤 따라하기"
BRAND = "소담쌤의 AI 쉬운가이드"

C = {
    "bg": (255, 255, 255), "panel": (244, 246, 249), "line": (226, 230, 236),
    "ink": (27, 36, 56), "sub": (98, 106, 124),
    "green": (0, 158, 104), "green_bg": (228, 246, 237), "green_ink": (0, 110, 72),
    "dot": (232, 98, 42),
}


def _canvas():
    img = Image.new("RGB", (W * S, H * S), C["bg"])
    return img, ImageDraw.Draw(img)


def _save(img, path):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    img.resize((W, H), Image.LANCZOS).save(path, "PNG")
    return path


def _pill(d, x, y, text, fill, ink, size=24):
    f = _font(size, b"Bold")
    w = _tw(d, text, f)
    _rr(d, [x, y, x + w + 36, y + size + 22], (size + 22) // 2, fill=fill)
    _text(d, (x + 18, y + 11), text, f, ink)
    return x + w + 36


def _header(d, tool):
    """왼쪽 위 연재 이름, 오른쪽 위 도구 이름."""
    _pill(d, PAD, 44, SERIES, C["green"], (255, 255, 255))
    if tool:
        f = _font(24, b"Bold")
        w = _tw(d, tool, f)
        _rr(d, [W - PAD - w - 36, 44, W - PAD, 90], 23, outline=C["line"], width=2)
        _text(d, (W - PAD - w - 18, 55), tool, f, C["ink"])


def _footer(d, right=""):
    f = _font(20, b"Medium")
    d.ellipse([PAD * S, (H - 46) * S, (PAD + 12) * S, (H - 34) * S], fill=C["dot"])
    _text(d, (PAD + 22, H - 53), BRAND, f, C["sub"])
    if right:
        _text(d, (W - PAD, H - 53), right, f, C["sub"], anchor="ra")


def _check(d, x, y, size, color, width=6):
    """✔ 글자가 글꼴에 없을 수 있어 선으로 그린다. (x, y)는 왼쪽 위."""
    pts = [(x + size * 0.1, y + size * 0.55), (x + size * 0.4, y + size * 0.85), (x + size * 0.92, y + size * 0.2)]
    d.line([(px * S, py * S) for px, py in pts], fill=color, width=width * S, joint="curve")


def _lines(d, lines, font, x, y, line_h, fill, anchor="la"):
    for i, line in enumerate(lines):
        _text(d, (x, y + i * line_h), line, font, fill, anchor=anchor)
    return y + len(lines) * line_h


def cover(title, tool, total_steps, out_path, label="새로 나온 기능"):
    img, d = _canvas()
    _header(d, tool)
    _text(d, (PAD, 150), label, _font(30, b"Bold"), C["green_ink"])
    font, lines, size = _fit(d, title, b"Black", W - PAD * 2, 3, [70, 64, 58, 52, 46])
    y = _lines(d, lines, font, PAD, 204, int(size * 1.3), C["ink"])
    # 단계 동그라미: 이 글이 몇 단계로 끝나는지 한눈에
    y = max(y + 40, 470)
    _text(d, (PAD, y), f"보면서 바로 따라 하는 {total_steps}단계", _font(28, b"Bold"), C["sub"])
    cy = y + 92
    for i in range(total_steps):
        cx = PAD + 34 + i * 108
        if i:
            d.line([((cx - 74) * S, cy * S), ((cx - 34) * S, cy * S)], fill=C["line"], width=4 * S)
        d.ellipse([(cx - 34) * S, (cy - 34) * S, (cx + 34) * S, (cy + 34) * S], fill=C["green_bg"])
        _text(d, (cx, cy + 1), str(i + 1), _font(32, b"Black"), C["green_ink"], anchor="mm")
    _footer(d)
    return _save(img, out_path)


def step(n, total, do, where, check, tool, out_path):
    img, d = _canvas()
    # 왼쪽: 큰 단계 번호
    _rr(d, [0, 0, 360, H], 0, fill=C["green"])
    _text(d, (180, 300), str(n), _font(220, b"Black"), (255, 255, 255), anchor="mm")
    _text(d, (180, 470), f"{n} / {total} 단계", _font(30, b"Bold"), (214, 245, 230), anchor="mm")
    _text(d, (180, 640), SERIES, _font(22, b"Bold"), (214, 245, 230), anchor="mm")

    x, right = 420, W - 64
    width = right - x
    if tool:
        _text(d, (right, 40), tool, _font(22, b"Bold"), C["sub"], anchor="ra")
    _text(d, (x, 66), "무엇을 하나요", _font(24, b"Bold"), C["green_ink"])
    font, lines, size = _fit(d, do, b"Black", width, 2, [52, 48, 44, 40])
    y = _lines(d, lines, font, x, 110, int(size * 1.28), C["ink"]) + 30

    # 화면 어디
    f_lab = _font(22, b"Bold")
    font, lines, lh = _fit_block(d, where, b"Medium", width - 56, 120, [30, 28, 26, 24], spacing=1.4)
    box_h = 62 + len(lines) * lh + 18
    _rr(d, [x, y, right, y + box_h], 18, fill=C["panel"])
    _text(d, (x + 28, y + 22), "화면 어디서", f_lab, C["sub"])
    _lines(d, lines, font, x + 28, y + 62, lh, C["ink"])
    y += box_h + 22

    # 이렇게 되면 성공
    font, lines, lh = _fit_block(d, check, b"Medium", width - 100, 120, [30, 28, 26, 24], spacing=1.4)
    box_h = 62 + len(lines) * lh + 18
    box_h = min(box_h, H - 40 - y)
    _rr(d, [x, y, right, y + box_h], 18, fill=C["green_bg"])
    _check(d, x + 26, y + 20, 32, C["green"])
    _text(d, (x + 70, y + 22), "이렇게 되면 성공", f_lab, C["green_ink"])
    _lines(d, lines, font, x + 28, y + 62, lh, C["ink"])
    return _save(img, out_path)


def prompt(text, situation, tool, out_path):
    img, d = _canvas()
    _header(d, tool)
    _text(d, (PAD, 128), "그대로 복사해서 쓰는 지시문", _font(40, b"Black"), C["ink"])
    y = 190
    if situation:
        font, lines, size = _fit(d, situation, b"Medium", W - PAD * 2, 2, [26, 24, 22])
        y = _lines(d, lines, font, PAD, y, int(size * 1.4), C["sub"]) + 16
    box = [PAD, y, W - PAD, H - 96]
    _rr(d, box, 22, fill=C["panel"], outline=C["line"], width=2)
    _rr(d, [PAD, y, PAD + 10, H - 96], 4, fill=C["green"])
    font, lines, lh = _fit_block(d, text, b"Medium", box[2] - box[0] - 80, box[3] - box[1] - 56,
                                 [30, 28, 26, 24, 22, 20], spacing=1.5)
    _lines(d, lines, font, PAD + 44, y + 30, lh, C["ink"])
    _footer(d, "글 아래 상자에서 복사하세요")
    return _save(img, out_path)


def summary(title, items, tool, out_path):
    img, d = _canvas()
    _header(d, tool)
    _text(d, (PAD, 128), "한눈에 정리", _font(40, b"Black"), C["ink"])
    font, lines, size = _fit(d, title, b"Medium", W - PAD * 2, 1, [26, 24, 22])
    _lines(d, lines, font, PAD, 188, size, C["sub"])
    items = [str(i).strip() for i in items if str(i).strip()][:5]
    top, bottom = 246, H - 92
    row = min(84, (bottom - top) // max(1, len(items)))
    for i, item in enumerate(items):
        y = top + i * row
        _rr(d, [PAD, y, PAD + 46, y + 46], 10, outline=C["green"], width=3)
        _check(d, PAD + 8, y + 8, 30, C["green"], width=5)
        f, ls, sz = _fit(d, f"{i + 1}. {item}", b"Bold", W - PAD * 2 - 80, 1, [32, 30, 28, 26, 24])
        _text(d, (PAD + 72, y + 4), ls[0], f, C["ink"])
    _footer(d, "저장해 두고 필요할 때 꺼내 보세요")
    return _save(img, out_path)


def make_all(guide, out_dir, stem):
    """guide(dict)로 그림을 모두 만들어 (용도, PNG 경로) 목록을 순서대로 돌려준다."""
    tool = str(guide.get("tool", "")).strip()[:16]
    steps = guide["steps"]
    out = [("cover", cover(guide["title"], tool, len(steps), os.path.join(out_dir, f"{stem}_0cover.png"),
                           label=guide.get("label") or "새로 나온 기능"))]
    for i, s in enumerate(steps, 1):
        out.append((f"step{i}", step(i, len(steps), s["do"], s["where"], s["check"], tool,
                                     os.path.join(out_dir, f"{stem}_{i}step.png"))))
    out.append(("prompt", prompt(guide["prompt"], guide.get("prompt_situation", ""), tool,
                                 os.path.join(out_dir, f"{stem}_8prompt.png"))))
    out.append(("summary", summary(guide["title"], [s["do"] for s in steps], tool,
                                   os.path.join(out_dir, f"{stem}_9summary.png"))))
    return out

