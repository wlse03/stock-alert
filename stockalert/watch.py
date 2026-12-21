"""장중 감시 (5분마다 실행): 급등락·거래량·신고가·목표가 알림 + 새 뉴스·공시 알림."""
from __future__ import annotations

from . import ai, common, market, news, push, urgent
from .common import fmt_pct, fmt_price, in_quiet_hours, log, now_kst
from .kakao import Kakao
from .report import mark_seen, remember_sent


# ── 급등락 ──────────────────────────────────────────────────
def _price_alerts(stocks: list[dict], cfg: dict, state: dict, kakao: Kakao, day_key: str, mkt: str) -> None:
    pa = cfg.get("price_alert") or {}
    levels = sorted(float(x) for x in pa.get("levels", [3, 5, 7, 10]))
    urgent_level = float(pa.get("urgent_level", 0) or 0)  # 0이면 긴급 알림 끔
    quiet = in_quiet_hours(cfg)
    q_min = float((cfg.get("quiet_hours") or {}).get("min_level", 7))
    book = state.setdefault(f"alerts_{mkt}", {}).setdefault(day_key, {})

    for s in stocks:
        pct, price = s.get("change_pct"), s.get("price")
        if pct is None or price is None:
            continue
        rec = book.setdefault(s["id"], {})
        reasons: list[str] = []
        kind = None
        is_urgent = False

        side = "up" if pct > 0 else "down"
        hit = [lv for lv in levels if abs(pct) >= lv]
        if hit and hit[-1] > rec.get(side, 0) and (not quiet or hit[-1] >= q_min):
            rec[side] = hit[-1]
            is_urgent = bool(urgent_level) and hit[-1] >= urgent_level
            kind = "급등" if side == "up" else "급락"
            reasons.append(f"전일 대비 {'+' if side == 'up' else '-'}{hit[-1]:g}% {'돌파' if side == 'up' else '하회'}")

        if not quiet:
            vs = float(pa.get("volume_surge", 0) or 0)
            if vs and s.get("vol_ratio") and s["vol_ratio"] >= vs and not rec.get("vol"):
                rec["vol"] = True
                reasons.append(f"거래량 평소(20일 평균)의 {s['vol_ratio']:.1f}배")
                kind = kind or "거래량 급증"
            if pa.get("new_52w_high_low", True):
                if s.get("high52") and price > s["high52"] and not rec.get("hi52"):
                    rec["hi52"] = True
                    reasons.append(f"52주 신고가 (이전 최고 {fmt_price(s['high52'], mkt)})")
                    kind = kind or "신고가"
                if s.get("low52") and price < s["low52"] and not rec.get("lo52"):
                    rec["lo52"] = True
                    reasons.append(f"52주 신저가 (이전 최저 {fmt_price(s['low52'], mkt)})")
                    kind = kind or "신저가"
            tgt = s.get("target") or {}
            if tgt.get("above") and price >= float(tgt["above"]) and not rec.get("t_up"):
                rec["t_up"] = True
                reasons.append(f"목표가 {fmt_price(float(tgt['above']), mkt)} 도달")
                kind = kind or "목표가"
            if tgt.get("below") and price <= float(tgt["below"]) and not rec.get("t_dn"):
                rec["t_dn"] = True
                reasons.append(f"하한 목표가 {fmt_price(float(tgt['below']), mkt)} 도달")
                kind = kind or "목표가"

        if not reasons:
            continue
        if is_urgent and urgent.send(s, reasons, cfg, state, kakao, mkt):
            continue
        icon = {"급등": "🚀", "급락": "🚨"}.get(kind, "🔔")
        header = f"{icon} [{kind}] {s['name']} {fmt_pct(pct)} · {fmt_price(price, mkt)}"
        related = [it for it in news.stock_news(s, 30) if news.about(s, it)][:3]
        summary = ai.why_moved(cfg, s["name"], pct, [i["title"] for i in related]) if kind in ("급등", "급락") else None
        detail = "\n".join(f"· {r}" for r in reasons) + (f"\n💡 {summary}" if summary else "")
        if len(related) == 1:  # 기사 1개면 한 통에 같이
            it = related[0]
            kakao.text(f"{header}\n{detail}\n\n• {it['title']} [{it['source']}]", it["url"], "기사 보기")
        else:  # 알림 내용 1통 + 관련 뉴스 목록 1통
            kakao.text(f"{header}\n{detail}", s["chart_url"], "시세 보기")
            kakao.items(f"🗞 {s['name']} 관련 뉴스", s["chart_url"], related)
        mark_seen(state, related)
        remember_sent(state, s["id"], related)
        push.add("price", header)
        log.info("알림: %s", header)


