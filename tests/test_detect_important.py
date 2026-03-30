#!/usr/bin/env python3
"""
Tests for skills/work-insights/scripts/detect_important.py
"""
import os
import sys
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "skills" / "work-insights" / "scripts"))

import detect_important


class TestDetectMeetingReminder(unittest.TestCase):
    """Test meeting detection from screen content."""

    def test_meeting_with_time_range(self):
        now = datetime.now().replace(hour=9, minute=0, second=0)
        content = "10:00-11:00 产品需求评审会议"
        alerts = detect_important.detect_meeting_reminder(content, now)
        self.assertTrue(len(alerts) > 0)
        self.assertEqual(alerts[0]['type'], 'meeting_reminder')

    def test_meeting_keyword_with_time(self):
        now = datetime.now().replace(hour=13, minute=0, second=0)
        content = "14:00 团队日会"
        alerts = detect_important.detect_meeting_reminder(content, now)
        self.assertTrue(len(alerts) > 0)

    def test_high_priority_within_15min(self):
        now = datetime.now().replace(hour=9, minute=50, second=0)
        content = "10:00 技术评审"
        alerts = detect_important.detect_meeting_reminder(content, now)
        high = [a for a in alerts if a['priority'] == 'high']
        self.assertTrue(len(high) > 0)

    def test_no_meeting(self):
        now = datetime.now().replace(hour=10, minute=0, second=0)
        content = "正在编写代码，测试功能正常"
        alerts = detect_important.detect_meeting_reminder(content, now)
        self.assertEqual(len(alerts), 0)

    def test_past_meeting_ignored(self):
        now = datetime.now().replace(hour=15, minute=0, second=0)
        content = "10:00 晨会"
        alerts = detect_important.detect_meeting_reminder(content, now)
        self.assertEqual(len(alerts), 0)

    def test_english_meeting(self):
        now = datetime.now().replace(hour=9, minute=0, second=0)
        content = "10:30 team standup"
        alerts = detect_important.detect_meeting_reminder(content, now)
        self.assertTrue(len(alerts) > 0)


class TestDetectMention(unittest.TestCase):
    """Test @mention detection."""

    def setUp(self):
        self._orig = detect_important.USER_NAMES[:]
        detect_important.USER_NAMES.clear()
        detect_important.USER_NAMES.extend(["alice", "Alice Wang"])

    def tearDown(self):
        detect_important.USER_NAMES.clear()
        detect_important.USER_NAMES.extend(self._orig)

    def test_mention_detected(self):
        content = "请 @alice 看一下这个问题"
        alerts = detect_important.detect_mention(content)
        self.assertTrue(len(alerts) > 0)
        self.assertEqual(alerts[0]['type'], 'mention')
        self.assertEqual(alerts[0]['priority'], 'high')

    def test_mention_everyone(self):
        content = "@全体成员 明天放假"
        alerts = detect_important.detect_mention(content)
        self.assertTrue(len(alerts) > 0)

    def test_no_mention(self):
        content = "普通的工作内容，没有提及任何人"
        alerts = detect_important.detect_mention(content)
        self.assertEqual(len(alerts), 0)

    def test_no_user_configured(self):
        detect_important.USER_NAMES.clear()
        content = "@someone hello"
        alerts = detect_important.detect_mention(content)
        self.assertEqual(len(alerts), 0)


class TestDetectStuckProblem(unittest.TestCase):
    """Test stuck problem detection."""

    def test_error_detected(self):
        content = "运行出错：Cannot connect to database"
        alerts = detect_important.detect_stuck_problem(content, ["previous content"])
        self.assertTrue(len(alerts) > 0)
        self.assertEqual(alerts[0]['type'], 'stuck_problem')

    def test_bug_detected(self):
        content = "发现一个 Bug：数据没有正确保存"
        alerts = detect_important.detect_stuck_problem(content, ["old"])
        self.assertTrue(len(alerts) > 0)

    def test_exception_detected(self):
        content = "TypeError: cannot read property of undefined"
        alerts = detect_important.detect_stuck_problem(content, ["old"])
        self.assertTrue(len(alerts) > 0)

    def test_normal_content(self):
        content = "代码运行正常，所有测试通过"
        alerts = detect_important.detect_stuck_problem(content, ["old"])
        self.assertEqual(len(alerts), 0)


class TestDetectDeadline(unittest.TestCase):
    """Test deadline detection."""

    def test_today_deadline_zh(self):
        now = datetime.now().replace(hour=14, minute=0)
        content = "这个功能需要今天完成上线"
        alerts = detect_important.detect_deadline(content, now)
        self.assertTrue(len(alerts) > 0)
        self.assertEqual(alerts[0]['type'], 'deadline')

    def test_today_deadline_en(self):
        now = datetime.now().replace(hour=10, minute=0)
        content = "This feature is due today"
        alerts = detect_important.detect_deadline(content, now)
        self.assertTrue(len(alerts) > 0)

    def test_no_deadline(self):
        now = datetime.now().replace(hour=10, minute=0)
        content = "明天可以提交代码"
        alerts = detect_important.detect_deadline(content, now)
        self.assertEqual(len(alerts), 0)

    def test_outside_work_hours(self):
        now = datetime.now().replace(hour=22, minute=0)
        content = "今天完成提交"
        alerts = detect_important.detect_deadline(content, now)
        self.assertEqual(len(alerts), 0)


class TestDetectWaitingReply(unittest.TestCase):
    """Test waiting-for-reply detection."""

    def test_waiting_zh(self):
        content = "等 Bob 回复后再继续"
        alerts = detect_important.detect_waiting_reply(content)
        self.assertTrue(len(alerts) > 0)
        self.assertEqual(alerts[0]['type'], 'waiting_reply')

    def test_pending(self):
        content = "PR status: Pending review"
        alerts = detect_important.detect_waiting_reply(content)
        self.assertTrue(len(alerts) > 0)

    def test_waiting_en(self):
        content = "waiting for approval from team lead"
        alerts = detect_important.detect_waiting_reply(content)
        self.assertTrue(len(alerts) > 0)

    def test_no_waiting(self):
        content = "所有任务已完成，可以下班了"
        alerts = detect_important.detect_waiting_reply(content)
        self.assertEqual(len(alerts), 0)


class TestDetectImportant(unittest.TestCase):
    """Test the main detect_important aggregator."""

    def test_dedup_alerts(self):
        now = datetime.now().replace(hour=9, minute=50)
        # Content that triggers the same meeting alert multiple times
        content = "10:00 会议 讨论需求\n10:00 会议 讨论设计"
        alerts = detect_important.detect_important(content)
        messages = [a['message'] for a in alerts]
        # Should be deduplicated
        self.assertEqual(len(messages), len(set(messages)))

    def test_priority_sorting(self):
        detect_important.USER_NAMES.clear()
        detect_important.USER_NAMES.append("testuser")
        now = datetime.now().replace(hour=14, minute=0)
        content = "@testuser 今天完成提交\n等确认后再说\nPending review"
        alerts = detect_important.detect_important(content)
        if len(alerts) >= 2:
            priorities = [a['priority'] for a in alerts]
            order = {'high': 0, 'medium': 1, 'low': 2}
            for i in range(len(priorities) - 1):
                self.assertLessEqual(order[priorities[i]], order[priorities[i + 1]])
        detect_important.USER_NAMES.clear()

    def test_empty_content(self):
        alerts = detect_important.detect_important("")
        self.assertEqual(alerts, [])


if __name__ == "__main__":
    unittest.main()
