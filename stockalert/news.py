"""뉴스·공시 수집과 필터링.

뉴스 출처
- 국내: 네이버 뉴스 검색 API (키가 있으면) → 없으면 Google 뉴스 RSS
- 해외: Yahoo Finance 종목 뉴스 (+ name_ko가 있으면 한국어 뉴스도)
공시 출처
- 국내: OpenDART (DART_API_KEY 필요)
- 해외: SEC EDGAR (SEC_USER_AGENT 필요)
"""
from __future__ import annotations

import hashlib
import html
import io
import json
import re
import xml.etree.ElementTree as ET
import zipfile
from datetime import datetime, timezone
from difflib import SequenceMatcher
from email.utils import parsedate_to_datetime
from urllib.parse import quote, urlparse

import requests
import yfinance as yf

from .common import KST, ROOT, UA, env, log, now_kst

CACHE_DIR = ROOT / "state"

PRESS = {
    "yna.co.kr": "연합뉴스", "yonhapnewstv.co.kr": "연합뉴스TV", "hankyung.com": "한국경제",
    "mk.co.kr": "매일경제", "chosun.com": "조선일보", "biz.chosun.com": "조선비즈",
    "joongang.co.kr": "중앙일보", "donga.com": "동아일보", "hani.co.kr": "한겨레",
    "khan.co.kr": "경향신문", "sedaily.com": "서울경제", "edaily.co.kr": "이데일리",
    "mt.co.kr": "머니투데이", "news.mt.co.kr": "머니투데이", "fnnews.com": "파이낸셜뉴스",
    "asiae.co.kr": "아시아경제", "heraldcorp.com": "헤럴드경제", "etnews.com": "전자신문",
    "zdnet.co.kr": "지디넷코리아", "thebell.co.kr": "더벨", "newsis.com": "뉴시스",
    "news1.kr": "뉴스1", "hankookilbo.com": "한국일보", "seoul.co.kr": "서울신문",
    "kmib.co.kr": "국민일보", "munhwa.com": "문화일보", "sbs.co.kr": "SBS", "kbs.co.kr": "KBS",
    "imbc.com": "MBC", "jtbc.co.kr": "JTBC", "ytn.co.kr": "YTN", "mbn.co.kr": "MBN",
    "sbsbiz.co.kr": "SBS Biz", "wowtv.co.kr": "한국경제TV", "inews24.com": "아이뉴스24",
    "ddaily.co.kr": "디지털데일리", "bloter.net": "블로터", "dt.co.kr": "디지털타임스",
    "ajunews.com": "아주경제", "nocutnews.co.kr": "노컷뉴스", "infostockdaily.co.kr": "인포스탁데일리",
    "businesspost.co.kr": "비즈니스포스트", "thelec.kr": "디일렉", "einfomax.co.kr": "연합인포맥스",
    "newspim.com": "뉴스핌", "ebn.co.kr": "EBN", "dailian.co.kr": "데일리안", "ekn.kr": "에너지경제",
}

SEC_FORMS = {"8-K": "주요사항 보고(8-K)", "10-K": "연간보고서(10-K)", "10-Q": "분기보고서(10-Q)",
             "6-K": "주요사항 보고(6-K)", "20-F": "연간보고서(20-F)", "SC 13D": "지분 5% 이상 보고",
             "S-1": "증권 신고(S-1)", "S-3": "증권 신고(S-3)"}


def _clean(s: str) -> str:
    return " ".join(html.unescape(re.sub(r"<[^>]+>", "", s or "")).split())


def _ts(s: str | None) -> float:
    if not s:
        return now_kst().timestamp()
    try:
        if "T" in s:
            return datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()
        return parsedate_to_datetime(s).timestamp()
    except Exception:  # noqa: BLE001
        return now_kst().timestamp()


def _item(title, source, url, ts, kind="news") -> dict:
    title = _clean(title)
    key = re.sub(r"\W+", "", title.lower())[:80] or url
    return {"id": hashlib.md5(key.encode()).hexdigest()[:16], "title": title, "source": source,
            "url": url, "ts": ts, "kind": kind}


