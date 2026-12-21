"""아침(국내)·저녁(해외) 정기 리포트: 카카오톡 요약 + GitHub Pages 상세 리포트."""
from __future__ import annotations

import base64
import html
import os
from datetime import datetime
from pathlib import Path

from . import ai, market, news, push
from .common import ROOT, cut, env, fmt_pct, fmt_price, log, now_kst, site_url
from .kakao import Kakao

SITE = ROOT / "site"
WEEK = "월화수목금토일"


def mark_seen(state: dict, items: list[dict]) -> None:
    t = now_kst().timestamp()
    seen = state.setdefault("seen", {})
    for it in items:
        seen[it["id"]] = {"t": t}


def remember_sent(state: dict, stock_id: str, items: list[dict]) -> None:
    t = now_kst().timestamp()
    lst = state.setdefault("sent", {}).setdefault(stock_id, [])
    lst.extend([t, it["title"]] for it in items)
    state["sent"][stock_id] = [x for x in lst if x[0] > t - 86400][-50:]


def collect_news(stock: dict, n: int) -> list[dict]:
    items = [it for it in news.stock_news(stock) if news.about(stock, it)]
    return news.disclosures(stock) + items[:n]


def run_report(market_code: str, cfg: dict, state: dict, kakao: Kakao) -> None:
    now = now_kst()
    rc = cfg.get("report") or {}
    n_news = int(rc.get("news_per_stock", 3))
    if market_code == "kr":
        stocks = market.kr_snapshot(cfg["kr_stocks"])
        indices = market.index_snapshot(market.KR_INDICES)
        title = f"🇰🇷 {now:%m/%d}({WEEK[now.weekday()]}) 아침 국내 브리핑"
        main_idx = ["코스피", "코스닥", "원/달러"]
    else:
        stocks = market.us_snapshot(cfg["us_stocks"], premarket=True)
        indices = market.index_snapshot(market.US_INDICES)
        title = f"🇺🇸 {now:%m/%d}({WEEK[now.weekday()]}) 저녁 해외 브리핑"
        main_idx = ["S&P500", "나스닥", "나스닥 선물"]

    for s in stocks:
        s["news"] = collect_news(s, n_news)
        mark_seen(state, s["news"])
        pct = s.get("change_pct")
        if pct is not None and abs(pct) >= (cfg.get("ai_summary") or {}).get("min_change", 2):
            s["ai"] = ai.why_moved(cfg, s["name"], pct, [i["title"] for i in s["news"]])

    name = f"{now:%Y-%m-%d}-{market_code}"
    write_site(name, title, stocks, indices, now)
    report_url = f"{site_url()}/reports/{name}.html" + (f"#{env('REPORT_KEY')}" if env("REPORT_KEY") else "")

    # 1) 카카오 요약 메시지
    lines = [title, ""]
    for i in indices:
        if i["name"] in main_idx:
            lines.append(f"{i['name']} {market.fmt_index(i['price'], i['symbol'])} {fmt_pct(i['change_pct'])}")
    lines.append("")
    for s in stocks:
        ln = f"{s['name']} {fmt_price(s.get('price'), s['market'])} {fmt_pct(s.get('change_pct'))}"
        if s.get("pre_pct") is not None:
            ln += f" (프리 {fmt_pct(s['pre_pct'])})"
        lines.append(ln)
    kakao.text("\n".join(lines), report_url, "전체 리포트 보기")

    # 2) 종목별 뉴스 메시지
    if rc.get("kakao_news_messages", True):
        min_chg = float(rc.get("kakao_news_min_change", 0))
        for s in stocks:
            pct = s.get("change_pct") or 0
            if not s["news"] or abs(pct) < min_chg:
                continue
            head = f"{s['name']} {fmt_pct(s.get('change_pct'))} · {fmt_price(s.get('price'), s['market'])}"
            kakao.items(head, s["chart_url"], s["news"], "시세 보기", s["chart_url"])
            remember_sent(state, s["id"], s["news"])
    push.add("report", title + "\n" + " · ".join(f"{s['name']} {fmt_pct(s.get('change_pct'))}" for s in stocks))
    log.info("%s 리포트 완료: 카톡 %d건", market_code, kakao.sent)


