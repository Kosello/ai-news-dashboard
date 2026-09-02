"""RED: content worker loop must survive transient DB locks, not crash."""
import os
import socket
import uuid
from unittest.mock import patch

from django.test import SimpleTestCase

from brain.management.commands.run_content_worker import Command


class ContentWorkerLoopResilienceTests(SimpleTestCase):
    @patch("brain.management.commands.run_content_worker.run_once")
    def test_loop_survives_transient_db_lock(self, mock_run_once):
        """A database-is-locked error must not crash the worker loop."""
        from django.db.utils import OperationalError

        # First call raises a lock, second returns work, third returns None (idle)
        mock_run_once.side_effect = [
            OperationalError("database is locked"),
            "story_published",
            None,
        ]
        cmd = Command()
        with patch("time.sleep") as mock_sleep:
            # Stop the infinite loop after 3 iterations via a sentinel
            calls = []

            def bounded_run_once(worker_id):
                calls.append(worker_id)
                if len(calls) >= 3:
                    raise SystemExit(0)
                return mock_run_once(worker_id)

            with patch("brain.management.commands.run_content_worker.run_once", bounded_run_once):
                try:
                    cmd.handle(poll_seconds=0.2, once=False)
                except SystemExit:
                    pass
        # The lock error was absorbed; the loop continued to process work
        self.assertEqual(len(calls), 3)
        self.assertEqual(mock_run_once.call_count, 2)