# ── 뉴스 소스 ───────────────────────────────────────────────
def naver_news(query: str, n: int = 30) -> list[dict] | None:
    cid, sec = env("NAVER_CLIENT_ID"), env("NAVER_CLIENT_SECRET")
    if not (cid and sec):
        return None
    try:
        r = requests.get("https://openapi.naver.com/v1/search/news.json",
                         params={"query": query, "display": n, "sort": "date"},
                         headers={"X-Naver-Client-Id": cid, "X-Naver-Client-Secret": sec}, timeout=10)
        r.raise_for_status()
    except Exception as e:  # noqa: BLE001
        log.warning("네이버 뉴스 검색 실패(%s): %s", query, e)
        return None
    out = []
    for it in r.json().get("items", []):
        host = urlparse(it.get("originallink") or it.get("link")).netloc.removeprefix("www.")
        press = PRESS.get(host) or next((v for k, v in PRESS.items() if host.endswith(k)), host)
        out.append(_item(it["title"], press, it.get("link") or it.get("originallink"), _ts(it.get("pubDate"))))
    return out


def google_news(query: str, lang: str = "ko") -> list[dict]:
    loc = {"ko": "hl=ko&gl=KR&ceid=KR:ko", "en": "hl=en-US&gl=US&ceid=US:en"}[lang]
    url = f"https://news.google.com/rss/search?q={quote(query + ' when:1d')}&{loc}"
    try:
        r = requests.get(url, headers={"User-Agent": UA}, timeout=10)
        r.raise_for_status()
        root = ET.fromstring(r.content)
    except Exception as e:  # noqa: BLE001
        log.warning("Google 뉴스 조회 실패(%s): %s", query, e)
        return []
    out = []
    for it in root.iter("item"):
        title = it.findtext("title") or ""
        source = it.findtext("source") or ""
        if source and title.endswith(" - " + source):
            title = title[: -len(source) - 3]
        out.append(_item(title, source or "Google 뉴스", it.findtext("link"), _ts(it.findtext("pubDate"))))
    return out


def yahoo_news(ticker: str) -> list[dict]:
    try:
        raw = yf.Ticker(ticker).news or []
    except Exception as e:  # noqa: BLE001
        log.warning("Yahoo 뉴스 조회 실패(%s): %s", ticker, e)
        return []
    out = []
    for n in raw:
        c = n.get("content") or n
        title = c.get("title")
        if not title:
            continue
        url = ((c.get("clickThroughUrl") or {}).get("url") or (c.get("canonicalUrl") or {}).get("url")
               or c.get("link"))
        source = (c.get("provider") or {}).get("displayName") or c.get("publisher") or "Yahoo Finance"
        ts = _ts(c.get("pubDate")) if c.get("pubDate") else float(c.get("providerPublishTime") or 0)
        if url:
            it = _item(title, source, url, ts)
            it["feed"] = "ticker"  # 종목 전용 피드라 제목에 종목명이 없어도 관련 기사
            out.append(it)
    return out


def naver_stock_news(code: str, n: int = 30) -> list[dict]:
    """네이버 증권 종목 뉴스 (API 키 불필요). 네이버가 해당 종목에 연결한 기사만 나온다."""
    try:
        r = requests.get(f"https://m.stock.naver.com/api/news/stock/{code}",
                         params={"pageSize": n, "page": 1}, headers={"User-Agent": UA}, timeout=10)
        r.raise_for_status()
        groups = r.json()
    except Exception as e:  # noqa: BLE001
        log.warning("네이버 증권 뉴스 조회 실패(%s): %s", code, e)
        return []
    out = []
    for g in groups if isinstance(groups, list) else []:
        for it in g.get("items", []):
            url = it.get("mobileNewsUrl") or (
                f"https://n.news.naver.com/mnews/article/{it.get('officeId')}/{it.get('articleId')}")
            try:
                ts = datetime.strptime(it["datetime"], "%Y%m%d%H%M").replace(tzinfo=KST).timestamp()
            except Exception:  # noqa: BLE001
                ts = now_kst().timestamp()
            item = _item(it.get("titleFull") or it.get("title", ""), it.get("officeName") or "네이버 뉴스", url, ts)
            item["feed"] = "naver"  # 네이버가 이 종목 기사로 분류한 것
            out.append(item)
    return out


