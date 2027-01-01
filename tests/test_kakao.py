"""카카오 장애·토큰 만료 때 전체가 멈추지 않는지 확인 (실제 전송 없음)."""
import os
import unittest
from unittest import mock

import requests

from stockalert import __main__ as app
from stockalert import kakao as k
from stockalert import push

ENV = {"KAKAO_REST_API_KEY": "x", "KAKAO_REFRESH_TOKEN": "y", "NTFY_TOPIC": "t"}


def resp(code, text="{}", body=None):
    r = mock.Mock(status_code=code, text=text)
    r.json.return_value = body or {}
    return r


OK_TOKEN = resp(200, body={"access_token": "a"})
OK_SEND = resp(200, body={"result_code": 0})
BAD_TOKEN = resp(400, '{"error":"invalid_grant","error_code":"KOE322"}')


@mock.patch.dict(os.environ, ENV)
@mock.patch.object(k.time, "sleep")
class KakaoTest(unittest.TestCase):
    def test_invalid_token_does_not_raise(self, _):
        with mock.patch.object(k.requests, "post", return_value=BAD_TOKEN) as p:
            c = k.Kakao()
            c.text("a", "https://x")
            c.text("b", "https://x")
        self.assertTrue(c.need_login)
        self.assertEqual((c.sent, c.failed, p.call_count), (0, 2, 1))

    def test_connect_timeout_retries(self, _):
        seq = [requests.exceptions.ConnectTimeout(), OK_TOKEN, OK_SEND]
        with mock.patch.object(k.requests, "post", side_effect=seq):
            c = k.Kakao()
            c.text("a", "https://x")
        self.assertEqual((c.sent, c.failed, c.need_login), (1, 0, False))

    def test_read_timeout_on_send_is_not_retried(self, _):
        seq = [OK_TOKEN, requests.exceptions.ReadTimeout()]
        with mock.patch.object(k.requests, "post", side_effect=seq) as p:
            c = k.Kakao()
            c.text("a", "https://x")
        self.assertEqual((c.failed, p.call_count), (1, 2))

    def _main(self, state):
        def watch(cfg, st, kakao, force=False):
            kakao.text("a", "https://x")
        with mock.patch.object(k.requests, "post", return_value=BAD_TOKEN), \
                mock.patch("stockalert.watch.run_watch", watch), \
                mock.patch.object(app, "load_state", return_value=state), \
                mock.patch.object(app, "save_state") as save, \
                mock.patch.object(app.push, "notice", return_value=True) as notice, \
                mock.patch("sys.argv", ["stockalert", "watch"]):
            code = app.main()
        return code, save.called, notice.call_count

    def test_main_reminds_once_a_day(self, _):
        state = {}
        self.assertEqual(self._main(state), (0, True, 1))
        self.assertEqual(self._main(state), (0, True, 0))


if __name__ == "__main__":
    unittest.main()