# ── GitHub Pages 리포트 ─────────────────────────────────────
CSS = """
:root{--bg:#f6f7f9;--card:#fff;--ink:#16181d;--sub:#6b7280;--line:#e5e7eb;--up:#e5383b;--down:#1e6fd9;--chip:#f1f3f5}
@media (prefers-color-scheme:dark){:root{--bg:#0f1115;--card:#181b21;--ink:#e8eaee;--sub:#9aa1ad;--line:#2a2f37;--up:#ff5a5f;--down:#4d94ff;--chip:#232831}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:15px/1.55 -apple-system,BlinkMacSystemFont,"Apple SD Gothic Neo","Noto Sans KR","Malgun Gothic",sans-serif}
main{max-width:760px;margin:0 auto;padding:20px 16px 48px}h1{font-size:21px;margin:4px 0 2px}.sub{color:var(--sub);font-size:13px}
h2{font-size:15px;color:var(--sub);margin:26px 0 10px;font-weight:600}
.idx{display:grid;grid-template-columns:repeat(auto-fill,minmax(150px,1fr));gap:8px}
.idx div{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:10px 12px}
.idx b{display:block;font-size:12px;color:var(--sub);font-weight:500}.idx span{font-variant-numeric:tabular-nums}
.card{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:16px;margin-bottom:12px}
.top{display:flex;justify-content:space-between;align-items:baseline;gap:8px;flex-wrap:wrap}
.name{font-size:17px;font-weight:700}.name a{color:inherit;text-decoration:none}.tk{color:var(--sub);font-size:12px;margin-left:6px;font-weight:400}
.px{font-size:18px;font-weight:700;font-variant-numeric:tabular-nums}.up{color:var(--up)}.down{color:var(--down)}
.chips{display:flex;flex-wrap:wrap;gap:6px;margin:10px 0 4px}.chip{background:var(--chip);border-radius:999px;padding:3px 10px;font-size:12.5px}
.bar{height:6px;background:var(--chip);border-radius:3px;position:relative;margin:10px 0 2px}.bar i{position:absolute;top:-3px;width:12px;height:12px;border-radius:50%;background:var(--ink);transform:translateX(-50%)}
.barl{display:flex;justify-content:space-between;font-size:11.5px;color:var(--sub)}
.ai{margin:10px 0 0;padding:8px 10px;border-radius:8px;background:var(--chip);font-size:13.5px}
ul{list-style:none;padding:0;margin:10px 0 0}li{padding:7px 0;border-top:1px solid var(--line)}li a{color:inherit;text-decoration:none}
li small{color:var(--sub);margin-left:6px}.disc{color:#c77700;font-weight:600;margin-right:4px}
footer{color:var(--sub);font-size:12px;margin-top:28px}
"""


def _cls(v):
    return "up" if (v or 0) > 0 else ("down" if (v or 0) < 0 else "")


def _card(s: dict) -> str:
    e = html.escape
    m = s["market"]
    pct = s.get("change_pct")
    chips = []
    if s.get("pre_pct") is not None:
        chips.append(f'프리마켓 {fmt_price(s["pre_price"], m)} <span class="{_cls(s["pre_pct"])}">{fmt_pct(s["pre_pct"])}</span>')
    p = s.get("price")
    for k, label in (("ma20", "20일선"), ("ma60", "60일선")):
        if s.get(k) and p:
            chips.append(f"{label} {'위' if p >= s[k] else '아래'} ({fmt_price(s[k], m)})")
    if s.get("rsi") is not None:
        r = s["rsi"]
        chips.append(f"RSI {r:.0f}" + (" · 과열권" if r >= 70 else " · 침체권" if r <= 30 else ""))
    if s.get("vol_ratio"):
        chips.append(f"거래량 평소의 {s['vol_ratio']:.1f}배")
    bar = ""
    if s.get("pos52") is not None:
        pos = max(0, min(100, s["pos52"]))
        bar = (f'<div class="bar"><i style="left:{pos:.0f}%"></i></div><div class="barl"><span>52주 최저 '
               f'{fmt_price(s["low52"], m)}</span><span>위치 {pos:.0f}%</span><span>최고 {fmt_price(s["high52"], m)}</span></div>')
    ai_html = f'<p class="ai">💡 {e(s["ai"])}</p>' if s.get("ai") else ""
    items = "".join(
        f'<li><a href="{e(n["url"])}" target="_blank" rel="noopener">'
        f'{"<span class=disc>[공시]</span>" if n["kind"] == "disclosure" else ""}{e(n["title"])}</a>'
        f'<small>{e(n["source"])}</small></li>' for n in s.get("news", []))
    tk = s["code"] if m == "kr" else s["ticker"]
    return (f'<div class="card"><div class="top"><span class="name"><a href="{e(s["chart_url"])}" target="_blank">'
            f'{e(s["name"])}</a><span class="tk">{tk}</span></span><span class="px">{fmt_price(p, m)} '
            f'<span class="{_cls(pct)}">{fmt_pct(pct)}</span></span></div>'
            f'<div class="chips">{"".join(f"<span class=chip>{c}</span>" for c in chips)}</div>{bar}{ai_html}'
            f'<ul>{items or "<li><small>관련 뉴스 없음</small></li>"}</ul></div>')


def write_site(name: str, title: str, stocks: list[dict], indices: list[dict], now: datetime) -> None:
    (SITE / "reports").mkdir(parents=True, exist_ok=True)
    idx = "".join(f'<div><b>{html.escape(i["name"])}</b><span>{market.fmt_index(i["price"], i["symbol"])} '
                  f'<span class="{_cls(i["change_pct"])}">{fmt_pct(i["change_pct"])}</span></span></div>'
                  for i in indices)
    body = (f"<h1>{html.escape(title)}</h1><div class=sub>{now:%Y-%m-%d %H:%M} KST 기준 · "
            f"<a data-h href='../index.html'>지난 리포트</a></div><h2>시장 지표</h2><div class=idx>{idx}</div>"
            f"<h2>관심종목</h2>{''.join(_card(s) for s in stocks)}"
            "<footer>시세는 네이버 증권·Yahoo Finance 기준이며 지연될 수 있습니다. 투자 판단의 책임은 본인에게 있습니다.</footer>")
    (SITE / "reports" / f"{name}.html").write_text(locked_page(title, body), encoding="utf-8")
    write_static()


