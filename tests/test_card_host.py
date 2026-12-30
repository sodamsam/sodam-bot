# -*- coding: utf-8 -*-
"""그림 전용 공개 저장소(card_host) — 진짜 git을 임시 폴더의 저장소에 대고 돌린다. 인터넷은 쓰지 않는다."""
import importlib.util
import os
import subprocess

import pytest

import auto_post
import card_host


def git(cwd, *a):
    return subprocess.run(["git", *a], cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


def real_auto_post():
    """conftest가 가짜로 바꾸기 전의 발행 함수를 쓰려고 모듈을 따로 하나 더 읽는다."""
    spec = importlib.util.spec_from_file_location("auto_post_real", auto_post.__file__)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


@pytest.fixture
def host(tmp_path, monkeypatch):
    bare = tmp_path / "remote.git"
    git(tmp_path, "init", "-q", "--bare", "-b", "main", str(bare))
    seed = tmp_path / "seed"
    git(tmp_path, "clone", "-q", str(bare), str(seed))
    (seed / "README.md").write_text("cards", encoding="utf-8")
    git(seed, "add", ".")
    git(seed, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "init")
    git(seed, "push", "-q", "origin", "HEAD:main")
    monkeypatch.setattr(card_host, "_remote", lambda: str(bare))
    monkeypatch.setattr(card_host, "wait_public", lambda url, seconds=60: None)
    monkeypatch.setenv("CARDS_TOKEN", "secret-token-value")
    base = tmp_path / "bot"
    (base / "cards" / "open_1").mkdir(parents=True)
    return base, bare


def test_publish_pushes_files_and_pins_commit(host):
    base, bare = host
    a, b = base / "cards" / "a.png", base / "cards" / "open_1" / "b.jpg"
    a.write_bytes(b"A"); b.write_bytes(b"B")
    urls = card_host.publish([str(a), str(b)], str(base))
    sha = git(bare, "rev-parse", "main")
    assert urls == [f"https://raw.githubusercontent.com/sodamsam/sodam-cards/{sha}/cards/a.png",
                    f"https://raw.githubusercontent.com/sodamsam/sodam-cards/{sha}/cards/open_1/b.jpg"]
    assert "cards/open_1/b.jpg" in git(bare, "ls-tree", "-r", "--name-only", "main")
    assert card_host.publish([str(a)], str(base))[0].split("/")[5] == sha   # 다시 올려도 새 커밋을 만들지 않는다


def test_only_card_images_can_be_published(host):
    base, _ = host
    for name in ("state/posted.json", "cards/memo.txt", ".env"):
        p = base / name
        p.parent.mkdir(exist_ok=True); p.write_text("x")
        with pytest.raises(RuntimeError, match="그림·영상만"):
            card_host.publish([str(p)], str(base))


def test_token_never_appears_in_errors_or_args(host, monkeypatch, tmp_path):
    base, _ = host
    p = base / "cards" / "a.png"; p.write_bytes(b"A")
    monkeypatch.setattr(card_host, "_remote", lambda: str(tmp_path / "none.git"))
    with pytest.raises(RuntimeError) as e:
        card_host.publish([str(p)], str(base))
    assert "secret-token-value" not in str(e.value)
    assert "CARDS_TOKEN" not in card_host._git_env()


def test_private_image_is_reported(monkeypatch):
    class R:
        status_code = 404
        def close(self): pass
    monkeypatch.setattr(card_host.requests, "get", lambda *a, **k: R())
    with pytest.raises(RuntimeError, match="열리지 않습니다"):
        card_host.wait_public("https://x/1.png", seconds=0)


def test_auto_post_uses_card_repo_only_with_token(monkeypatch):
    m = real_auto_post()
    monkeypatch.delenv("DRY_RUN", raising=False)
    root = os.path.dirname(os.path.abspath(m.__file__))
    raw = "https://raw.githubusercontent.com/sodamsam/sodam-cards/abc/cards/r.mp4"
    monkeypatch.setattr(card_host, "publish", lambda paths, base: [raw] if base == root else pytest.fail(base))
    monkeypatch.setenv("CARDS_TOKEN", "t")
    assert m._publish_card_files([os.path.join(root, "cards", "r.mp4")]) == [raw]
    assert m._publish_video_file(os.path.join(root, "cards", "r.mp4")) == [
        "https://cdn.jsdelivr.net/gh/sodamsam/sodam-cards@abc/cards/r.mp4", raw]

    monkeypatch.delenv("CARDS_TOKEN")           # 토큰이 없으면 예전 방식 그대로
    calls = []
    class Done: returncode, stdout = 1, ""
    monkeypatch.setattr(m.subprocess, "run", lambda a, **k: calls.append(a) or Done())
    monkeypatch.setattr(m.time, "sleep", lambda s: None)
    monkeypatch.setenv("GITHUB_REPOSITORY", "o/r"); monkeypatch.setenv("GITHUB_REF_NAME", "main")
    assert m._publish_card_files([os.path.join(root, "cards", "r.png")]) == ["https://raw.githubusercontent.com/o/r/main/cards/r.png"]
    assert ("git", "push", "origin", "main") in calls


def test_dry_run_never_publishes(monkeypatch):
    m = real_auto_post()
    monkeypatch.setenv("CARDS_TOKEN", "t"); monkeypatch.setenv("DRY_RUN", "yes")
    monkeypatch.setattr(card_host, "publish", lambda *a: pytest.fail("미리보기에서 올리면 안 된다"))
    root = os.path.dirname(os.path.abspath(m.__file__))
    assert m._publish_card_files([os.path.join(root, "previews", "x.png")]) == ["previews/x.png"]
