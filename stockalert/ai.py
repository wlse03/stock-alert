"""(선택) Claude로 '왜 움직였는지' 한 줄 요약. ANTHROPIC_API_KEY가 없으면 아무것도 하지 않는다."""
from __future__ import annotations

import requests

from .common import env, log


def enabled(cfg: dict) -> bool:
    return bool(env("ANTHROPIC_API_KEY")) and (cfg.get("ai_summary") or {}).get("enabled", False)


def why_moved(cfg: dict, name: str, pct: float, headlines: list[str]) -> str | None:
    if not enabled(cfg) or not headlines:
        return None
    model = (cfg.get("ai_summary") or {}).get("model", "claude-haiku-5-5")
    lines = "\n".join(f"- {h}" for h in headlines[:10])
    prompt = (
        f"종목 '{name}'의 주가가 전일 대비 {pct:+.2f}% 움직였습니다. 아래는 최근 관련 기사 제목입니다.\n{lines}\n\n"
        "기사 제목만 근거로, 주가가 움직인 이유로 보이는 것을 한국어 한 문장(60자 이내)으로 요약하세요. "
        "추측이나 투자 조언은 하지 말고, 관련 근거가 없으면 '관련 뉴스에서 뚜렷한 이유를 찾지 못함'이라고만 쓰세요. "
        "요약 문장만 출력하세요."
    )
    try:
        r = requests.post(
            "https://api.anthropic.com/v1/messages",
            headers={"x-api-key": env("ANTHROPIC_API_KEY"), "anthropic-version": "2023-06-01",
                     "content-type": "application/json"},
            json={"model": model, "max_tokens": 150, "messages": [{"role": "user", "content": prompt}]},
            timeout=30,
        )
        r.raise_for_status()
        text = "".join(b.get("text", "") for b in r.json().get("content", []) if b.get("type") == "text")
        return text.strip() or None
    except Exception as e:  # noqa: BLE001
        log.warning("AI 요약 실패: %s", e)
        return None
