"""설정, 상태 저장, 시간 계산 등 공통 기능."""
from __future__ import annotations

import json
import logging
import os
from datetime import datetime, time, timedelta
from pathlib import Path
from urllib.parse import quote
from zoneinfo import ZoneInfo

import yaml

ROOT = Path(__file__).resolve().parent.parent
KST = ZoneInfo("Asia/Seoul")
NY = ZoneInfo("America/New_York")
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"

log = logging.getLogger("stockalert")


# ── 설정 ────────────────────────────────────────────────────
def load_config(path: Path | None = None) -> dict:
    path = path or ROOT / "config.yaml"
    with open(path, encoding="utf-8") as f:
        cfg = yaml.safe_load(f) or {}
    # 관심종목은 비공개: GitHub Secret STOCKS_YAML → 없으면 로컬 stocks.yaml
    raw = os.environ.get("STOCKS_YAML", "").strip()
    if not raw and (ROOT / "stocks.yaml").exists():
        raw = (ROOT / "stocks.yaml").read_text(encoding="utf-8")
    if raw:
        cfg.update({k: v for k, v in (yaml.safe_load(raw) or {}).items() if k in ("kr_stocks", "us_stocks")})
    cfg.setdefault("kr_stocks", [])
    cfg.setdefault("us_stocks", [])
    for s in cfg["kr_stocks"]:
        s["code"] = str(s["code"]).zfill(6)
        s["market"] = "kr"
        s["id"] = s["code"]
        s.setdefault("aliases", [])
    for s in cfg["us_stocks"]:
        s["ticker"] = str(s["ticker"]).upper()
        s["market"] = "us"
        s["id"] = s["ticker"]
        s.setdefault("name", s["ticker"])
        s.setdefault("aliases", [])
    return cfg


def env(name: str) -> str | None:
    v = os.environ.get(name, "").strip()
    return v or None


def site_url() -> str:
    """리포트 사이트 주소 (GitHub Pages). 예: https://owner.github.io/repo"""
    if env("SITE_URL"):
        return env("SITE_URL").rstrip("/")
    repo = env("GITHUB_REPOSITORY")  # owner/repo (Actions가 자동으로 넣어줌)
    if repo:
        owner, name = repo.split("/", 1)
        if name.lower() == f"{owner.lower()}.github.io":
            return f"https://{owner.lower()}.github.io"
        return f"https://{owner.lower()}.github.io/{name}"
    return "https://example.github.io/stock-alert"


def go(url: str) -> str:
    """카카오는 등록한 도메인 링크만 열어주므로, 모든 링크를 내 사이트의 go.html을 거쳐 이동시킨다."""
    return f"{site_url()}/go.html?u={quote(url, safe='')}"


# ── 로그 가리기 (공개 저장소의 Actions 로그에 종목명이 남지 않게) ──
class _Redact:
    def __init__(self, stream, words: list[str]):
        self.stream = stream
        self.words = sorted({w for w in words if w and len(w) >= 2}, key=len, reverse=True)

    def write(self, s):
        for w in self.words:
            s = s.replace(w, "***")
        return self.stream.write(s)

    def __getattr__(self, name):
        return getattr(self.stream, name)


def redact_output(cfg: dict) -> None:
    """GitHub Actions에서 실행될 때 화면 출력(로그)에서 종목명·코드·티커를 ***로 바꾼다."""
    import sys
    if not env("GITHUB_ACTIONS"):
        return
    words: list[str] = []
    for s in cfg["kr_stocks"] + cfg["us_stocks"]:
        words += [s.get("name"), s.get("name_ko"), s.get("code"), s.get("ticker"), *s.get("aliases", [])]
    words = [str(w) for w in words if w]
    words += [quote(w, safe="") for w in words] + [quote(w + " ", safe="")[:-3] for w in words]
    words += [quote(f'"{w}" stock', safe="") for w in words]
    sys.stdout = _Redact(sys.stdout, words)
    sys.stderr = _Redact(sys.stderr, words)
    for h in logging.getLogger().handlers:
        if hasattr(h, "setStream"):
            h.setStream(sys.stderr)


