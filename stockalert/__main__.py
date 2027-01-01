"""실행 방법

  python -m stockalert report kr     # 아침 국내 리포트
  python -m stockalert report us     # 저녁 해외 리포트
  python -m stockalert watch         # 장중 감시 (급등락 + 새 소식)
  python -m stockalert test          # 카카오톡 테스트 메시지
  python -m stockalert urgent-test   # 긴급 알림 + 원인 리포트 테스트

  --dry-run : 카톡을 보내지 않고 화면에 출력
  --force   : (watch) 장 시간이 아니어도 강제로 실행
"""
from __future__ import annotations

import argparse
import logging
import sys

from .common import env, now_kst, load_config, redact_output, load_state, prune_state, save_state, site_url
from . import push
from .kakao import NEW_TOKEN_FILE, Kakao


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", datefmt="%H:%M:%S")
    logging.getLogger("yfinance").setLevel(logging.CRITICAL)

    p = argparse.ArgumentParser(prog="stockalert")
    p.add_argument("command", choices=["report", "watch", "test", "urgent-test"])
    p.add_argument("market", nargs="?", choices=["kr", "us"])
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--force", action="store_true")
    a = p.parse_args()

    cfg = load_config()
    redact_output(cfg)
    state = load_state()
    kakao = Kakao(dry_run=a.dry_run)

    if a.command == "test":
        from .report import ensure_site
        ensure_site()
        kakao.text("✅ 관심종목 알림 연결 성공!\n버튼을 눌러 리포트 사이트가 열리는지 확인하세요.",
                   f"{site_url()}/index.html#{env('REPORT_KEY') or ''}", "리포트 사이트 열기")
        names = ", ".join(s["name"] for s in cfg["kr_stocks"] + cfg["us_stocks"])
        push.add("report", f"✅ 연결 테스트\n감시 중: {names}")
    elif a.command == "urgent-test":
        from .urgent import run_test
        run_test(cfg, state, kakao)
    elif a.command == "report":
        if not a.market:
            p.error("report 뒤에 kr 또는 us 를 입력하세요")
        from .report import run_report
        run_report(a.market, cfg, state, kakao)
    else:
        from .watch import run_watch
        run_watch(cfg, state, kakao, force=a.force)

    # 새 리프레시 토큰을 받았는데 자동 저장(GH_PAT)이 없으면 카톡으로 알려주기
    today = now_kst().strftime("%Y-%m-%d")
    if NEW_TOKEN_FILE.exists() and not env("GH_PAT") and not kakao.dry_run and state.get("token_reminded") != today:
        state["token_reminded"] = today  # 하루 한 번만
        kakao.text("⚠️ 카카오 토큰 갱신 필요\n약 한 달 안에 README의 '토큰 다시 발급'을 진행해 주세요. "
                   "(GH_PAT를 등록하면 자동으로 처리됩니다)", f"{site_url()}/index.html", "리포트 사이트")

    # 카카오 로그인이 풀렸으면 휴대폰 푸시로 알려주기 (하루 한 번). 다른 알림은 푸시로 계속 간다.
    if kakao.need_login and state.get("login_reminded") != today:
        if push.notice("카카오 재로그인 필요", "카카오 연결이 끊겨 카톡을 보내지 못하고 있습니다.\n"
                       "PC에서 setup_kakao.py를 다시 실행해 주세요."):
            state["login_reminded"] = today

    push.flush(cfg, dry_run=a.dry_run)
    prune_state(state)
    save_state(state)
    if a.command in ("test", "urgent-test") and kakao.failed:
        return 1  # 연결 테스트는 카톡이 안 가면 실패로 표시
    if kakao.need_login and not env("NTFY_TOPIC"):
        return 1  # 푸시로 알릴 방법이 없으면 GitHub 실패 메일로라도 알림
    return 0


if __name__ == "__main__":
    sys.exit(main())
