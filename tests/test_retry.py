"""A "too many requests" reply (HTTP 429) is tried again after a short wait, inside the call's own time limit.

Nothing is sent anywhere: the network call and the wait are replaced by fakes.
Run: python3 tests/test_retry.py
"""
import email.message, io, json, os, sys, unittest, urllib.error
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "guards"))
import shared as j  # noqa: E402


def http_error(code, retry_after=None):
    h = email.message.Message()
    if retry_after is not None:
        h["Retry-After"] = str(retry_after)
    return urllib.error.HTTPError("https://example.invalid", code, "x", h, io.BytesIO(b'{"error":"x"}'))


class Reply(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def ok():
    return Reply(json.dumps({"answers": {}}).encode())


class Retry(unittest.TestCase):
    def run_post(self, replies, timeout=120):
        with mock.patch.object(j, "api_key", return_value="k"), \
             mock.patch.object(j.urllib.request, "urlopen", side_effect=replies) as net, \
             mock.patch.object(j.time, "sleep") as sleep:
            try:
                out = j.post({"model": "m"}, timeout=timeout)
            except Exception as e:
                out = e
        return out, net.call_count, [c.args[0] for c in sleep.call_args_list]

    def test_429_then_answer_is_retried(self):
        out, tries, waits = self.run_post([http_error(429), ok()])
        self.assertEqual(out, {"answers": {}})
        self.assertEqual(tries, 2)
        self.assertEqual(waits, [j.RETRY_WAITS[0]])

    def test_gives_up_after_the_listed_waits(self):
        out, tries, waits = self.run_post([http_error(429)] * 10)
        self.assertIsInstance(out, j.JudgeUnavailable)
        self.assertIn("429", str(out))
        self.assertEqual(tries, len(j.RETRY_WAITS) + 1)
        self.assertEqual(waits, list(j.RETRY_WAITS))

    def test_no_wait_when_the_time_limit_is_too_short(self):
        out, tries, waits = self.run_post([http_error(429), ok()], timeout=3)
        self.assertIsInstance(out, j.JudgeUnavailable)
        self.assertEqual((tries, waits), (1, []))

    def test_service_asked_wait_is_used_when_longer(self):
        out, tries, waits = self.run_post([http_error(429, retry_after=7), ok()])
        self.assertEqual(waits, [7])

    def test_service_asked_wait_past_the_time_limit_is_not_waited(self):
        out, tries, waits = self.run_post([http_error(429, retry_after=600), ok()], timeout=20)
        self.assertIsInstance(out, j.JudgeUnavailable)
        self.assertEqual((tries, waits), (1, []))

    def test_other_errors_are_not_retried(self):
        out, tries, waits = self.run_post([http_error(400), ok()])
        self.assertIsInstance(out, j.ContentRejected)
        out2, tries2, waits2 = self.run_post([http_error(500), ok()])
        self.assertIsInstance(out2, j.JudgeUnavailable)
        self.assertEqual((tries, waits, tries2, waits2), (1, [], 1, []))


if __name__ == "__main__":
    unittest.main()
