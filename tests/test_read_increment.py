#!/usr/bin/env python3
"""
Tests for skills/work-insights/scripts/read_increment.py
"""
import json
import os
import sys
import tempfile
import shutil
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "skills" / "work-insights" / "scripts"))

import read_increment


class TestReadIncrement(unittest.TestCase):
    """Test incremental reading with commit/rollback."""

    def setUp(self):
        self.tmpdir = tempfile.mkdtemp()
        self._orig_signals_dir = read_increment.SIGNALS_DIR
        self._orig_state_file = read_increment.STATE_FILE
        self._orig_pending_file = read_increment.PENDING_FILE

        read_increment.SIGNALS_DIR = Path(self.tmpdir)
        read_increment.STATE_FILE = Path(self.tmpdir) / ".read_state.json"
        read_increment.PENDING_FILE = Path(self.tmpdir) / ".read_pending.json"

    def tearDown(self):
        read_increment.SIGNALS_DIR = self._orig_signals_dir
        read_increment.STATE_FILE = self._orig_state_file
        read_increment.PENDING_FILE = self._orig_pending_file
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def _write_today_file(self, records):
        today = datetime.now().strftime("%Y-%m-%d")
        filepath = Path(self.tmpdir) / f"{today}.jsonl"
        with open(filepath, 'w') as f:
            for r in records:
                f.write(json.dumps(r, ensure_ascii=False) + '\n')

    def test_read_all_lines_first_time(self):
        self._write_today_file([
            {"app": "Chrome", "content": "page 1"},
            {"app": "Chrome", "content": "page 2"},
            {"app": "iTerm2", "content": "terminal"},
        ])

        lines, last, current = read_increment.get_incremental_lines(dry_run=True)
        self.assertEqual(len(lines), 3)
        self.assertEqual(last, 0)
        self.assertEqual(current, 3)

    def test_incremental_after_commit(self):
        self._write_today_file([
            {"app": "Chrome", "content": "page 1"},
            {"app": "Chrome", "content": "page 2"},
        ])

        # First read
        read_increment.get_incremental_lines(dry_run=True)
        read_increment.commit_pending()

        # Add more records
        today = datetime.now().strftime("%Y-%m-%d")
        filepath = Path(self.tmpdir) / f"{today}.jsonl"
        with open(filepath, 'a') as f:
            f.write(json.dumps({"app": "Safari", "content": "page 3"}) + '\n')

        # Second read should only get the new one
        lines, last, current = read_increment.get_incremental_lines(dry_run=True)
        self.assertEqual(len(lines), 1)
        self.assertEqual(last, 2)
        self.assertEqual(current, 3)

    def test_dry_run_does_not_update_state(self):
        self._write_today_file([{"app": "Chrome", "content": "test"}])

        read_increment.get_incremental_lines(dry_run=True)

        # State file should NOT exist
        self.assertFalse(read_increment.STATE_FILE.exists())
        # Pending file SHOULD exist
        self.assertTrue(read_increment.PENDING_FILE.exists())

    def test_commit_moves_pending_to_state(self):
        self._write_today_file([{"app": "Chrome", "content": "test"}])

        read_increment.get_incremental_lines(dry_run=True)
        read_increment.commit_pending()

        self.assertTrue(read_increment.STATE_FILE.exists())
        self.assertFalse(read_increment.PENDING_FILE.exists())

        state = read_increment.load_state()
        today = datetime.now().strftime("%Y-%m-%d")
        self.assertEqual(state[today], 1)

    def test_no_commit_on_failure_allows_reread(self):
        self._write_today_file([
            {"app": "Chrome", "content": "important data"},
        ])

        # Read but don't commit (simulating processing failure)
        lines1, _, _ = read_increment.get_incremental_lines(dry_run=True)
        self.assertEqual(len(lines1), 1)

        # Remove pending to simulate failure recovery
        read_increment.PENDING_FILE.unlink(missing_ok=True)

        # Should re-read the same data
        lines2, _, _ = read_increment.get_incremental_lines(dry_run=True)
        self.assertEqual(len(lines2), 1)

    def test_limit_parameter(self):
        self._write_today_file([
            {"app": "A", "content": f"record {i}"} for i in range(10)
        ])

        lines, last, current = read_increment.get_incremental_lines(dry_run=True, limit=3)
        self.assertEqual(len(lines), 3)
        self.assertEqual(current, 3)

    def test_empty_file(self):
        # No file exists
        lines, last, current = read_increment.get_incremental_lines(dry_run=True)
        self.assertEqual(len(lines), 0)

    def test_no_new_content(self):
        self._write_today_file([{"app": "Chrome", "content": "test"}])

        read_increment.get_incremental_lines(dry_run=False)

        # Second read should find nothing new
        lines, _, _ = read_increment.get_incremental_lines(dry_run=True)
        self.assertEqual(len(lines), 0)

    def test_load_state_empty(self):
        state = read_increment.load_state()
        self.assertEqual(state, {})

    def test_commit_no_pending(self):
        result = read_increment.commit_pending()
        self.assertFalse(result)


if __name__ == "__main__":
    unittest.main()
