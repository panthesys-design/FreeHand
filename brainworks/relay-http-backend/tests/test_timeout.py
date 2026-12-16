import sys
import unittest
from pathlib import Path

BASE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BASE))
import relay_chat  # noqa: E402
import relay_worker as rw  # noqa: E402


class DecisionTimeoutReceipt(unittest.TestCase):
    def test_timeout_replaces_the_generic_gateway_error(self):
        receipt = {"status": "FAILED", "error": "127.0.0.1 is failing (HTTP 504)", "runtime_exit": 99}
        got = rw.decision_timeout_receipt(receipt, 7, 60)
        self.assertEqual(got["status"], "INCOMPLETE")
        self.assertEqual(got["stop_reason"], "DECISION_TIMEOUT")
        self.assertEqual(got["error"], "no chat decision within 60 s (decision_timeout_s); waiting for request 7")
        self.assertEqual(got["runtime_exit"], 99)  # the rest of the receipt is kept

    def test_relay_chat_prints_decision_timeout_before_cannot_verify(self):
        self.assertEqual(relay_chat.stop_reason({"status": "INCOMPLETE", "stop_reason": "DECISION_TIMEOUT"}),
                         "DECISION_TIMEOUT")
        self.assertEqual(relay_chat.stop_reason({"status": "INCOMPLETE"}), "CANNOT_VERIFY")
