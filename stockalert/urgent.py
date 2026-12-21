"""긴급 알림: 종목이 ±5% 이상 움직이면 원인 리포트 페이지를 만들고 카톡·푸시로 함께 보낸다.

- 리포트 내용은 REPORT_KEY로 암호화된다. 파일 이름과 페이지 제목에는 종목명을 넣지 않는다.
- 이유는 기사·공시·시장 지수에서 찾은 '추정'이다. 확정된 원인처럼 쓰지 않는다.
"""
from __future__ import annotations

import html
import secrets

from . import ai, market, news, push, report
from .common import env, fmt_pct, fmt_price, log, now_kst, site_url
from .kakao import Kakao

MAIN_INDEX = ("코스피", "코스닥", "S&P500", "나스닥")
INDICES = {"kr": market.KR_INDICES[:3], "us": market.US_INDICES[:5]}


def background(s: dict, indices: list[dict], disc: list[dict], items: list[dict]) -> list[str]:
    """AI 없이도 알 수 있는 사실: 시장 흐름, 거래량, 공시, 기사 유무."""
    pct, out = s["change_pct"], []
    idx = [i for i in indices if i["name"] in MAIN_INDEX and i.get("change_pct") is not None]
    if idx:
        now = ", ".join(f"{i['name']} {fmt_pct(i['change_pct'])}" for i in idx)
        together = any(i["change_pct"] * pct > 0 and abs(i["change_pct"]) >= 1.5 for i in idx)
        out.append(f"{now} → " + ("시장 전체도 같은 방향으로 크게 움직이는 중" if together
                                  else "시장 전체보다 이 종목만의 요인일 가능성"))
    if s.get("vol_ratio"):
        out.append(f"거래량이 평소(20일 평균)의 {s['vol_ratio']:.1f}배")
    if disc:
        out.append(f"최근 공시 {len(disc)}건: {disc[0]['title']}")
    if not items and not disc:
        out.append("관련 기사와 공시를 아직 찾지 못함")
    return out


def write_page(s: dict, reasons: list[str], summary: str | None, points: list[str], facts: list[str],
               indices: list[dict]) -> str | None:
    """원인 리포트 페이지를 만들고 주소를 돌려준다. 암호화 키가 없으면 종목이 공개되므로 만들지 않는다."""
    if not env("REPORT_KEY"):
        log.warning("REPORT_KEY 가 없어 긴급 리포트 페이지를 만들지 않습니다")
        return None
    e, now = html.escape, now_kst()

    def ul(rows: list[str]) -> str:
        return "<ul>" + "".join(f"<li>{e(r)}</li>" for r in rows) + "</ul>"

    why = f'<p class="ai">💡 {e(summary)}</p>' if summary else ""
    why += ul(points) if points else ""
    if not why:
        why = "<p class=sub>기사에서 뚜렷한 이유를 찾지 못했습니다. 아래 상황과 뉴스를 참고하세요.</p>"
    idx = "".join(f'<div><b>{e(i["name"])}</b><span>{market.fmt_index(i["price"], i["symbol"])} '
                  f'<span class="{report._cls(i["change_pct"])}">{fmt_pct(i["change_pct"])}</span></span></div>'
                  for i in indices)
    head = f"🚨 {s['name']} {fmt_pct(s['change_pct'])}"
    body = (f"<h1>{e(head)}</h1><div class=sub>{now:%Y-%m-%d %H:%M} KST 기준 · "
            f"<a data-h href='../index.html'>지난 리포트</a></div>"
            f"<h2>왜 움직였나 (추정)</h2><div class=card>{why}</div>"
            f"<h2>지금 상황</h2><div class=card>{ul(reasons + facts)}</div>"
            f"<h2>시장 지표</h2><div class=idx>{idx}</div>"
            f"<h2>시세와 관련 뉴스·공시</h2>{report._card(s)}"
            "<footer>이유는 기사 제목·공시·지수를 바탕으로 한 추정이며 틀릴 수 있습니다. "
            "시세는 지연될 수 있고, 투자 판단의 책임은 본인에게 있습니다.</footer>")
    name = f"{now:%Y-%m-%d-%H%M}-alert-{secrets.token_hex(4)}"
    (report.SITE / "reports").mkdir(parents=True, exist_ok=True)
    (report.SITE / "reports" / f"{name}.html").write_text(
        report.locked_page("🚨 긴급 급등락 리포트", body), encoding="utf-8")
    report.write_static()
    return f"{site_url()}/reports/{name}.html#{env('REPORT_KEY')}"


def send(s: dict, reasons: list[str], cfg: dict, state: dict, kakao: Kakao, mkt: str, test: bool = False) -> bool:
    """긴급 알림 1통을 보낸다. 준비 중 문제가 생기면 False → 호출한 쪽이 일반 알림으로 보낸다."""
    pct = s["change_pct"]
    try:
        items = [it for it in news.stock_news(s, 30) if news.about(s, it)][:8]
        disc = news.disclosures(s)[:3]
        indices = market.index_snapshot(INDICES[mkt])
        facts = background(s, indices, disc, items)
        summary, points = ai.explain(cfg, s["name"], pct, [i["title"] for i in disc + items], facts)
        url = write_page({**s, "news": disc + items}, reasons, summary, points, facts, indices)
    except Exception as e:  # noqa: BLE001
        log.warning("긴급 리포트를 만들지 못해 일반 알림으로 보냅니다: %s", e)
        return False

    kind = "급등" if pct > 0 else "급락"
    header = f"{'[테스트] ' if test else ''}🚨 [긴급·{kind}] {s['name']} {fmt_pct(pct)} · {fmt_price(s['price'], mkt)}"
    if summary:
        why = f"💡 {summary}"
    elif disc + items:
        why = f"📰 {(disc + items)[0]['title']}"
    else:
        why = f"💡 {facts[-1]}" if facts else ""
    text = "\n".join([header, *(f"· {r}" for r in reasons), why]).strip()
    kakao.text(text, url or s["chart_url"], "원인 리포트 보기" if url else "시세 보기")
    push.add("urgent", f"{header}\n{why}".strip())
    if not test:
        report.mark_seen(state, items)
        report.remember_sent(state, s["id"], items)
    log.info("긴급 알림: %s", header)
    return True


def run_test(cfg: dict, state: dict, kakao: Kakao) -> None:
    """등락률과 상관없이 첫 번째 종목으로 긴급 알림을 한 번 보내 본다."""
    if cfg["kr_stocks"]:
        mkt, stocks = "kr", market.kr_snapshot(cfg["kr_stocks"][:1])
    else:
        mkt, stocks = "us", market.us_snapshot(cfg["us_stocks"][:1])
    if not stocks or stocks[0].get("change_pct") is None or stocks[0].get("price") is None:
        raise RuntimeError("테스트할 종목의 시세를 가져오지 못했습니다")
    if not send(stocks[0], ["연결 확인용 테스트입니다 (실제 급등락 아님)"], cfg, state, kakao, mkt, test=True):
        raise RuntimeError("긴급 알림 테스트 실패")
