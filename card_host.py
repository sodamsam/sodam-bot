# -*- coding: utf-8 -*-
"""카드 그림·영상만 두는 공개 저장소(sodam-cards)에 파일을 올리고 공개 주소를 돌려준다.

스레드·인스타는 그림을 공개 주소에서 가져간다. 소담봇 저장소를 비공개로 두려면 그림만 따로 공개해야 한다.
  - GitHub Actions: Secret CARDS_TOKEN(sodam-cards 내용 쓰기 권한만)이 있으면 이 방식을 쓴다.
  - 내 PC(소담 허브): 토큰 없이 PC에 저장된 GitHub 로그인을 쓴다.
토큰은 명령줄이나 주소에 넣지 않고 환경 변수로만 git에 넘긴다(오류 메시지에 찍히지 않게).
"""
import base64
import os
import shutil
import subprocess
import tempfile
import time

import requests

DEFAULT_REPO = "sodamsam/sodam-cards"
ALLOWED = (".png", ".jpg", ".jpeg", ".mp4")   # 공개 저장소에는 그림과 영상만 올린다


def repo_name():
    return os.environ.get("CARDS_REPO", "").strip() or DEFAULT_REPO


def token():
    return os.environ.get("CARDS_TOKEN", "").strip()


def enabled():
    return bool(token())


def _git_env():
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0")
    env.pop("CARDS_TOKEN", None)
    if token():
        basic = base64.b64encode(f"x-access-token:{token()}".encode()).decode()
        env.update(GIT_CONFIG_COUNT="2",
                   GIT_CONFIG_KEY_0="http.https://github.com/.extraheader",
                   GIT_CONFIG_VALUE_0=f"AUTHORIZATION: basic {basic}",
                   GIT_CONFIG_KEY_1="credential.helper", GIT_CONFIG_VALUE_1="")
    return env


def _git(cwd, *args, check=True):
    r = subprocess.run(["git", *args], cwd=cwd, env=_git_env(), capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=180)
    if check and r.returncode != 0:
        raise RuntimeError(f"그림 저장소 git {args[0]} 실패: {(r.stderr or r.stdout).strip()[:300]}")
    return r


def _remote():
    return f"https://github.com/{repo_name()}.git"


def wait_public(url, seconds=60):
    """로그인 없이 열리는지 확인한다. 안 열리면 스레드·인스타도 못 가져가므로 오류를 낸다."""
    deadline = time.time() + seconds
    status = ""
    while True:
        try:
            r = requests.get(url, timeout=15, stream=True)
            status = r.status_code
            r.close()
            if status == 200:
                return
        except requests.RequestException as e:
            status = type(e).__name__
        if time.time() >= deadline:
            raise RuntimeError(f"그림이 공개 주소에서 열리지 않습니다({status}): {url}")
        time.sleep(3)


def publish(local_paths, base_dir):
    """base_dir 기준 위치 그대로 올리고, 커밋 번호로 고정한 주소 목록을 같은 순서로 돌려준다."""
    rels = []
    for p in local_paths:
        rel = os.path.relpath(p, base_dir).replace(os.sep, "/")
        if not rel.startswith("cards/") or not rel.lower().endswith(ALLOWED):
            raise RuntimeError(f"공개 저장소에는 cards 폴더의 그림·영상만 올립니다: {rel}")
        rels.append(rel)
    with tempfile.TemporaryDirectory(prefix="sodam-cards-", ignore_cleanup_errors=True) as tmp:
        _git(tmp, "clone", "--quiet", "--depth", "1", _remote(), "repo")
        work = os.path.join(tmp, "repo")
        for p, rel in zip(local_paths, rels):
            dst = os.path.join(work, *rel.split("/"))
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.copyfile(p, dst)
        _git(work, "config", "user.name", "auto-post-bot")
        _git(work, "config", "user.email", "bot@users.noreply.github.com")
        _git(work, "add", "--", *rels)
        # 같은 그림이 이미 있으면(다시 실행) 새로 올릴 것 없이 지금 커밋 주소를 쓴다
        if _git(work, "diff", "--cached", "--quiet", check=False).returncode != 0:
            _git(work, "commit", "--quiet", "-m", "카드 그림 추가")
            for attempt in range(3):
                if _git(work, "push", "--quiet", "origin", "HEAD", check=(attempt == 2)).returncode == 0:
                    break
                _git(work, "pull", "--quiet", "--rebase")
        sha = _git(work, "rev-parse", "HEAD").stdout.strip()
    urls = [f"https://raw.githubusercontent.com/{repo_name()}/{sha}/{rel}" for rel in rels]
    wait_public(urls[-1])
    print(f"[카드] 그림 저장소에 {len(urls)}개 공개 완료 → {urls[0]}")
    return urls


def jsdelivr_url(raw_url):
    """이 모듈이 만든 주소를 jsDelivr 주소로 바꾼다(영상 형식으로 내려줘서 인스타가 잘 받는다)."""
    owner, repo, sha, rel = raw_url.split("raw.githubusercontent.com/", 1)[1].split("/", 3)
    return f"https://cdn.jsdelivr.net/gh/{owner}/{repo}@{sha}/{rel}"
