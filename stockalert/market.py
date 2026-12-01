"""시세와 지표 수집.

- 국내: 네이버 증권 실시간 시세 + Yahoo Finance 1년 일봉(지표 계산용)
- 해외: Yahoo Finance (yfinance)
"""
from __future__ import annotations

import math
from datetime import datetime

import pandas as pd
import requests
import yfinance as yf

from .common import KST, NY, UA, log, now_kst

KR_INDICES = [("코스피", "^KS11"), ("코스닥", "^KQ11"), ("원/달러", "KRW=X"),
              ("S&P500 (전일)", "^GSPC"), ("나스닥 (전일)", "^IXIC"), ("반도체지수 SOX", "^SOX")]
US_INDICES = [("S&P500", "^GSPC"), ("나스닥", "^IXIC"), ("S&P 선물", "ES=F"), ("나스닥 선물", "NQ=F"),
              ("VIX 공포지수", "^VIX"), ("미 10년물 금리", "^TNX"), ("달러인덱스", "DX-Y.NYB"),
              ("원/달러", "KRW=X"), ("WTI 유가", "CL=F")]


def _num(s) -> float | None:
    if s is None:
        return None
    try:
        return float(str(s).replace(",", ""))
    except ValueError:
        return None


def _f(v) -> float | None:
    try:
        v = float(v)
        return None if math.isnan(v) else v
    except (TypeError, ValueError):
        return None


# ── 국내 실시간 시세 (네이버) ───────────────────────────────
def naver_quotes(codes: list[str]) -> dict[str, dict]:
    if not codes:
        return {}
    url = "https://polling.finance.naver.com/api/realtime/domestic/stock/" + ",".join(codes)
    try:
        r = requests.get(url, headers={"User-Agent": UA}, timeout=10)
        r.raise_for_status()
        datas = r.json().get("datas", [])
    except Exception as e:  # noqa: BLE001
        log.warning("네이버 시세 조회 실패: %s", e)
        return {}
    out = {}
    for d in datas:
        pct = _num(d.get("fluctuationsRatio"))
        chg = _num(d.get("compareToPreviousClosePrice"))
        code = (d.get("compareToPreviousPrice") or {}).get("code")
        if code in ("4", "5"):  # 하한/하락이면 음수로
            pct = -abs(pct) if pct is not None else None
            chg = -abs(chg) if chg is not None else None
        out[d["itemCode"]] = {
            "price": _num(d.get("closePrice")),
            "change": chg,
            "change_pct": pct,
            "volume": _num(d.get("accumulatedTradingVolume")),
            "high": _num(d.get("highPrice")),
            "low": _num(d.get("lowPrice")),
            "exchange": (d.get("stockExchangeType") or {}).get("code", "KS"),  # KS=코스피, KQ=코스닥
            "name": d.get("stockName"),
        }
    return out


# ── 일봉 + 지표 ─────────────────────────────────────────────
def history(symbol: str, period: str = "1y") -> pd.DataFrame:
    try:
        h = yf.Ticker(symbol).history(period=period, auto_adjust=False)
        return h.dropna(subset=["Close"])
    except Exception as e:  # noqa: BLE001
        log.warning("%s 일봉 조회 실패: %s", symbol, e)
        return pd.DataFrame()


def _rsi(close: pd.Series, n: int = 14) -> float | None:
    if len(close) < n + 1:
        return None
    d = close.diff()
    up = d.clip(lower=0).ewm(alpha=1 / n, adjust=False).mean()
    dn = (-d.clip(upper=0)).ewm(alpha=1 / n, adjust=False).mean()
    rs = up.iloc[-1] / dn.iloc[-1] if dn.iloc[-1] else float("inf")
    return _f(100 - 100 / (1 + rs))


def indicators(hist: pd.DataFrame, today: str, price: float | None = None,
               volume: float | None = None) -> dict:
    """hist: 일봉. today(YYYY-MM-DD)의 봉은 실시간 값(price, volume)으로 덮어써서 계산한다."""
    if hist.empty:
        return {}
    close = hist["Close"].copy()
    vol = hist["Volume"].copy()
    dates = [i.strftime("%Y-%m-%d") for i in hist.index]
    past_close = close[[d < today for d in dates]]
    past_vol = vol[[d < today for d in dates]]
    if past_close.empty:
        return {}
    if price is not None:
        close = pd.concat([past_close, pd.Series([price])], ignore_index=True)
    else:
        close = close.reset_index(drop=True)
    last = _f(close.iloc[-1])
    hi52 = _f(past_close.tail(250).max())
    lo52 = _f(past_close.tail(250).min())
    avgv = _f(past_vol.tail(20).mean())
    ma20 = _f(close.tail(20).mean()) if len(close) >= 20 else None
    ma60 = _f(close.tail(60).mean()) if len(close) >= 60 else None
    out = {
        "prev_close": _f(past_close.iloc[-1]),
        "ma20": ma20, "ma60": ma60,
        "rsi": _rsi(close),
        "high52": hi52, "low52": lo52,
        "pos52": (last - lo52) / (hi52 - lo52) * 100 if (last and hi52 and lo52 and hi52 > lo52) else None,
        "avg_vol20": avgv,
    }
    if volume is not None and avgv:
        out["vol_ratio"] = volume / avgv
    return out


