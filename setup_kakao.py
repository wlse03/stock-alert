"""카카오 토큰 처음 발급 (내 PC에서 한 번만 실행).

  python setup_kakao.py

1) REST API 키 입력 → 2) 브라우저에서 카카오 로그인·동의 → 3) 토큰 자동 발급
4) 테스트 메시지 전송 → 5) (gh CLI가 있으면) GitHub Secret 자동 등록
외부 패키지 없이 파이썬 기본 기능만 사용합니다.
"""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
import urllib.parse
import urllib.request
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer

PORT = 8080
REDIRECT = f"http://localhost:{PORT}/callback"


def post(url: str, data: dict, headers: dict | None = None) -> dict:
    req = urllib.request.Request(url, data=urllib.parse.urlencode(data).encode(), headers=headers or {})
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        sys.exit(f"\n❌ 요청 실패 ({e.code}): {e.read().decode(errors='replace')}")


def wait_for_code() -> str:
    box: dict = {}

    class H(BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            box["code"] = (q.get("code") or [None])[0]
            box["error"] = (q.get("error_description") or q.get("error") or [None])[0]
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            msg = "✅ 완료! 이 창을 닫고 터미널로 돌아가세요." if box["code"] else f"❌ 실패: {box['error']}"
            self.wfile.write(f"<h2 style='font-family:sans-serif'>{msg}</h2>".encode())

        def log_message(self, *a):
            pass

    srv = HTTPServer(("localhost", PORT), H)
    while "code" not in box:
        srv.handle_request()
    if not box["code"]:
        sys.exit(f"❌ 카카오 로그인 실패: {box['error']}")
    return box["code"]


def main() -> None:
    print("=== 카카오톡 알림 토큰 발급 ===\n")
    print(f"※ Kakao Developers > 내 앱 > 카카오 로그인 > Redirect URI 에 {REDIRECT} 가 등록돼 있어야 합니다.\n")
    key = input("REST API 키: ").strip()
    secret = input("Client Secret (사용 안 하면 그냥 Enter): ").strip()

    auth = ("https://kauth.kakao.com/oauth/authorize?" + urllib.parse.urlencode(
        {"client_id": key, "redirect_uri": REDIRECT, "response_type": "code", "scope": "talk_message"}))
    print("\n브라우저에서 카카오 로그인 후 '카카오톡 메시지 전송'에 동의해 주세요.")
    print(f"(브라우저가 안 열리면 이 주소를 직접 여세요)\n{auth}\n")
    webbrowser.open(auth)
    code = wait_for_code()

    data = {"grant_type": "authorization_code", "client_id": key, "redirect_uri": REDIRECT, "code": code}
    if secret:
        data["client_secret"] = secret
    tok = post("https://kauth.kakao.com/oauth/token", data)
    refresh = tok["refresh_token"]
    print("✅ 토큰 발급 완료")

    tpl = {"object_type": "text", "text": "✅ 관심종목 알림: 카카오톡 연결 성공!",
           "link": {"web_url": "https://developers.kakao.com", "mobile_web_url": "https://developers.kakao.com"}}
    res = post("https://kapi.kakao.com/v2/api/talk/memo/default/send",
               {"template_object": json.dumps(tpl, ensure_ascii=False)},
               {"Authorization": f"Bearer {tok['access_token']}"})
    print("✅ 테스트 메시지 전송 완료 — 카카오톡 '나와의 채팅'을 확인하세요" if res.get("result_code") == 0
          else f"⚠️ 테스트 메시지 실패: {res}")

    secrets = {"KAKAO_REST_API_KEY": key, "KAKAO_REFRESH_TOKEN": refresh}
    if secret:
        secrets["KAKAO_CLIENT_SECRET"] = secret

    if shutil.which("gh"):
        repo = input("\nGitHub 저장소 이름을 입력하면 Secret을 자동 등록합니다 (예: myid/stock-alert, 건너뛰려면 Enter): ").strip()
        if repo:
            for k, v in secrets.items():
                subprocess.run(["gh", "secret", "set", k, "--repo", repo], input=v.encode(), check=True)
            print("✅ GitHub Secret 등록 완료")
            return
    print("\n아래 값을 GitHub 저장소 > Settings > Secrets and variables > Actions > New repository secret 에 등록하세요:\n")
    for k, v in secrets.items():
        print(f"  {k} = {v}")
    print("\n(이 값들은 비밀번호처럼 다루고, 다른 사람에게 보여주지 마세요)")


if __name__ == "__main__":
    main()