# ── 상태 (보낸 뉴스, 오늘 울린 알림 단계 등) ────────────────
STATE_PATH = ROOT / "state" / "state.json"


def load_state() -> dict:
    if STATE_PATH.exists():
        try:
            return json.loads(STATE_PATH.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            log.warning("state.json 을 읽지 못해 새로 시작합니다")
    return {}


def save_state(state: dict) -> None:
    STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    STATE_PATH.write_text(json.dumps(state, ensure_ascii=False, indent=1), encoding="utf-8")


def prune_state(state: dict) -> None:
    """오래된 기록 정리 (3일 지난 뉴스, 지난 날짜의 알림 기록)."""
    cutoff = (now_kst() - timedelta(days=3)).timestamp()
    seen = state.get("seen", {})
    state["seen"] = {k: v for k, v in seen.items() if v.get("t", 0) >= cutoff}
    for key in ("alerts_kr", "alerts_us"):
        days = state.get(key, {})
        if len(days) > 3:
            for d in sorted(days)[:-3]:
                days.pop(d, None)


# ── 시간 ────────────────────────────────────────────────────
def now_kst() -> datetime:
    if env("FAKE_NOW"):  # 테스트용: FAKE_NOW=2026-12-01T10:00 (한국시간)
        return datetime.fromisoformat(env("FAKE_NOW")).replace(tzinfo=KST)
    return datetime.now(KST)


def _between(t: time, start: time, end: time) -> bool:
    if start <= end:
        return start <= t < end
    return t >= start or t < end


def kr_market_open(now: datetime | None = None) -> bool:
    n = (now or now_kst()).astimezone(KST)
    return n.weekday() < 5 and _between(n.time(), time(9, 0), time(15, 35))


def us_market_open(now: datetime | None = None) -> bool:
    n = (now or now_kst()).astimezone(NY)
    return n.weekday() < 5 and _between(n.time(), time(9, 30), time(16, 5))


def kr_news_window(now: datetime | None = None) -> bool:
    """국내 뉴스·공시를 확인하는 시간: 평일 07:00~20:00 (한국시간)"""
    n = (now or now_kst()).astimezone(KST)
    return n.weekday() < 5 and _between(n.time(), time(7, 0), time(20, 0))


def us_news_window(now: datetime | None = None) -> bool:
    """해외 뉴스·공시를 확인하는 시간: 평일 04:00~20:00 (뉴욕시간, 프리·애프터마켓 포함)"""
    n = (now or now_kst()).astimezone(NY)
    return n.weekday() < 5 and _between(n.time(), time(4, 0), time(20, 0))


def in_quiet_hours(cfg: dict, now: datetime | None = None) -> bool:
    q = cfg.get("quiet_hours") or {}
    if not q.get("start") or not q.get("end"):
        return False
    s = time.fromisoformat(q["start"])
    e = time.fromisoformat(q["end"])
    return _between((now or now_kst()).astimezone(KST).time(), s, e)


def us_trade_date(now: datetime | None = None) -> str:
    return (now or now_kst()).astimezone(NY).strftime("%Y-%m-%d")


def kr_trade_date(now: datetime | None = None) -> str:
    return (now or now_kst()).astimezone(KST).strftime("%Y-%m-%d")


# ── 표시 ────────────────────────────────────────────────────
def fmt_price(v: float | None, market: str) -> str:
    if v is None:
        return "-"
    if market == "kr":
        return f"{v:,.0f}"
    return f"${v:,.2f}"


def fmt_pct(v: float | None) -> str:
    if v is None:
        return "-"
    arrow = "▲" if v > 0 else ("▼" if v < 0 else "-")
    return f"{arrow}{abs(v):.2f}%"


def cut(text: str, n: int) -> str:
    text = " ".join(str(text).split())
    return text if len(text) <= n else text[: n - 1] + "…"
