"""긴급 알림 테스트. 가짜 시세·뉴스를 쓰므로 카톡이 가지 않고 비밀 값도 필요 없다.

  python -m unittest discover -s tests -v
"""
import base64
import os
import re
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import yaml
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from stockalert import ai, market, news, push, report, urgent, watch
from stockalert.common import ROOT, load_config

KEY = base64.urlsafe_b64encode(b"k" * 32).decode().rstrip("=")
NEWS = [{"id": f"n{i}", "title": t, "source": "테스트일보", "url": f"https://example.com/{i}", "ts": 0,
         "kind": "news", "feed": "naver"} for i, t in enumerate(["가짜전자 대규모 수주", "가짜전자 목표가 상향"])]


class FakeKakao:
    def __init__(self):
        self.texts, self.lists, self.dry_run = [], [], True

    def text(self, text, url, button="자세히 보기"):
        self.texts.append((text, url, button))

    def items(self, header, *a, **k):
        self.lists.append(header)


def stock(pct):
    return {"name": "가짜전자", "code": "000000", "id": "000000", "market": "kr", "aliases": [], "price": 10500.0,
            "change_pct": pct, "chart_url": "https://example.com/chart", "vol_ratio": 2.0}


class UrgentTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.site = Path(self.tmp.name) / "site"
        idx = [{"name": "코스피", "symbol": "^KS11", "price": 3000.0, "change_pct": 0.2}]
        env = {"REPORT_KEY": KEY, "GITHUB_REPOSITORY": "me/stock-alert", "FAKE_NOW": "2026-12-22T10:30",
               "STOCKS_YAML": "", "ANTHROPIC_API_KEY": ""}
        for p in (mock.patch.dict(os.environ, env), mock.patch.object(report, "SITE", self.site),
                  mock.patch.object(news, "stock_news", return_value=[dict(n) for n in NEWS]),
                  mock.patch.object(news, "disclosures", return_value=[]),
                  mock.patch.object(market, "index_snapshot", return_value=idx)):
            p.start()
            self.addCleanup(p.stop)
        push.EVENTS.clear()
        self.cfg, self.state, self.kakao = load_config(), {}, FakeKakao()

    def alert(self, pct):
        watch._price_alerts([stock(pct)], self.cfg, self.state, self.kakao, "2026-12-22", "kr")

    def pages(self):
        return list((self.site / "reports").glob("*.html")) if (self.site / "reports").exists() else []

    def read(self, page):
        blob = base64.b64decode(re.search(r"atob\('([A-Za-z0-9+/=]+)'\)", page.read_text(encoding="utf-8")).group(1))
        return AESGCM(b"k" * 32).decrypt(blob[:12], blob[12:], None).decode()

    def test_up_and_down_are_urgent_with_report(self):
        for pct, word in ((5.3, "급등"), (-5.3, "급락")):
            with self.subTest(pct=pct):
                self.alert(pct)
                text, url, button = self.kakao.texts[-1]
                self.assertIn(f"[긴급·{word}]", text)
                self.assertIn("/reports/2026-12-22-1030-alert-", url)
                self.assertTrue(url.endswith("#" + KEY))
                self.assertEqual(button, "원인 리포트 보기")
                self.assertEqual(push.EVENTS[-1]["kind"], "urgent")
        self.assertEqual(len(self.pages()), 2)

    def test_page_hides_stock_name_but_holds_report(self):
        self.alert(5.3)
        page = self.pages()[0]
        self.assertNotIn("가짜전자", page.read_text(encoding="utf-8"))
        self.assertNotIn("가짜전자", (self.site / "index.html").read_text(encoding="utf-8"))
        body = self.read(page)
        for part in ("왜 움직였나", "가짜전자 대규모 수주", "이 종목만의 요인일 가능성"):
            self.assertIn(part, body)

    def test_once_per_level(self):
        for pct in (5.3, 5.9, 5.1):
            self.alert(pct)
        self.assertEqual(len(self.kakao.texts), 1)
        self.alert(7.2)
        self.assertEqual(len(self.kakao.texts), 2)

    def test_under_five_is_normal_alert(self):
        self.alert(4.9)
        self.assertNotIn("긴급", self.kakao.texts[0][0])
        self.assertEqual(push.EVENTS[-1]["kind"], "price")
        self.assertEqual(self.pages(), [])

    def test_five_percent_rings_at_night(self):
        with mock.patch.dict(os.environ, {"FAKE_NOW": "2026-12-22T03:00"}):
            self.alert(3.5)
            self.assertEqual(self.kakao.texts, [])
            self.alert(-5.1)
        self.assertIn("긴급", self.kakao.texts[0][0])

    def test_report_failure_falls_back_to_normal_alert(self):
        with mock.patch.object(urgent, "write_page", side_effect=RuntimeError("x")):
            self.alert(5.3)
        self.assertIn("[급등]", self.kakao.texts[0][0])

    def test_no_key_never_writes_plain_page(self):
        with mock.patch.dict(os.environ, {"REPORT_KEY": ""}):
            self.alert(5.3)
        self.assertEqual(self.pages(), [])
        self.assertEqual(self.kakao.texts[0][1], "https://example.com/chart")

    def test_ai_answer_is_split_and_escaped(self):
        with mock.patch.dict(os.environ, {"ANTHROPIC_API_KEY": "x"}), \
                mock.patch.object(ai, "_ask", return_value="수주 소식으로 오른 것으로 보임\n- 기사 <b>근거</b>\n- 거래량 증가"):
            self.alert(5.3)
        self.assertIn("💡 수주 소식으로 오른 것으로 보임", self.kakao.texts[0][0])
        self.assertIn("&lt;b&gt;근거&lt;/b&gt;", self.read(self.pages()[0]))

    def test_urgent_push_has_top_priority(self):
        push.add("price", "일반")
        push.add("urgent", "긴급")
        with mock.patch.dict(os.environ, {"NTFY_TOPIC": "t"}), mock.patch.object(push.requests, "post") as post:
            push.flush(self.cfg)
        self.assertEqual(post.call_args.kwargs["json"]["priority"], 5)

    def test_workflows_are_valid_yaml(self):
        for f in (ROOT / ".github" / "workflows").glob("*.yml"):
            self.assertIn("jobs", yaml.safe_load(f.read_text(encoding="utf-8")), f.name)


if __name__ == "__main__":
    unittest.main()
