#!/usr/bin/env python3
"""
增量读取 screen-watcher 文件
支持事务性读取：只有显式 commit 才更新状态，失败时下次重试

使用方式：
  1. 读取增量：python3 read_increment.py
  2. 处理数据...
  3. 处理成功后 commit：python3 read_increment.py --commit
  4. 如果失败，不要 commit，下次会重新读取
"""
import json
import sys
from datetime import datetime
from pathlib import Path

# 配置
SIGNALS_DIR = Path.home() / "screen-watcher"
STATE_FILE = SIGNALS_DIR / ".read_state.json"
PENDING_FILE = SIGNALS_DIR / ".read_pending.json"


def get_today_file():
    """获取今天的文件路径"""
    today = datetime.now().strftime("%Y-%m-%d")
    return SIGNALS_DIR / f"{today}.jsonl"


def load_state():
    """加载读取状态"""
    if STATE_FILE.exists():
        with open(STATE_FILE, 'r') as f:
            return json.load(f)
    return {}


def save_state(state):
    """保存读取状态"""
    with open(STATE_FILE, 'w') as f:
        json.dump(state, f, indent=2)


def save_pending(pending):
    """保存待确认状态"""
    with open(PENDING_FILE, 'w') as f:
        json.dump(pending, f, indent=2)


def load_pending():
    """加载待确认状态"""
    if PENDING_FILE.exists():
        with open(PENDING_FILE, 'r') as f:
            return json.load(f)
    return {}


def commit_pending():
    """将待确认状态提交为正式状态"""
    pending = load_pending()
    if pending:
        state = load_state()
        state.update(pending)
        save_state(state)
        PENDING_FILE.unlink(missing_ok=True)
        print(f"State committed: {pending}")
        return True
    return False


def get_incremental_lines(dry_run=True, limit=None):
    """
    获取增量内容

    Args:
        dry_run: True=只读取不更新状态（默认），False=读取后立即更新状态
        limit: 限制读取的行数（None 表示不限制）

    Returns:
        (new_lines, last_line, current_line)
    """
    today_file = get_today_file()

    if not today_file.exists():
        print(f"Today's file not found: {today_file}")
        return [], 0, 0

    state = load_state()
    today_key = datetime.now().strftime("%Y-%m-%d")
    last_line = state.get(today_key, 0)

    new_lines = []
    current_line = 0

    with open(today_file, 'r') as f:
        for line in f:
            current_line += 1
            if current_line > last_line:
                new_lines.append((current_line, line.strip()))
                if limit and len(new_lines) >= limit:
                    break

    if limit and len(new_lines) >= limit:
        current_line = last_line + limit

    if new_lines:
        if dry_run:
            pending = load_pending()
            pending[today_key] = current_line
            save_pending(pending)
            print(f"Read {len(new_lines)} new records (pending commit)")
        else:
            state[today_key] = current_line
            save_state(state)
            print(f"State updated: {current_line} lines")

    return new_lines, last_line, current_line


def main():
    """命令行入口"""
    if '--commit' in sys.argv:
        if commit_pending():
            print("Increment processed, state committed")
        else:
            print("No pending state to commit")
        return

    dry_run = '--no-dry-run' not in sys.argv

    limit = None
    for i, arg in enumerate(sys.argv):
        if arg == '--limit' and i + 1 < len(sys.argv):
            try:
                limit = int(sys.argv[i + 1])
            except ValueError:
                print(f"Invalid limit: {sys.argv[i + 1]}")
                return

    new_lines, last_line, total_lines = get_incremental_lines(dry_run=dry_run, limit=limit)

    if not new_lines:
        print(f"No new content (read {total_lines} lines)")
        return

    print(f"Found {len(new_lines)} new records (line {last_line+1} - {total_lines})")
    print("=" * 60)

    for line_num, line in new_lines:
        try:
            data = json.loads(line)
            print(f"\n--- Line {line_num} ---")
            print(f"Time: {data.get('timestamp', 'N/A')}")
            print(f"App:  {data.get('app', 'N/A')}")
            print(f"Window: {data.get('window_title', 'N/A')}")
            print(f"Content:\n{data.get('content', 'N/A')}")
        except json.JSONDecodeError:
            print(f"\n--- Line {line_num} (parse error) ---")
            print(line[:200])

    print("\n" + "=" * 60)
    if dry_run:
        print(f"Read {len(new_lines)} new records")
        print(f"Run: python3 {sys.argv[0]} --commit")
    else:
        print(f"Read and updated state: {total_lines} lines")


if __name__ == "__main__":
    main()