def stock_news(stock: dict, limit: int = 30) -> list[dict]:
    """종목 관련 최신 뉴스 (최신순, 중복 제거)."""
    if stock["market"] == "kr":
        items = naver_stock_news(stock["code"]) or naver_news(stock["name"]) or google_news(stock["name"], "ko")
        items.sort(key=lambda x: -x["ts"])
        return dedupe(items)[:limit]
    en = yahoo_news(stock["ticker"]) or google_news(f'"{stock["name"]}" stock', "en")
    ko: list[dict] = []
    if stock.get("name_ko"):
        q = f'{stock["name_ko"]} 주가'  # '애플'만 검색하면 애플뮤직 같은 기사가 섞여서 '주가'를 붙임
        ko = naver_news(q) or google_news(q, "ko")
    en.sort(key=lambda x: -x["ts"])
    ko.sort(key=lambda x: -x["ts"])
    mixed = [x for pair in zip(ko, en) for x in pair] + ko[len(en):] + en[len(ko):]  # 한국어·영어 번갈아
    return dedupe(mixed)[:limit]


# ── 필터 ────────────────────────────────────────────────────
def norm(t: str) -> str:
    t = re.sub(r"\[[^\]]*\]|\([^)]*\)|【[^】]*】", "", t)
    return re.sub(r"[\W_]+", "", t.lower())


def similar(a: str, b: str) -> bool:
    a, b = norm(a), norm(b)
    if not a or not b:
        return False
    return a == b or SequenceMatcher(None, a, b).ratio() >= 0.6


def dedupe(items: list[dict], against: list[str] | None = None) -> list[dict]:
    kept: list[dict] = []
    titles = list(against or [])
    for it in items:
        if any(similar(it["title"], t) for t in titles):
            continue
        kept.append(it)
        titles.append(it["title"])
    return kept


def about(stock: dict, item: dict) -> bool:
    """이 종목 기사인지: 네이버 증권이 종목에 연결한 기사이거나, 제목에 종목명이 있으면."""
    return item.get("feed") == "naver" or mentions(stock, item["title"])


def mentions(stock: dict, title: str) -> bool:
    t = title.lower()
    names = [stock["name"], *stock.get("aliases", [])]
    if stock["market"] == "us":
        names += [stock["ticker"], stock.get("name_ko") or ""]
    return any(n and n.lower() in t for n in names)


def has_keyword(title: str, cfg: dict) -> bool:
    na = cfg.get("news_alert", {})
    t = title.lower()
    for k in na.get("keywords_ko", []):
        if str(k).lower() in t:
            return True
    for k in na.get("keywords_en", []):
        if re.search(rf"\b{re.escape(str(k).lower())}", t):
            return True
    return False


def relevant(stock: dict, item: dict, cfg: dict) -> bool:
    """알림용: 제목에 종목명(별칭)이 있어야 하고, keywords 모드면 키워드도 있어야 함."""
    if not about(stock, item):
        return False
    if cfg.get("news_alert", {}).get("mode", "keywords") == "all":
        return True
    return has_keyword(item["title"], cfg)


