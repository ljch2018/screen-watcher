#!/usr/bin/env python3
"""
Tests for src/collect.py — noise filtering, dedup, similarity, storage, app inference.
"""
import hashlib
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from datetime import datetime

# Add src/ to path so we can import collect module functions
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import collect


class TestIsNoiseLine(unittest.TestCase):
    """Test noise line detection."""

    def test_empty_line(self):
        self.assertTrue(collect.is_noise_line(""))
        self.assertTrue(collect.is_noise_line("   "))

    def test_short_line(self):
        self.assertTrue(collect.is_noise_line("ab"))
        self.assertTrue(collect.is_noise_line("OK"))

    def test_pure_symbols(self):
        self.assertTrue(collect.is_noise_line("==="))
        self.assertTrue(collect.is_noise_line("---"))
        self.assertTrue(collect.is_noise_line("12345"))
        self.assertTrue(collect.is_noise_line("#$%^"))

    def test_menu_items_zh(self):
        self.assertTrue(collect.is_noise_line("文件"))
        self.assertTrue(collect.is_noise_line("编辑"))
        self.assertTrue(collect.is_noise_line("显示"))
        self.assertTrue(collect.is_noise_line("帮助"))

    def test_menu_items_en(self):
        self.assertTrue(collect.is_noise_line("File"))
        self.assertTrue(collect.is_noise_line("Edit"))
        self.assertTrue(collect.is_noise_line("View"))
        self.assertTrue(collect.is_noise_line("Help"))

    def test_ui_controls(self):
        self.assertTrue(collect.is_noise_line("100%"))
        self.assertTrue(collect.is_noise_line("×"))
        self.assertTrue(collect.is_noise_line("Tab Size: 4"))

    def test_normal_content_passes(self):
        self.assertFalse(collect.is_noise_line("这是一段正常的中文内容"))
        self.assertFalse(collect.is_noise_line("This is a normal English sentence."))
        self.assertFalse(collect.is_noise_line("def hello_world():"))
        self.assertFalse(collect.is_noise_line("如何给 Agent 增加长期记忆？"))


class TestCleanText(unittest.TestCase):
    """Test text cleaning / noise removal."""

    def test_removes_noise_lines(self):
        raw = "文件\n编辑\n显示\n这是正文内容\n帮助"
        cleaned = collect.clean_text(raw)
        self.assertIn("这是正文内容", cleaned)
        self.assertNotIn("文件", cleaned)

    def test_collapses_blank_lines(self):
        raw = "这是第一段内容\n\n\n\n\n这是第二段内容"
        cleaned = collect.clean_text(raw)
        self.assertNotIn("\n\n\n", cleaned)
        self.assertIn("这是第一段内容", cleaned)
        self.assertIn("这是第二段内容", cleaned)

    def test_empty_input(self):
        self.assertEqual(collect.clean_text(""), "")

    def test_all_noise(self):
        raw = "文件\n编辑\n显示\nOK\n×"
        cleaned = collect.clean_text(raw)
        self.assertEqual(cleaned, "")


class TestTextSimilarity(unittest.TestCase):
    """Test text similarity calculation."""

    def test_identical(self):
        text = "line1\nline2\nline3"
        self.assertAlmostEqual(collect.text_similarity(text, text), 1.0)

    def test_completely_different(self):
        a = "alpha\nbeta\ngamma"
        b = "delta\nepsilon\nzeta"
        self.assertAlmostEqual(collect.text_similarity(a, b), 0.0)

    def test_partial_overlap(self):
        a = "line1\nline2\nline3\nline4"
        b = "line1\nline2\nlineX\nlineY"
        sim = collect.text_similarity(a, b)
        self.assertAlmostEqual(sim, 0.5)

    def test_empty_strings(self):
        self.assertAlmostEqual(collect.text_similarity("", "hello"), 0.0)
        # Both empty → split gives {""}, overlap is 1/1 = 1.0
        self.assertAlmostEqual(collect.text_similarity("", ""), 1.0)


