from contextlib import contextmanager
import sys
import types
import unittest
from unittest.mock import Mock

# No database driver is needed to exercise the transaction decisions.
sys.modules.setdefault("app.postgres_client", types.SimpleNamespace(Client=Mock))
from app.outreach_connect_retry import ConnectRetryUnavailable, retry_failed_connect_job


JOB_ID = "4d915c08-e666-40da-a33d-fcc7d2e50146"


class Cursor:
    def __init__(self, *, failed=1, processed=22):
        self.job = {
            "job_code": "100-20261209-02", "status": "failed",
            "target_count": 100, "processed_count": processed,
            "success_count": 21, "failed_count": failed,
        }
        self.counts = [
            {"status": "completed", "total": 21},
            {"status": "failed", "total": failed},
            {"status": "pending", "total": 79 - failed},
        ]
        self.commands = []
        self.rowcount = failed

    def execute(self, sql, params):
        self.commands.append((sql, params))

    def fetchone(self):
        return self.job

    def fetchall(self):
        return self.counts


def client_for(cursor):
    @contextmanager
    def connection():
        @contextmanager
        def cursor_context():
            yield cursor

        yield Mock(cursor=cursor_context)

    return Mock(connect=connection)


class RetryTests(unittest.TestCase):
    def test_preserves_completed_targets_and_requeues_remaining(self):
        cursor = Cursor()
        result = retry_failed_connect_job(JOB_ID, client=client_for(cursor))
        self.assertEqual(result["already_completed"], 21)
        self.assertEqual(result["reset_failed"], 1)
        self.assertEqual(result["not_yet_processed"], 78)
        self.assertEqual(result["remaining"], 79)
        self.assertEqual(len(cursor.commands), 5)
        self.assertTrue(all(
            "status = 'completed'" not in sql for sql, _ in cursor.commands[2:]
        ))

    def test_rejects_inconsistent_counters_before_writing(self):
        cursor = Cursor(processed=23)
        with self.assertRaisesRegex(ConnectRetryUnavailable, "counters"):
            retry_failed_connect_job(JOB_ID, client=client_for(cursor))
        self.assertEqual(len(cursor.commands), 2)


if __name__ == "__main__":
    unittest.main()