def kr_snapshot(stocks: list[dict]) -> list[dict]:
    """국내 종목 현재 시세 + 지표."""
    today = now_kst().strftime("%Y-%m-%d")
    quotes = naver_quotes([s["code"] for s in stocks])
    out = []
    for s in stocks:
        q = quotes.get(s["code"], {})
        suffix = ".KQ" if q.get("exchange") == "KQ" else ".KS"
        hist = history(s["code"] + suffix)
        price, pct, vol = q.get("price"), q.get("change_pct"), q.get("volume")
        if price is None and not hist.empty:  # 네이버 실패 시 Yahoo 값으로 대체
            price = _f(hist["Close"].iloc[-1])
            prev = _f(hist["Close"].iloc[-2]) if len(hist) > 1 else None
            pct = (price / prev - 1) * 100 if price and prev else None
            vol = _f(hist["Volume"].iloc[-1])
        ind = indicators(hist, today, price, vol)
        out.append({**s, "price": price, "change_pct": pct, "volume": vol,
                    "chart_url": f"https://m.stock.naver.com/domestic/stock/{s['code']}/total", **ind})
    return out


def us_snapshot(stocks: list[dict], premarket: bool = False) -> list[dict]:
    """해외 종목 시세 + 지표. premarket=True면 프리마켓 가격도 함께 조회."""
    out = []
    for s in stocks:
        t = yf.Ticker(s["ticker"])
        hist = history(s["ticker"])
        price = prev = vol = None
        try:
            fi = t.fast_info
            price, prev = _f(fi["last_price"]), _f(fi["previous_close"])
            vol = _f(fi.get("last_volume"))
        except Exception as e:  # noqa: BLE001
            log.warning("%s 시세 조회 실패: %s", s["ticker"], e)
        if price is None and not hist.empty:
            price = _f(hist["Close"].iloc[-1])
            prev = _f(hist["Close"].iloc[-2]) if len(hist) > 1 else None
        pct = (price / prev - 1) * 100 if price and prev else None
        # 정규장 기준 거래일: 마지막 일봉 날짜
        last_day = hist.index[-1].strftime("%Y-%m-%d") if not hist.empty else ""
        today = datetime.now(NY).strftime("%Y-%m-%d")
        ref_day = last_day if last_day else today
        ind = indicators(hist, ref_day, price, vol)
        item = {**s, "price": price, "change_pct": pct, "volume": vol, "session_date": last_day,
                "chart_url": f"https://finance.yahoo.com/quote/{s['ticker']}", **ind}
        if premarket:
            item.update(_premarket(t, price))
        out.append(item)
    return out


def _premarket(t: yf.Ticker, regular_close: float | None) -> dict:
    try:
        h = t.history(period="1d", interval="5m", prepost=True)
        if h.empty:
            return {}
        last_ts = h.index[-1].tz_convert(NY)
        if last_ts.strftime("%Y-%m-%d") != datetime.now(NY).strftime("%Y-%m-%d") or last_ts.hour >= 16:
            return {}
        if last_ts.hour > 9 or (last_ts.hour == 9 and last_ts.minute >= 30):
            return {}  # 이미 정규장
        p = _f(h["Close"].iloc[-1])
        if p and regular_close:
            return {"pre_price": p, "pre_pct": (p / regular_close - 1) * 100}
    except Exception as e:  # noqa: BLE001
        log.info("프리마켓 조회 실패: %s", e)
    return {}


def index_snapshot(pairs: list[tuple[str, str]]) -> list[dict]:
    out = []
    for name, sym in pairs:
        price = prev = None
        try:
            fi = yf.Ticker(sym).fast_info
            price, prev = _f(fi["last_price"]), _f(fi["previous_close"])
        except Exception:  # noqa: BLE001
            h = history(sym, "5d")
            if len(h) >= 2:
                price, prev = _f(h["Close"].iloc[-1]), _f(h["Close"].iloc[-2])
        if price is None:
            continue
        pct = (price / prev - 1) * 100 if prev else None
        out.append({"name": name, "symbol": sym, "price": price, "change_pct": pct})
    return out


def fmt_index(v: float, symbol: str) -> str:
    if symbol == "^TNX":
        return f"{v:.2f}%"
    if v >= 1000:
        return f"{v:,.2f}"
    return f"{v:.2f}"


__all__ = ["KR_INDICES", "US_INDICES", "kr_snapshot", "us_snapshot", "index_snapshot",
           "naver_quotes", "fmt_index", "KST"]
