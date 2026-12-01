"""카카오 토큰 발급 (내 PC에서 한 번만 실행). 토큰이 만료됐을 때 다시 실행해도 됩니다.

  python setup_kakao.py

브라우저에 http://localhost:8080 이 열리면:
1) REST API 키 입력 → 2) 카카오 로그인·동의 → 3) 토큰 자동 발급
4) 카톡 테스트 메시지 전송 → 5) GitHub Secret 자동 등록 (gh CLI 로그인 필요)
키는 이 PC의 브라우저와 GitHub Secret으로만 전달되고, 파일이나 화면 로그에 남지 않습니다.
외부 패키지 없이 파이썬 기본 기능만 사용합니다.
"""
from __future__ import annotations

import html
import json
import sys
import secrets as pysecrets
import shutil
import subprocess
import threading
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer

PORT = 8080
BASE = f"http://localhost:{PORT}"
REDIRECT = f"{BASE}/callback"
STATE: dict = {"nonce": pysecrets.token_urlsafe(16)}


def default_repo() -> str:
    try:
        url = subprocess.run(["git", "remote", "get-url", "origin"], capture_output=True, text=True,
                             cwd=__import__("os").path.dirname(__import__("os").path.abspath(__file__))).stdout.strip()
        if "github.com" in url:
            return url.split("github.com")[-1].lstrip(":/").removesuffix(".git")
    except Exception:  # noqa: BLE001
        pass
    return ""


def post(url: str, data: dict, headers: dict | None = None) -> tuple[int, dict]:
    req = urllib.request.Request(url, data=urllib.parse.urlencode(data).encode(), headers=headers or {})
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read())
        except Exception:  # noqa: BLE001
            return e.code, {"error": str(e)}


STYLE = ("<meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'>"
         "<style>body{font-family:-apple-system,'Malgun Gothic',sans-serif;max-width:520px;margin:40px auto;padding:0 16px;"
         "line-height:1.6}input{width:100%;padding:10px;margin:4px 0 14px;font-size:15px;box-sizing:border-box}"
         "button{padding:12px 18px;font-size:16px;background:#fee500;border:0;border-radius:8px;cursor:pointer}"
         "small{color:#666}.ok{color:#0a7d32}.bad{color:#c62828}</style>")


def form_page() -> str:
    return (f"<!doctype html><html><head>{STYLE}<title>카카오 연결</title></head><body>"
            "<h2>📈 관심종목 알림 – 카카오 연결</h2>"
            "<form method='post' action='/start'>"
            "<label>REST API 키 <small>(Kakao Developers → 내 앱 → 앱 키)</small></label>"
            "<input name='key' required autocomplete='off'>"
            "<label>Client Secret <small>(보안 메뉴에서 켰을 때만, 아니면 비워두기)</small></label>"
            "<input name='secret' autocomplete='off'>"
            "<label>GitHub 저장소 <small>(Secret을 자동 등록할 곳)</small></label>"
            f"<input name='repo' value='{html.escape(default_repo())}'>"
            f"<input type='hidden' name='nonce' value='{STATE['nonce']}'>"
            "<button>카카오 로그인하고 연결하기</button></form></body></html>")


def result_page(lines: list[str]) -> str:
    return f"<!doctype html><html><head>{STYLE}<title>결과</title></head><body><h2>결과</h2>{''.join(lines)}</body></html>"