# ── 새 뉴스·공시 ────────────────────────────────────────────
def _news_alerts(stocks: list[dict], cfg: dict, state: dict, kakao: Kakao, bootstrap: bool) -> None:
    na = cfg.get("news_alert") or {}
    if not na.get("enabled", True):
        return
    now = now_kst()
    quiet_hold = in_quiet_hours(cfg) and not (cfg.get("quiet_hours") or {}).get("news", False)
    max_age = float(na.get("max_age_hours", 6)) * 3600
    limit = int(na.get("daily_limit_per_stock", 5))
    seen = state.setdefault("seen", {})
    counts = state.setdefault("news_count", {}).setdefault(now.strftime("%Y-%m-%d"), {})
    for d in list(state["news_count"]):
        if d != now.strftime("%Y-%m-%d"):
            state["news_count"].pop(d)

    for s in stocks:
        # 공시
        if na.get("disclosures", True):
            new_disc = [d for d in news.disclosures(s) if d["id"] not in seen]
            mark_seen(state, new_disc)
            if new_disc and not bootstrap:
                kakao.items(f"📢 [공시] {s['name']}", s["chart_url"], new_disc, "시세 보기", s["chart_url"])
                push.add("disclosure", f"📢 {s['name']} 공시 {len(new_disc)}건")
        # 뉴스
        items = [it for it in news.stock_news(s) if it["id"] not in seen]
        if bootstrap:
            mark_seen(state, items)
            continue
        sent_titles = [t for _, t in state.get("sent", {}).get(s["id"], [])]
        pick, skip = [], []
        for it in items:
            fresh = now.timestamp() - it["ts"] <= max_age
            if not fresh or not news.relevant(s, it, cfg):
                skip.append(it)
                continue
            if any(news.similar(it["title"], t) for t in sent_titles + [p["title"] for p in pick]):
                skip.append(it)
                continue
            if quiet_hold:
                continue  # 방해 금지: 표시하지 않고 보류 → 끝나면 전송
            pick.append(it)
        mark_seen(state, skip)
        room = max(0, limit - counts.get(s["id"], 0))
        pick = sorted(pick, key=lambda x: -x["ts"])
        mark_seen(state, pick)  # 한도 초과분도 다시 보내지 않도록 표시
        pick = pick[:room]
        if not pick:
            continue
        counts[s["id"]] = counts.get(s["id"], 0) + len(pick)
        kakao.items(f"📰 [새 소식] {s['name']}", s["chart_url"], pick, "시세 보기", s["chart_url"])
        remember_sent(state, s["id"], pick)
        push.add("news", f"📰 {s['name']} 새 소식 {len(pick)}건")
        log.info("새 소식: %s %d건", s["name"], len(pick))


def run_watch(cfg: dict, state: dict, kakao: Kakao, force: bool = False) -> None:
    now = now_kst()
    bootstrap = not state.get("bootstrapped")
    kr_price = force or common.kr_market_open(now)
    us_price = force or common.us_market_open(now)
    kr_news = force or common.kr_news_window(now)
    us_news = force or common.us_news_window(now)
    log.info("감시: 국내시세=%s 해외시세=%s 국내뉴스=%s 해외뉴스=%s 첫실행=%s",
             kr_price, us_price, kr_news, us_news, bootstrap)

    kr = market.kr_snapshot(cfg["kr_stocks"]) if (kr_price and cfg["kr_stocks"]) else []
    us = market.us_snapshot(cfg["us_stocks"]) if (us_price and cfg["us_stocks"]) else []
    if kr:
        _price_alerts(kr, cfg, state, kakao, common.kr_trade_date(now), "kr")
    if us:
        _price_alerts(us, cfg, state, kakao, common.us_trade_date(now), "us")

    news_targets = []
    if kr_news:
        news_targets += kr or [{**s, "chart_url": f"https://m.stock.naver.com/domestic/stock/{s['code']}/total"}
                               for s in cfg["kr_stocks"]]
    if us_news:
        news_targets += us or [{**s, "chart_url": f"https://finance.yahoo.com/quote/{s['ticker']}"}
                               for s in cfg["us_stocks"]]
    if news_targets:
        _news_alerts(news_targets, cfg, state, kakao, bootstrap)
        if bootstrap:
            state["bootstrapped"] = True
            log.info("첫 실행: 기존 뉴스는 '이미 본 것'으로 표시만 했습니다 (다음부터 새 기사만 알림)")
