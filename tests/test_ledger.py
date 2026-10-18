import json
import tempfile
import unittest
from pathlib import Path
from lib.ledger import record_prediction, verify_prediction, settle_all_due


class TestLedger(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.ledger_path = Path(self.temp_dir.name) / "ledger.jsonl"

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_record_prediction(self):
        entry = record_prediction(
            statement="echo check",
            source_cmd="echo 'hello world'",
            success_regex="hello",
            horizon_seconds=10,
            ledger_path=self.ledger_path,
        )
        self.assertTrue(self.ledger_path.exists())
        self.assertEqual(entry["status"], "PENDING")
        self.assertEqual(entry["statement"], "echo check")

    def test_verify_prediction_success(self):
        entry = {
            "statement": "test true",
            "source_cmd": "echo 'build passed successfully'",
            "success_regex": "passed",
        }
        res = verify_prediction(entry)
        self.assertEqual(res["status"], "CONFIRMED")
        self.assertEqual(res["exit_code"], 0)

    def test_verify_prediction_failure(self):
        entry = {
            "statement": "test false",
            "source_cmd": "echo 'build error'",
            "success_regex": "passed",
        }
        res = verify_prediction(entry)
        self.assertEqual(res["status"], "REFUTED")


if __name__ == "__main__":
    unittest.main()