class TestIsDuplicate(unittest.TestCase):
    """Test duplicate detection."""

    def test_duplicate_found(self):
        content = "line1\nline2\nline3"
        recent = ["line1\nline2\nline3"]
        self.assertTrue(collect.is_duplicate(content, recent))

    def test_no_duplicate(self):
        content = "completely new content here"
        recent = ["something else entirely"]
        self.assertFalse(collect.is_duplicate(content, recent))

    def test_empty_recent(self):
        self.assertFalse(collect.is_duplicate("hello", []))

    def test_high_similarity_is_duplicate(self):
        content = "line1\nline2\nline3\nline4\nline5"
        similar = "line1\nline2\nline3\nline4\nlineX"
        # 4/5 = 0.8, equals threshold
        self.assertTrue(collect.is_duplicate(content, [similar]))


class TestContentHash(unittest.TestCase):
    """Test content hashing."""

    def test_deterministic(self):
        h1 = collect.content_hash("hello world")
        h2 = collect.content_hash("hello world")
        self.assertEqual(h1, h2)

    def test_different_content(self):
        h1 = collect.content_hash("hello")
        h2 = collect.content_hash("world")
        self.assertNotEqual(h1, h2)

    def test_length(self):
        h = collect.content_hash("test")
        self.assertEqual(len(h), 8)

    def test_hex_format(self):
        h = collect.content_hash("test")
        int(h, 16)  # should not raise


class TestInferAppFromText(unittest.TestCase):
    """Test app name inference from text content."""

    def test_chrome(self):
        self.assertEqual(collect.infer_app_from_text("Chrome 文件 编辑"), "Google Chrome")

    def test_safari(self):
        self.assertEqual(collect.infer_app_from_text("Safari bookmark"), "Safari")

    def test_iterm(self):
        self.assertEqual(collect.infer_app_from_text("iTerm2 Shell"), "iTerm2")

    def test_sublime(self):
        self.assertEqual(collect.infer_app_from_text("Sublime Text - main.py"), "Sublime Text")

    def test_vscode(self):
        self.assertEqual(collect.infer_app_from_text("VSCode workspace"), "Visual Studio Code")

    def test_unknown(self):
        self.assertEqual(collect.infer_app_from_text("some random text"), "")

    def test_empty(self):
        self.assertEqual(collect.infer_app_from_text(""), "")


class TestBuildFrequentLines(unittest.TestCase):
    """Test frequent line detection across records."""

    def test_finds_repeated_lines(self):
        contents = [
            "sidebar item\nunique content 1",
            "sidebar item\nunique content 2",
            "sidebar item\nunique content 3",
        ]
        freq = collect.build_frequent_lines(contents, min_count=2)
        self.assertIn("sidebar item", freq)
        self.assertNotIn("unique content 1", freq)

    def test_no_frequent_lines(self):
        contents = ["aaa bbb ccc", "ddd eee fff", "ggg hhh iii"]
        freq = collect.build_frequent_lines(contents, min_count=2)
        self.assertEqual(len(freq), 0)

    def test_ignores_short_lines(self):
        contents = ["ab\nlong line here", "ab\nanother long line"]
        freq = collect.build_frequent_lines(contents, min_count=2)
        self.assertNotIn("ab", freq)


class TestRemoveStaleLines(unittest.TestCase):
    """Test stale line removal."""

    def test_removes_stale(self):
        text = "sidebar item\nnew content here\nsidebar item 2"
        stale = {"sidebar item", "sidebar item 2"}
        result = collect.remove_stale_lines(text, stale)
        self.assertIn("new content here", result)
        self.assertNotIn("sidebar item", result)

    def test_empty_stale_set(self):
        text = "line1\nline2"
        result = collect.remove_stale_lines(text, set())
        self.assertIn("line1", result)
        self.assertIn("line2", result)