def finish(code: str) -> list[str]:
    out: list[str] = []
    data = {"grant_type": "authorization_code", "client_id": STATE["key"], "redirect_uri": REDIRECT, "code": code}
    if STATE.get("secret"):
        data["client_secret"] = STATE["secret"]
    st, tok = post("https://kauth.kakao.com/oauth/token", data)
    if st != 200 or "refresh_token" not in tok:
        return [f"<p class=bad>❌ 토큰 발급 실패: {html.escape(json.dumps(tok, ensure_ascii=False))}</p>",
                "<p>REST API 키, Client Secret, Redirect URI 등록을 확인하고 setup_kakao.py를 다시 실행하세요.</p>"]
    out.append("<p class=ok>✅ 카카오 토큰 발급 완료</p>")

    tpl = {"object_type": "text", "text": "✅ 관심종목 알림: 카카오톡 연결 성공!",
           "link": {"web_url": "https://developers.kakao.com", "mobile_web_url": "https://developers.kakao.com"}}
    st, res = post("https://kapi.kakao.com/v2/api/talk/memo/default/send",
                   {"template_object": json.dumps(tpl, ensure_ascii=False)},
                   {"Authorization": f"Bearer {tok['access_token']}"})
    out.append("<p class=ok>✅ 카톡 '나와의 채팅'으로 테스트 메시지를 보냈습니다</p>" if res.get("result_code") == 0
               else f"<p class=bad>⚠️ 테스트 메시지 실패: {html.escape(json.dumps(res, ensure_ascii=False))}</p>"
                    "<p>동의항목에서 '카카오톡 메시지 전송'이 켜져 있는지 확인하세요.</p>")

    secrets = {"KAKAO_REST_API_KEY": STATE["key"], "KAKAO_REFRESH_TOKEN": tok["refresh_token"]}
    if STATE.get("secret"):
        secrets["KAKAO_CLIENT_SECRET"] = STATE["secret"]
    repo = STATE.get("repo")
    if repo and shutil.which("gh"):
        failed = []
        for k, v in secrets.items():
            r = subprocess.run(["gh", "secret", "set", k, "--repo", repo], input=v.encode(), capture_output=True)
            if r.returncode != 0:
                failed.append(k)
        if not failed:
            out.append(f"<p class=ok>✅ GitHub Secret 등록 완료 ({html.escape(repo)}): {', '.join(secrets)}</p>"
                       "<p>이 창을 닫아도 됩니다. 🎉</p>")
            return out
        out.append(f"<p class=bad>⚠️ GitHub Secret 자동 등록 실패: {', '.join(failed)}</p>")
    out.append("<p>아래 값을 GitHub 저장소 → Settings → Secrets and variables → Actions 에 직접 등록하세요. "
               "(비밀번호처럼 다루세요)</p><pre>" +
               "\n".join(f"{k} = {html.escape(v)}" for k, v in secrets.items()) + "</pre>")
    return out


class Handler(BaseHTTPRequestHandler):
    def _send(self, body: str, status: int = 200, location: str | None = None):
        self.send_response(status)
        if location:
            self.send_header("Location", location)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body.encode())

    def do_GET(self):  # noqa: N802
        u = urllib.parse.urlparse(self.path)
        if u.path == "/":
            return self._send(form_page())
        if u.path == "/callback":
            q = urllib.parse.parse_qs(u.query)
            if (q.get("state") or [""])[0] != STATE["nonce"] or "key" not in STATE:
                return self._send(result_page(["<p class=bad>잘못된 요청입니다. 처음부터 다시 해주세요.</p>"]), 400)
            if "code" not in q:
                err = (q.get("error_description") or q.get("error") or ["취소됨"])[0]
                return self._send(result_page([f"<p class=bad>❌ 카카오 로그인 실패: {html.escape(err)}</p>"]))
            self._send(result_page(finish(q["code"][0])))
            print("완료! 결과는 브라우저 화면을 확인하세요.")
            threading.Thread(target=self.server.shutdown, daemon=True).start()
            return
        self._send("not found", 404)

    def do_POST(self):  # noqa: N802
        if self.path != "/start":
            return self._send("not found", 404)
        n = int(self.headers.get("Content-Length", 0))
        f = {k: v[0].strip() for k, v in urllib.parse.parse_qs(self.rfile.read(n).decode()).items()}
        if f.get("nonce") != STATE["nonce"] or not f.get("key"):
            return self._send(result_page(["<p class=bad>잘못된 요청입니다.</p>"]), 400)
        STATE.update(key=f["key"], secret=f.get("secret", ""), repo=f.get("repo", ""))
        auth = "https://kauth.kakao.com/oauth/authorize?" + urllib.parse.urlencode(
            {"client_id": f["key"], "redirect_uri": REDIRECT, "response_type": "code", "scope": "talk_message",
             "state": STATE["nonce"]})
        self._send("", 302, auth)

    def log_message(self, *a):
        pass


def main() -> None:
    srv = HTTPServer(("localhost", PORT), Handler)
    print(f"브라우저에서 {BASE} 를 열어 진행하세요. (끝나면 자동으로 종료됩니다)")
    if "--no-browser" not in sys.argv:
        webbrowser.open(BASE)
    srv.serve_forever()


if __name__ == "__main__":
    main()
