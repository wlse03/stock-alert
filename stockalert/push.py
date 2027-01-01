"""휴대폰 푸시 알림 (ntfy 앱).

카카오 '나에게 보내기'는 알림이 울리지 않아서, 카톡을 보낼 때 ntfy로 '초인종'을 한 번 울린다.
- 한 번 실행에 푸시는 최대 1개 (여러 알림은 한 개로 묶음)
- 기본은 종목명 없이 보냄 (push.show_detail: true 로 바꾸면 종목명 포함)
- 누르면 카카오톡이 열림
GitHub Secret NTFY_TOPIC 이 없으면 아무것도 하지 않는다.
"""
from __future__ import annotations

import requests

from .common import env, log

EVENTS: list[dict] = []

KIND = {  # 종류: (제목, 우선순위 1~5, 이모지 태그)
    "urgent": ("긴급! 관심종목 급등락", 5, "rotating_light"),
    "price": ("관심종목 급등락 알림", 4, "rotating_light"),
    "disclosure": ("관심종목 공시", 4, "loudspeaker"),
    "news": ("관심종목 새 소식", 3, "newspaper"),
    "report": ("관심종목 브리핑 도착", 3, "chart_with_upwards_trend"),
}


def add(kind: str, detail: str) -> None:
    """kind: urgent / price / disclosure / news / report, detail: 종목명이 들어간 설명 (show_detail일 때만 표시)"""
    EVENTS.append({"kind": kind, "detail": detail})


def notice(title: str, body: str) -> bool:
    """시스템 안내를 바로 보낸다 (이벤트 설정과 무관). 보냈으면 True."""
    topic = env("NTFY_TOPIC")
    if not topic:
        return False
    try:
        r = requests.post(env("NTFY_SERVER") or "https://ntfy.sh", timeout=10,
                          json={"topic": topic, "title": f"⚠️ {title}", "message": body, "priority": 4,
                                "tags": ["warning"]})
        r.raise_for_status()
        return True
    except Exception as e:  # noqa: BLE001
        log.warning("휴대폰 안내 푸시 실패: %s", e)
        return False


def flush(cfg: dict, dry_run: bool = False) -> None:
    pc = cfg.get("push") or {}
    topic = env("NTFY_TOPIC")
    events = [e for e in EVENTS if e["kind"] in pc.get("events", list(KIND))]
    EVENTS.clear()
    if not events or not pc.get("enabled", True):
        return
    if not topic and not dry_run:
        return
    order = list(KIND)
    top = min(events, key=lambda e: order.index(e["kind"]))
    title, prio, tag = KIND[top["kind"]]
    if pc.get("show_detail", False):
        body = "\n".join(e["detail"] for e in events[:6])
    else:
        counts = {}
        for e in events:
            counts[KIND[e["kind"]][0]] = counts.get(KIND[e["kind"]][0], 0) + 1
        body = " · ".join(f"{k} {v}건" for k, v in counts.items()) + "\n카카오톡에서 확인하세요"
    msg = {"topic": topic or "(dry-run)", "title": f"📈 {title}", "message": body, "priority": prio,
           "tags": [tag], "click": "kakaotalk://"}
    if dry_run or not topic:
        print(f"\n───── [휴대폰 푸시 미리보기] ─────\n{msg['title']}\n{msg['message']}")
        return
    try:
        r = requests.post(env("NTFY_SERVER") or "https://ntfy.sh", json=msg, timeout=10)
        r.raise_for_status()
        log.info("휴대폰 푸시 전송 (%d건 묶음)", len(events))
    except Exception as e:  # noqa: BLE001
        log.warning("휴대폰 푸시 실패: %s", e)