KEEP_HASH = "document.querySelectorAll('a[data-h]').forEach(function(a){a.href+=location.hash});"


def page(title: str, body: str, script: str = KEEP_HASH) -> str:
    return (f'<!doctype html><html lang="ko"><head><meta charset="utf-8"><meta name="viewport" '
            f'content="width=device-width,initial-scale=1"><meta name="robots" content="noindex">'
            f"<title>{html.escape(title)}</title><style>{CSS}</style></head><body><main id=c>{body}</main>"
            f"<script>{script}</script></body></html>")


def _report_key() -> bytes | None:
    k = env("REPORT_KEY")
    if not k:
        return None
    return base64.urlsafe_b64decode(k + "=" * (-len(k) % 4))


def locked_page(title: str, body: str) -> str:
    """REPORT_KEY가 있으면 내용을 AES-GCM으로 암호화한다.
    키는 카톡 링크의 # 뒤에만 들어가므로, 저장소(gh-pages)에는 암호문만 남는다."""
    key = _report_key()
    if not key:
        return page(title, body)
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    iv = os.urandom(12)
    blob = base64.b64encode(iv + AESGCM(key).encrypt(iv, body.encode("utf-8"), None)).decode()
    script = (
        "(async function(){var c=document.getElementById('c');try{"
        "var h=location.hash.slice(1).replace(/-/g,'+').replace(/_/g,'/');while(h.length%4)h+='=';"
        "var k=Uint8Array.from(atob(h),function(x){return x.charCodeAt(0)});"
        f"var b=Uint8Array.from(atob('{blob}'),function(x){{return x.charCodeAt(0)}});"
        "var key=await crypto.subtle.importKey('raw',k,'AES-GCM',false,['decrypt']);"
        "var p=await crypto.subtle.decrypt({name:'AES-GCM',iv:b.slice(0,12)},key,b.slice(12));"
        "c.innerHTML=new TextDecoder().decode(p);" + KEEP_HASH +
        "}catch(e){c.innerHTML='<h1>🔒 잠긴 리포트</h1><p class=sub>카카오톡 메시지의 링크로 열어 주세요.</p>'}})();"
    )
    return page(title, "<p class=sub>🔒 여는 중…</p>", script)


def _label(stem: str) -> str:
    """리포트 목록에 보일 이름. 공개되는 페이지라 종목명은 넣지 않는다."""
    if "-alert-" in stem:
        return f"{stem[:10]} · 🚨 긴급 {stem[11:13]}:{stem[13:15]}"
    return f"{stem[:10]} · " + ("🇰🇷 국내 아침" if stem.endswith("kr") else "🇺🇸 해외 저녁")


def write_static() -> None:
    """go.html(링크 중계)과 index.html(리포트 목록), 오래된 리포트 정리."""
    SITE.mkdir(parents=True, exist_ok=True)
    (SITE / "go.html").write_text(GO_HTML, encoding="utf-8")
    (SITE / ".nojekyll").write_text("", encoding="utf-8")
    files = sorted((SITE / "reports").glob("*.html"), reverse=True) if (SITE / "reports").exists() else []
    for old in files[120:]:
        old.unlink()
    rows = "".join(f'<li><a data-h href="reports/{f.name}">{_label(f.stem)}</a></li>'
                   for f in files[:120])
    (SITE / "index.html").write_text(page("관심종목 리포트", f"<h1>관심종목 리포트</h1><ul>{rows}</ul>"),
                                     encoding="utf-8")


GO_HTML = """<!doctype html><html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta name="robots" content="noindex"><title>이동 중…</title></head>
<body style="font-family:sans-serif;padding:24px"><p id="m">이동 중…</p><script>
var u=new URLSearchParams(location.search).get('u')||'';
var m=document.getElementById('m');
function open_(){location.replace(u);m.innerHTML='이동하지 않으면 <a href="'+encodeURI(u)+'">여기</a>를 누르세요.';}
if(/^https?:\\/\\//i.test(u)){
var x=new URL(u),n=0;
if(x.origin===location.origin&&x.pathname.indexOf('/reports/')>=0){
(function wait(){fetch(x.origin+x.pathname+'?t='+Date.now(),{cache:'no-store'}).then(function(r){if(!r.ok)throw 0;open_();}).catch(function(){
if(++n>60){open_();return;}m.textContent='리포트를 올리는 중입니다. 1~2분 안에 자동으로 열립니다…';setTimeout(wait,4000);});})();
}else{open_();}}
else{m.textContent='잘못된 링크입니다.';}
</script></body></html>"""


def ensure_site() -> Path:
    write_static()
    return SITE


__all__ = ["run_report", "ensure_site", "mark_seen", "remember_sent", "cut"]