# ── 국내 공시 (OpenDART) ────────────────────────────────────
def _dart_corp_codes(stock_codes: list[str], key: str) -> dict[str, str]:
    path = CACHE_DIR / "dart_corp.json"
    cache = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    if all(c in cache for c in stock_codes):
        return cache
    try:
        r = requests.get("https://opendart.fss.or.kr/api/corpCode.xml", params={"crtfc_key": key}, timeout=60)
        r.raise_for_status()
        with zipfile.ZipFile(io.BytesIO(r.content)) as z:
            root = ET.fromstring(z.read(z.namelist()[0]))
        want = set(stock_codes)
        for el in root.iter("list"):
            sc = (el.findtext("stock_code") or "").strip()
            if sc in want:
                cache[sc] = el.findtext("corp_code").strip()
        CACHE_DIR.mkdir(exist_ok=True)
        path.write_text(json.dumps(cache), encoding="utf-8")
    except Exception as e:  # noqa: BLE001
        log.warning("DART 회사코드 조회 실패: %s", e)
    return cache


def dart_disclosures(stock: dict) -> list[dict]:
    key = env("DART_API_KEY")
    if not key:
        return []
    corp = _dart_corp_codes([stock["code"]], key).get(stock["code"])
    if not corp:
        return []
    today = now_kst().strftime("%Y%m%d")
    try:
        r = requests.get("https://opendart.fss.or.kr/api/list.json",
                         params={"crtfc_key": key, "corp_code": corp, "bgn_de": today, "end_de": today,
                                 "page_count": 50}, timeout=15)
        d = r.json()
    except Exception as e:  # noqa: BLE001
        log.warning("DART 공시 조회 실패: %s", e)
        return []
    out = []
    for it in d.get("list", []) if d.get("status") == "000" else []:
        url = f"https://dart.fss.or.kr/dsaf001/main.do?rcpNo={it['rcept_no']}"
        item = _item(it["report_nm"].strip(), "DART 공시", url, now_kst().timestamp(), "disclosure")
        item["id"] = "dart" + it["rcept_no"]
        out.append(item)
    return out


# ── 해외 공시 (SEC EDGAR) ───────────────────────────────────
def _sec_cik(ticker: str, ua: str) -> str | None:
    path = CACHE_DIR / "sec_cik.json"
    cache = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    if ticker in cache:
        return cache[ticker]
    try:
        r = requests.get("https://www.sec.gov/files/company_tickers.json", headers={"User-Agent": ua}, timeout=20)
        r.raise_for_status()
        for v in r.json().values():
            cache[v["ticker"].upper()] = str(v["cik_str"]).zfill(10)
        CACHE_DIR.mkdir(exist_ok=True)
        path.write_text(json.dumps(cache), encoding="utf-8")
    except Exception as e:  # noqa: BLE001
        log.warning("SEC CIK 조회 실패: %s", e)
    return cache.get(ticker)


def sec_filings(stock: dict, max_age_hours: float = 24) -> list[dict]:
    ua = env("SEC_USER_AGENT")
    if not ua:
        return []
    cik = _sec_cik(stock["ticker"], ua)
    if not cik:
        return []
    try:
        r = requests.get(f"https://data.sec.gov/submissions/CIK{cik}.json", headers={"User-Agent": ua}, timeout=20)
        r.raise_for_status()
        rec = r.json()["filings"]["recent"]
    except Exception as e:  # noqa: BLE001
        log.warning("SEC 공시 조회 실패: %s", e)
        return []
    out = []
    cutoff = datetime.now(timezone.utc).timestamp() - max_age_hours * 3600
    for i, form in enumerate(rec.get("form", [])[:40]):
        if form not in SEC_FORMS:
            continue
        ts = _ts(rec["acceptanceDateTime"][i])
        if ts < cutoff:
            continue
        acc = rec["accessionNumber"][i]
        url = f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/{acc.replace('-', '')}/{rec['primaryDocument'][i]}"
        desc = rec.get("primaryDocDescription", [""] * (i + 1))[i]
        item = _item(f"{SEC_FORMS[form]} {desc}".strip(), "SEC 공시", url, ts, "disclosure")
        item["id"] = "sec" + acc
        out.append(item)
    return out


def disclosures(stock: dict) -> list[dict]:
    return dart_disclosures(stock) if stock["market"] == "kr" else sec_filings(stock)
