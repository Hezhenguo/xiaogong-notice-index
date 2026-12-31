import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
from http.client import RemoteDisconnected
from urllib.error import HTTPError

import collect


class CollectorTests(unittest.TestCase):
    def response(self, data=b"ok"):
        response = Mock()
        response.status = 200
        response.read.return_value = data
        from unittest.mock import MagicMock
        context = MagicMock()
        context.__enter__.return_value = response
        return context

    @patch("collect.time.sleep")
    def test_disconnect_then_success(self, sleep):
        opener = Mock()
        opener.open.side_effect = [RemoteDisconnected("closed"), self.response()]
        self.assertEqual(collect.read_channel(opener, "2"), b"ok")
        self.assertEqual(opener.open.call_count, 2)
        sleep.assert_called_once_with(3)

    @patch("collect.time.sleep")
    def test_persistent_disconnect(self, sleep):
        opener = Mock()
        opener.open.side_effect = RemoteDisconnected("closed")
        with self.assertRaises(RemoteDisconnected):
            collect.read_channel(opener, "2")
        self.assertEqual(opener.open.call_count, 2)

    @patch("collect.time.sleep")
    def test_no_retry_access_denied_or_rate_limit(self, sleep):
        for status in (403, 429):
            opener = Mock()
            opener.open.side_effect = HTTPError("https://example.invalid", status, "denied", {}, None)
            with self.assertRaises(HTTPError):
                collect.read_channel(opener, "2")
            self.assertEqual(opener.open.call_count, 1)
        sleep.assert_not_called()

    @patch("collect.time.sleep")
    def test_retry_after_is_respected(self, sleep):
        opener = Mock()
        opener.open.side_effect = HTTPError("https://example.invalid", 503, "busy", {"Retry-After": "60"}, None)
        with self.assertRaises(HTTPError):
            collect.read_channel(opener, "2")
        self.assertEqual(opener.open.call_count, 1)
        sleep.assert_not_called()

    def fixture(self):
        return {"checked": {"2": "last verified"}, "pages": {"2": [
            ["Sample A", "2026-12-01", 100],
            ["Sample B", "2026-12-02", 101],
            ["Sample C", "2026-12-03", 102],
        ]}}

    def test_rollover_preserves_previous_snapshot(self):
        old = self.fixture()
        candidate = {"checked": {"2": "new attempt"}, "pages": {"2": [["New year", "2027-01-02", 103]]}}
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "index.json"
            original = json.dumps(old)
            path.write_text(original, encoding="utf-8")
            with patch("collect.collect", return_value=candidate):
                with self.assertRaisesRegex(ValueError, "contracted"):
                    collect.refresh(path)
            self.assertEqual(path.read_text(encoding="utf-8"), original)

    def test_failure_does_not_change_snapshot(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "index.json"
            original = json.dumps(self.fixture())
            path.write_text(original, encoding="utf-8")
            with patch("collect.collect", side_effect=RemoteDisconnected("closed")):
                with self.assertRaises(RemoteDisconnected):
                    collect.refresh(path)
            self.assertEqual(path.read_text(encoding="utf-8"), original)

    def test_complete_recovery_updates_snapshot(self):
        old = self.fixture()
        candidate = self.fixture()
        candidate["checked"]["2"] = "new verified"
        candidate["pages"]["2"].append(["New year", "2027-01-02", 103])
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "index.json"
            path.write_text(json.dumps(old), encoding="utf-8")
            with patch("collect.collect", return_value=candidate):
                collect.refresh(path)
            self.assertEqual(json.loads(path.read_text(encoding="utf-8")), candidate)
            self.assertFalse(path.with_suffix(".json.tmp").exists())


if __name__ == "__main__":
    unittest.main()