class TestMergeContents(unittest.TestCase):
    """Test content merging with line-level dedup."""

    def test_dedup_across_records(self):
        contents = [
            "line1\nline2\nline3",
            "line2\nline3\nline4",
            "line3\nline4\nline5",
        ]
        merged = collect.merge_contents(contents)
        # Each unique line should appear exactly once
        for line in ["line1", "line2", "line3", "line4", "line5"]:
            self.assertEqual(merged.count(line), 1)

    def test_preserves_order(self):
        contents = ["aaa\nbbb", "ccc\nddd"]
        merged = collect.merge_contents(contents)
        self.assertLess(merged.index("aaa"), merged.index("bbb"))
        self.assertLess(merged.index("bbb"), merged.index("ccc"))

    def test_empty_input(self):
        self.assertEqual(collect.merge_contents([]), "")

    def test_single_record(self):
        merged = collect.merge_contents(["hello\nworld"])
        self.assertIn("hello", merged)
        self.assertIn("world", merged)


class TestSaveAndLoadRecords(unittest.TestCase):
    """Test save_record and load_recent_contents with temp directory."""

    def setUp(self):
        self.tmpdir = tempfile.mkdtemp()
        self._orig_output_dir = collect.OUTPUT_DIR
        collect.OUTPUT_DIR = Path(self.tmpdir)

    def tearDown(self):
        collect.OUTPUT_DIR = self._orig_output_dir
        import shutil
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def test_save_and_load(self):
        record = {"content": "test content for save", "app": "TestApp"}
        collect.save_record(record)

        contents = collect.load_recent_contents(n=10)
        self.assertEqual(len(contents), 1)
        self.assertEqual(contents[0], "test content for save")

    def test_save_multiple(self):
        for i in range(5):
            collect.save_record({"content": f"record {i}", "app": "TestApp"})

        contents = collect.load_recent_contents(n=10)
        self.assertEqual(len(contents), 5)

    def test_load_recent_limit(self):
        for i in range(20):
            collect.save_record({"content": f"record {i}", "app": "TestApp"})

        contents = collect.load_recent_contents(n=5)
        self.assertEqual(len(contents), 5)
        self.assertEqual(contents[-1], "record 19")

    def test_load_nonexistent_date(self):
        contents = collect.load_recent_contents(n=10)
        self.assertEqual(contents, [])


class TestCompactFile(unittest.TestCase):
    """Test record compaction."""

    def setUp(self):
        self.tmpdir = tempfile.mkdtemp()
        self._orig_output_dir = collect.OUTPUT_DIR
        collect.OUTPUT_DIR = Path(self.tmpdir)

    def tearDown(self):
        collect.OUTPUT_DIR = self._orig_output_dir
        import shutil
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def test_compact_merges_same_app_window(self):
        today = datetime.now().strftime('%Y-%m-%d')
        filepath = Path(self.tmpdir) / f"{today}.jsonl"

        records = [
            {"app": "Chrome", "window_title": "Page1", "content": "line1\nline2",
             "timestamp": "2026-03-24T10:00:00"},
            {"app": "Chrome", "window_title": "Page1", "content": "line2\nline3",
             "timestamp": "2026-03-24T10:01:00"},
            {"app": "iTerm2", "window_title": "Terminal", "content": "cmd output",
             "timestamp": "2026-03-24T10:02:00"},
        ]
        with open(filepath, 'w') as f:
            for r in records:
                f.write(json.dumps(r, ensure_ascii=False) + '\n')

        collect.compact_file(today)

        compact_path = Path(self.tmpdir) / f"{today}.compact.jsonl"
        self.assertTrue(compact_path.exists())

        compacted = []
        with open(compact_path) as f:
            for line in f:
                compacted.append(json.loads(line))

        # Two groups: Chrome+Page1 and iTerm2+Terminal
        self.assertEqual(len(compacted), 2)
        self.assertEqual(compacted[0]['app'], 'Chrome')
        self.assertEqual(compacted[0]['count'], 2)
        self.assertEqual(compacted[1]['app'], 'iTerm2')
        self.assertEqual(compacted[1]['count'], 1)


if __name__ == "__main__":
    unittest.main()
