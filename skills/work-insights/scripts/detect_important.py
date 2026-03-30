#!/usr/bin/env python3
"""
重要信息检测器
从屏幕活动内容中检测需要主动提醒的重要信息

可通过环境变量 SCREEN_WATCHER_USER 配置用户名（逗号分隔）
例如：SCREEN_WATCHER_USER="alice,Alice Wang" python3 detect_important.py "<content>"
"""

import json
import os
import re
import sys
from datetime import datetime
from typing import List, Dict

# 用户名配置（通过环境变量设置）
USER_NAMES = [n.strip() for n in os.environ.get("SCREEN_WATCHER_USER", "").split(",") if n.strip()]


def detect_meeting_reminder(content: str, current_time: datetime) -> List[Dict]:
    """检测会议提醒"""
    alerts = []

    patterns = [
        r'(\d{1,2}:\d{2})\s*[-~至]\s*(\d{1,2}:\d{2}).*?(会议|日会|评审|对齐|讨论|meeting|standup|sync)',
        r'(会议|日会|评审|对齐|讨论|meeting|standup|sync).*?(\d{1,2}:\d{2})',
        r'(\d{1,2}:\d{2}).*?(会议|日会|评审|对齐|讨论|meeting|standup|sync)',
        r'(下午|上午|晚上)\s*(\d{1,2})[:点](\d{2})?.*?(会议|日会|评审|对齐|讨论)',
    ]

    for pattern in patterns:
        for match in re.finditer(pattern, content, re.IGNORECASE):
            groups = match.groups()
            time_str = None
            meeting_type = None

            if len(groups) == 3 and pattern == patterns[0]:
                time_str = groups[0]
                meeting_type = groups[2]
            elif len(groups) == 2:
                if ':' in groups[0] or groups[0].isdigit():
                    time_str = groups[0] if ':' in groups[0] else f"{groups[0]}:00"
                    meeting_type = groups[1]
                else:
                    time_str = groups[1]
                    meeting_type = groups[0]
            elif len(groups) == 4 and pattern == patterns[3]:
                hour = int(groups[1])
                minute = groups[2] if groups[2] else '00'
                time_str = f"{hour}:{minute}"
                meeting_type = groups[3]

            if time_str and meeting_type:
                try:
                    if ':' not in time_str:
                        time_str = f"{time_str}:00"

                    meeting_time = datetime.strptime(time_str, "%H:%M").replace(
                        year=current_time.year,
                        month=current_time.month,
                        day=current_time.day
                    )

                    time_diff = (meeting_time - current_time).total_seconds()

                    if time_diff > 0:
                        hours_left = int(time_diff // 3600)
                        minutes_left = int((time_diff % 3600) // 60)

                        if time_diff < 15 * 60:
                            priority = 'high'
                            time_hint = f"{minutes_left}m"
                        elif time_diff < 3600:
                            priority = 'medium'
                            time_hint = f"{minutes_left}m"
                        else:
                            priority = 'low'
                            time_hint = f"{hours_left}h{minutes_left}m"

                        alerts.append({
                            'type': 'meeting_reminder',
                            'priority': priority,
                            'time': time_str,
                            'content': meeting_type,
                            'time_left': time_hint,
                            'message': f'Meeting in {time_hint} ({time_str}): {meeting_type}'
                        })
                except Exception:
                    pass

    return alerts


def detect_mention(content: str) -> List[Dict]:
    """检测 @提及"""
    alerts = []

    if not USER_NAMES:
        return alerts

    for name in USER_NAMES:
        patterns = [
            rf'@{re.escape(name)}',
            r'@全员|@全体成员|@everyone|@here|@channel',
        ]

        for pattern in patterns:
            if re.search(pattern, content, re.IGNORECASE):
                matches = list(re.finditer(pattern, content, re.IGNORECASE))
                for match in matches:
                    start = max(0, match.start() - 50)
                    end = min(len(content), match.end() + 100)
                    context = content[start:end].strip()

                    alerts.append({
                        'type': 'mention',
                        'priority': 'high',
                        'content': context,
                        'message': f'Mentioned: {context[:100]}...'
                    })

    return alerts


def detect_stuck_problem(content: str, history: List[str]) -> List[Dict]:
    """检测问题卡住（需要历史记录支持）"""
    alerts = []

    problem_patterns = [
        r'报错|错误|失败|异常',
        r'bug|Bug|BUG',
        r'超时|timeout',
        r'Cannot|Error|Exception|FATAL',
        r'不支持|不兼容',
    ]

    problem_desc = None

    for pattern in problem_patterns:
        if re.search(pattern, content, re.IGNORECASE):
            matches = list(re.finditer(pattern, content, re.IGNORECASE))
            if matches:
                start = max(0, matches[0].start() - 30)
                end = min(len(content), matches[0].end() + 100)
                problem_desc = content[start:end].strip()

    if problem_desc:
        alerts.append({
            'type': 'stuck_problem',
            'priority': 'medium',
            'problem': problem_desc,
            'message': f'Problem detected: {problem_desc[:80]}...'
        })

    return alerts


def detect_deadline(content: str, current_time: datetime) -> List[Dict]:
    """检测截止提醒"""
    alerts = []

    today_patterns = [
        r'今天.*?(完成|上线|交付|提交)',
        r'(完成|上线|交付|提交).*?今天',
        r'today.*?(due|deadline|ship|deliver)',
        r'(due|deadline|ship|deliver).*?today',
    ]

    for pattern in today_patterns:
        if re.search(pattern, content, re.IGNORECASE):
            matches = list(re.finditer(pattern, content, re.IGNORECASE))
            for match in matches:
                start = max(0, match.start() - 50)
                end = min(len(content), match.end() + 50)
                task = content[start:end].strip()

                if 9 <= current_time.hour < 18:
                    alerts.append({
                        'type': 'deadline',
                        'priority': 'high',
                        'task': task,
                        'message': f'Due today: {task}'
                    })

    return alerts


def detect_waiting_reply(content: str) -> List[Dict]:
    """检测等待回复"""
    alerts = []

    patterns = [
        r'等.*?(回复|确认|对齐)',
        r'(pending|Pending|PENDING)',
        r'待.*?(确认|回复)',
        r'waiting\s+(?:for|on)',
    ]

    for pattern in patterns:
        if re.search(pattern, content, re.IGNORECASE):
            matches = list(re.finditer(pattern, content, re.IGNORECASE))
            for match in matches:
                start = max(0, match.start() - 30)
                end = min(len(content), match.end() + 30)
                waiting_for = content[start:end].strip()

                alerts.append({
                    'type': 'waiting_reply',
                    'priority': 'medium',
                    'content': waiting_for,
                    'message': f'Waiting: {waiting_for}'
                })

    return alerts


def detect_important(content: str, history: List[str] = None) -> List[Dict]:
    """
    检测重要信息的主函数

    Args:
        content: 屏幕活动内容
        history: 历史内容列表（可选，用于检测重复问题）

    Returns:
        重要提醒列表
    """
    current_time = datetime.now()
    all_alerts = []

    all_alerts.extend(detect_meeting_reminder(content, current_time))
    all_alerts.extend(detect_mention(content))
    if history:
        all_alerts.extend(detect_stuck_problem(content, history))
    all_alerts.extend(detect_deadline(content, current_time))
    all_alerts.extend(detect_waiting_reply(content))

    # 去重
    seen = set()
    unique_alerts = []
    for alert in all_alerts:
        key = alert.get('message', '')
        if key not in seen:
            seen.add(key)
            unique_alerts.append(alert)

    # 按优先级排序
    priority_order = {'high': 0, 'medium': 1, 'low': 2}
    unique_alerts.sort(key=lambda x: priority_order.get(x.get('priority', 'low'), 2))

    return unique_alerts


def main():
    """命令行入口"""
    if len(sys.argv) < 2:
        print("Usage: python detect_important.py <content>")
        print("Set SCREEN_WATCHER_USER env to configure @mention detection")
        sys.exit(1)

    content = sys.argv[1]
    alerts = detect_important(content)

    if alerts:
        print(json.dumps(alerts, ensure_ascii=False, indent=2))
    else:
        print("[]")


if __name__ == "__main__":
    main()
