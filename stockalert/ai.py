"""(선택) Claude로 '왜 움직였는지' 요약. ANTHROPIC_API_KEY가 없으면 아무것도 하지 않는다."""
from __future__ import annotations

import requests

from .common import env, log


def enabled(cfg: dict) -> bool:
    return bool(env("ANTHROPIC_API_KEY")) and (cfg.get("ai_summary") or {}).get("enabled", False)


def _ask(cfg: dict, prompt: str, max_tokens: int) -> str | None:
    model = (cfg.get("ai_summary") or {}).get("model", "claude-haiku-5-5")
    try:
        r = requests.post(
            "https://api.anthropic.com/v1/messages",
            headers={"x-api-key": env("ANTHROPIC_API_KEY"), "anthropic-version": "2023-06-01",
                     "content-type": "application/json"},
            json={"model": model, "max_tokens": max_tokens, "messages": [{"role": "user", "content": prompt}]},
            timeout=30,
        )
        r.raise_for_status()
        text = "".join(b.get("text", "") for b in r.json().get("content", []) if b.get("type") == "text")
        return text.strip() or None
    except Exception as e:  # noqa: BLE001
        log.warning("AI 요약 실패: %s", e)
        return None


def why_moved(cfg: dict, name: str, pct: float, headlines: list[str]) -> str | None:
    if not enabled(cfg) or not headlines:
        return None
    lines = "\n".join(f"- {h}" for h in headlines[:10])
    prompt = (
        f"종목 '{name}'의 주가가 전일 대비 {pct:+.2f}% 움직였습니다. 아래는 최근 관련 기사 제목입니다.\n{lines}\n\n"
        "기사 제목만 근거로, 주가가 움직인 이유로 보이는 것을 한국어 한 문장(60자 이내)으로 요약하세요. "
        "추측이나 투자 조언은 하지 말고, 관련 근거가 없으면 '관련 뉴스에서 뚜렷한 이유를 찾지 못함'이라고만 쓰세요. "
        "요약 문장만 출력하세요."
    )
    return _ask(cfg, prompt, 150)


def explain(cfg: dict, name: str, pct: float, headlines: list[str], facts: list[str]) -> tuple[str | None, list[str]]:
    """긴급 리포트용: (한 줄 요약, 근거 목록). AI를 쓸 수 없으면 (None, [])."""
    if not enabled(cfg) or not (headlines or facts):
        return None, []
    news = "\n".join(f"- {h}" for h in headlines[:12]) or "- (없음)"
    data = "\n".join(f"- {f}" for f in facts) or "- (없음)"
    prompt = (
        f"종목 '{name}'의 주가가 전일 대비 {pct:+.2f}% 움직였습니다.\n\n"
        f"[최근 공시·기사 제목]\n{news}\n\n[시장 상황]\n{data}\n\n"
        "위 자료만 근거로 주가가 움직인 이유로 보이는 것을 한국어로 정리하세요.\n"
        "첫 줄: 한 문장 요약 (60자 이내)\n"
        "둘째 줄부터: '- '로 시작하는 근거 2~4개. 각각 어떤 기사나 상황이 근거인지 밝히세요.\n"
        "자료에 없는 내용은 쓰지 말고, 확실하지 않으면 '~로 보임'이라고 쓰세요. 매수·매도 의견은 쓰지 마세요. "
        "뚜렷한 이유가 없으면 첫 줄에 '관련 뉴스에서 뚜렷한 이유를 찾지 못함'이라고 쓰세요. "
        "제목이나 마크다운 강조 없이 이 형식만 출력하세요."
    )
    text = _ask(cfg, prompt, 700)
    lines = [ln.strip() for ln in (text or "").splitlines() if ln.strip()]
    if not lines:
        return None, []
    return lines[0].lstrip("-•# ").strip(), [ln.lstrip("-•* ").strip() for ln in lines[1:6]]
