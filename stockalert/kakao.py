"""카카오톡 '나에게 보내기'.

- 액세스 토큰은 실행할 때마다 리프레시 토큰으로 새로 받는다 (메시지를 보낼 때만).
- 카카오가 새 리프레시 토큰을 주면 .new_refresh_token 파일에 저장 → 워크플로가 GitHub Secret을 갱신.
- 모든 링크는 go()로 감싸서 내 GitHub Pages 도메인 하나만 카카오에 등록하면 되게 한다.
"""
from __future__ import annotations

import json
import time

import requests

from .common import ROOT, cut, env, go, log

TOKEN_URL = "https://kauth.kakao.com/oauth/token"
SEND_URL = "https://kapi.kakao.com/v2/api/talk/memo/default/send"
NEW_TOKEN_FILE = ROOT / ".new_refresh_token"


class KakaoError(RuntimeError):
    """카카오로 보낼 수 없는 상태 (토큰 만료, 접속 실패 등)."""


def _post(url: str, tries: int = 3, **kw) -> requests.Response:
    """접속 자체가 안 될 때만 다시 시도한다. 응답 대기 중 끊긴 경우는 이미 전송됐을 수 있어 재시도하지 않는다."""
    for i in range(tries):
        try:
            return requests.post(url, timeout=(10, 15), **kw)
        except requests.exceptions.ConnectTimeout as e:
            err = e
            log.warning("카카오 접속 시간 초과 (%d/%d)", i + 1, tries)
            if i + 1 < tries:
                time.sleep(3 * (i + 1))
        except requests.exceptions.RequestException as e:
            raise KakaoError(f"카카오 접속 실패: {type(e).__name__}") from e
    raise KakaoError("카카오 접속 시간 초과") from err


class Kakao:
    def __init__(self, dry_run: bool = False):
        self.dry_run = dry_run or not env("KAKAO_REST_API_KEY")
        if self.dry_run and not dry_run:
            log.warning("KAKAO_REST_API_KEY 가 없어 메시지를 화면에만 출력합니다 (dry-run)")
        self._token: str | None = None
        self._down: str | None = None  # 이번 실행에서 카카오를 쓸 수 없는 이유
        self.need_login = False  # 리프레시 토큰이 무효라 다시 로그인해야 함
        self.failed = 0
        self.sent = 0

    # ── 토큰 ──
    def _access_token(self) -> str:
        if self._token:
            return self._token
        data = {"grant_type": "refresh_token", "client_id": env("KAKAO_REST_API_KEY"),
                "refresh_token": env("KAKAO_REFRESH_TOKEN")}
        if env("KAKAO_CLIENT_SECRET"):
            data["client_secret"] = env("KAKAO_CLIENT_SECRET")
        r = _post(TOKEN_URL, data=data)
        if r.status_code != 200:
            self.need_login = "invalid_grant" in r.text
            raise KakaoError(f"카카오 토큰 갱신 실패 ({r.status_code}): {r.text}\n"
                               "→ 리프레시 토큰이 만료됐을 수 있습니다. README의 '토큰 다시 발급' 참고")
        body = r.json()
        if body.get("refresh_token"):
            NEW_TOKEN_FILE.write_text(body["refresh_token"], encoding="utf-8")
            log.info("새 리프레시 토큰을 받았습니다 (워크플로가 Secret을 갱신합니다)")
        self._token = body["access_token"]
        return self._token

    # ── 전송 ──
    def send(self, template: dict) -> None:
        if self.dry_run:
            print("\n───── [카카오톡 미리보기] ─────")
            print(template.get("text") or template.get("header_title"))
            for c in template.get("contents", []):
                print(f"  • {c['title']}  [{c['description']}]")
            btn = template.get("button_title") or (template.get("buttons") or [{}])[0].get("title")
            if btn:
                print(f"  ( {btn} )")
            self.sent += 1
            return
        if self._down:  # 이미 실패했으면 같은 실행에서 반복하지 않음
            self.failed += 1
            return
        try:
            token = self._access_token()
        except KakaoError as e:
            self._down = str(e)
            self.failed += 1
            log.error("%s", e)
            return
        try:
            r = _post(SEND_URL, headers={"Authorization": f"Bearer {token}"},
                      data={"template_object": json.dumps(template, ensure_ascii=False)})
        except KakaoError as e:
            self.failed += 1
            log.error("%s", e)
            return
        if r.status_code != 200 or r.json().get("result_code") != 0:
            self.failed += 1
            log.error("카카오 전송 실패 (%s): %s", r.status_code, r.text)
            return
        self.sent += 1

    def text(self, text: str, url: str, button: str = "자세히 보기") -> None:
        link = {"web_url": go(url), "mobile_web_url": go(url)}
        self.send({"object_type": "text", "text": cut_lines(text, 200), "link": link, "button_title": button})

    def items(self, header: str, header_url: str, items: list[dict], button: str | None = None,
              button_url: str | None = None) -> None:
        """뉴스/공시 목록. items: [{title, source, url}] → 3개씩 리스트 메시지로 전송."""
        if not items:
            return
        for i in range(0, len(items), 3):
            chunk = items[i:i + 3]
            h = header if i == 0 else f"{header} (계속)"
            if len(chunk) == 1:  # 리스트 템플릿은 2개 이상만 가능 → 1개는 텍스트로
                it = chunk[0]
                self.text(f"{h}\n\n• {it['title']} [{it['source']}]", it["url"], "기사 보기")
                continue
            tpl = {
                "object_type": "list",
                "header_title": cut(h, 60),
                "header_link": {"web_url": go(header_url), "mobile_web_url": go(header_url)},
                "contents": [{"title": cut(it["title"], 70), "description": cut(it["source"], 30),
                              "link": {"web_url": go(it["url"]), "mobile_web_url": go(it["url"])}}
                             for it in chunk],
            }
            if button and button_url:
                tpl["buttons"] = [{"title": button, "link": {"web_url": go(button_url),
                                                              "mobile_web_url": go(button_url)}}]
            self.send(tpl)


def cut_lines(text: str, n: int) -> str:
    """줄바꿈은 살리고 전체 길이만 n자로 자른다."""
    if len(text) <= n:
        return text
    lines, out = text.split("\n"), ""
    for ln in lines:
        if len(out) + len(ln) + 1 > n - 2:
            break
        out += ("\n" if out else "") + ln
    return out + "\n…"
