#!/usr/bin/env python3
"""
screen-watcher — macOS 屏幕内容自动采集器（VLM 方案）

原理：定期截屏 + VLM 视觉语言模型提取屏幕语义内容，记录你看到的一切。
无需任何浏览器配置或权限设置。

输出格式：追加写入 ~/screen-watcher/YYYY-MM-DD.jsonl，每行一条 JSON 记录。

使用方式：
  python3 src/collect.py                # 单次采集
  python3 src/collect.py --daemon 30    # 每隔 30 秒循环采集（前台运行）
  python3 src/collect.py --install      # 安装 launchd 定时任务（推荐，后台常驻）
  python3 src/collect.py --uninstall    # 卸载 launchd 定时任务
  python3 src/collect.py --show-today   # 打印今日采集摘要
"""

import subprocess
import json
import os
import re
import sys
import time
import argparse
import hashlib
import tempfile
from datetime import datetime
from pathlib import Path

# ── 配置 ──────────────────────────────────────────────────────────────────────
OUTPUT_DIR = Path.home() / "screen-watcher"
SCREENSHOT_DIR = OUTPUT_DIR / "screenshots"
MIN_CONTENT_LENGTH = 50        # 内容少于此字数不记录
MAX_CONTENT_LENGTH = 10000     # 正文最多保留字符数
SIMILARITY_THRESHOLD = 0.8     # 文本相似度阈值，高于此值视为重复
DISPLAY_SEPARATOR = "__DISPLAY_SEP__"
LAUNCHD_LABEL = "com.screen-watcher"
LAUNCHD_PLIST = Path.home() / "Library/LaunchAgents" / f"{LAUNCHD_LABEL}.plist"
LOCK_FILE = OUTPUT_DIR / ".collector.lock"
LAST_HASH_FILE = OUTPUT_DIR / ".last_screenshot_hash"


# 截屏工具路径（用于截取前台窗口 + OCR）
SCRIPT_DIR = Path(__file__).resolve().parent
CAPTURE_SWIFT_SRC = SCRIPT_DIR / "screen_capture.swift"
CAPTURE_BINARY = SCRIPT_DIR / "screen_capture"

# VLM 配置（用 qwen3-vl 替代 macOS Vision OCR）
OLLAMA_BIN = "/opt/homebrew/bin/ollama"
VLM_MODEL = "qwen3.5:4b"
VLM_PROMPT = "提取屏幕中的核心文字内容。保留窗口标题、群名、文档标题等上下文信息。忽略菜单栏、按钮、图标等UI控件。聊天用「人名:内容」格式，开头注明群名。简洁输出，不要解释。"

# 噪声过滤规则
NOISE_PATTERNS = [
    # macOS 菜单栏单项
    re.compile(r'^(文件|编辑|显示|前往|窗口|帮助|联系人|历史记录|书签|个人资料|标签页)$'),
    re.compile(r'^(File|Edit|View|Window|Help|Selection|Find|Goto|Tools|Project|Session|Scripts|Profiles|Shell)$'),
    # 应用名+菜单栏组合
    re.compile(r'^(iTerm2|Sublime Text|Chrome|Safari|访达|Finder|Terminal|Warp|VSCode|Visual Studio Code)\s*(文件|编辑|显示|窗口|帮助|Shell|Edit|View|Window|Help|File|Selection|Find|Goto|Tools|Project|Session|Scripts|Profiles)', re.IGNORECASE),
    # 常见 UI 控件 / 状态文字
    re.compile(r'^(录制中|共享中|计时器|搜索或邀请|正在共享屏幕|Q 搜索|搜索\s*[\(（]|插入\s*[v<~]|正文\s*[v<~])'),
    re.compile(r'^正在讲话[:：]'),                    # 会议"正在讲话"提示
    re.compile(r'^\d+%$'),                           # 纯百分比如 "100%"
    re.compile(r'^[②◎〇①③④⑤⑥⑦⑧⑨⑩]+$'),           # 纯圆圈数字符号
    re.compile(r'^[×✕✖✗xX]\s*$'),                    # 关闭按钮
    re.compile(r'^(Z 批注|囚 批注|=\d+\+?|99\+)$'),  # 批注/未读角标
    re.compile(r'^\+\d+ Lines?$', re.IGNORECASE),    # "+27 Lines" 折叠提示
    re.compile(r'^(Running|Tip:|Hit\s+shift)'),      # 终端 UI 提示
    re.compile(r'^© 保存于'),                         # 文档保存提示
    re.compile(r'^口 所有书签$'),                      # 书签栏
    # 浏览器书签栏常见项（带圆圈数字/符号前缀的短书签名）
    re.compile(r'^[①②③④⑤⑥⑦⑧⑨⑩⑪⑫豆可訂]\s+\S{1,15}$'),
    # 编辑器状态栏（Sublime Text 等）
    re.compile(r'^(UNREGISTERED|Tab Size:\s*\d|Spaces:\s*\d|Line\s+\d|Col(umn)?\s+\d)'),
    re.compile(r'^\d+\s*(lines?|characters?)\s*selected$', re.IGNORECASE),
    re.compile(r'^(Markdown|Plain Text|Python|JavaScript|JSON|HTML|CSS|Swift|Go|Rust|Java|TypeScript)\s*$'),
    # IM app UI
    re.compile(r'^(◎\s*计时器|智能记录|AI纪要|AI笔记|口\s*收藏|〇\s*搜索|成员列表|视频列表|成员（\d)'),
    re.compile(r'^[◎②⑤]\s*(反馈|投诉|共享中|批注|搜索)'),
    # Claude Code / 终端 UI
    re.compile(r'^(accept edits|esc to interrupt|ctrl\+[a-z]|shift\+tab)', re.IGNORECASE),
    re.compile(r'^\*\s*(Slithering|Churning|Manifesting|Gallivanting|Frolicking|Running)'),
]


# ── 截屏工具编译 ──────────────────────────────────────────────────────────────
def ensure_capture_tool() -> bool:
    """确保截屏工具已编译，未编译或源码更新则自动编译"""
    need_compile = False
    if not CAPTURE_BINARY.exists():
        need_compile = True
    elif CAPTURE_SWIFT_SRC.exists() and CAPTURE_SWIFT_SRC.stat().st_mtime > CAPTURE_BINARY.stat().st_mtime:
        need_compile = True

    if not need_compile:
        return True

    if not CAPTURE_SWIFT_SRC.exists():
        print(f"错误：找不到截屏工具源码 {CAPTURE_SWIFT_SRC}")
        return False

    print("编译截屏工具...", end=" ", flush=True)
    result = subprocess.run(
        ['swiftc', '-O', '-o', str(CAPTURE_BINARY), str(CAPTURE_SWIFT_SRC)],
        capture_output=True, text=True
    )
    if result.returncode != 0:
        print(f"失败\n{result.stderr}")
        return False
    print("完成")
    return True


# ── 截屏 + VLM 识别 ──────────────────────────────────────────────────────────
WIN_META_PREFIX = "__WIN_META__"

def capture_screenshot() -> dict | None:
    """截屏并获取窗口元数据，返回 {app, window_title, screenshot}。截图保存为临时文件。"""
    try:
        fd, tmp_path = tempfile.mkstemp(suffix='.png', prefix='capture_')
        os.close(fd)
        screenshot_path = Path(tmp_path)

        result = subprocess.run(
            [str(CAPTURE_BINARY), '--save', str(screenshot_path)],
            capture_output=True, text=True, timeout=30
        )
        if result.returncode != 0:
            if result.returncode == 2:
                print("  需要屏幕录制权限：系统设置 → 隐私与安全性 → 屏幕录制，授权终端")
            return None

        # 从 screen_capture 输出解析窗口元数据
        app = ''
        window_title = ''
        for line in result.stdout.strip().split('\n'):
            if line.startswith(WIN_META_PREFIX):
                try:
                    meta = json.loads(line[len(WIN_META_PREFIX):])
                    app = meta.get('app', '')
                    window_title = meta.get('title', '')
                except Exception:
                    pass
                break

        if not screenshot_path.exists():
            return None

        return {
            'app': app,
            'window_title': window_title,
            'screenshot': str(screenshot_path),
        }
    except (subprocess.TimeoutExpired, Exception):
        return None


VLM_MAX_EDGE = 960  # VLM 输入图片最长边上限（像素）


def resize_image(src: str) -> str:
    """用 sips 将图片最长边缩到 VLM_MAX_EDGE，返回缩小后的临时文件路径。"""
    resized = src.replace('.png', '_small.png')
    result = subprocess.run(
        ['sips', '--resampleHeightWidthMax', str(VLM_MAX_EDGE),
         src, '--out', resized],
        capture_output=True, text=True, timeout=10
    )
    if result.returncode == 0 and Path(resized).exists():
        return resized
    return src  # fallback 用原图


def vlm_ocr(screenshot_path: str) -> str | None:
    """用 qwen3-vl 视觉语言模型提取截图中的语义文字内容（先缩图再推理）。"""
    try:
        # 缩小截图，降低 vision encoder 耗时
        img_path = resize_image(screenshot_path)
        result = subprocess.run(
            [OLLAMA_BIN, 'run', '--think=false', VLM_MODEL, VLM_PROMPT, img_path],
            capture_output=True, text=True, timeout=120
        )
        # 清理缩小的临时文件
        if img_path != screenshot_path:
            try:
                Path(img_path).unlink()
            except OSError:
                pass
        if result.returncode != 0:
            return None
        text = result.stdout.strip()
        return text if text else None
    except (subprocess.TimeoutExpired, Exception):
        return None


# ── 噪声过滤 ─────────────────────────────────────────────────────────────────
def is_noise_line(line: str) -> bool:
    """判断一行是否为噪声（菜单栏、UI 碎片等）"""
    s = line.strip()
    if not s:
        return True
    # 太短的行（<=3字符）大概率是 OCR 碎片
    if len(s) <= 3:
        return True
    # 纯数字/纯符号行
    if re.match(r'^[\d\s\.\,\-\+\*\#\=\|\_\~\:\;\!\?\@\&\%\$\^\(\)\[\]\{\}\/\\<>]+$', s):
        return True
    # 匹配噪声模式
    for pat in NOISE_PATTERNS:
        if pat.search(s):
            return True
    return False


def clean_text(raw_text: str) -> str:
    """过滤噪声行，返回清洗后的文本"""
    lines = raw_text.split('\n')
    clean_lines = [line for line in lines if not is_noise_line(line)]
    text = '\n'.join(clean_lines)
    # 压缩连续空行
    text = re.sub(r'\n{3,}', '\n\n', text)
    return text.strip()


# ── 跨记录行级去重 ───────────────────────────────────────────────────────────
def build_frequent_lines(recent_contents: list[str], min_count: int = 2) -> set[str]:
    """从最近的记录中找出高频重复行（侧边栏/目录树等固定内容）"""
    from collections import Counter
    counter: Counter[str] = Counter()
    for content in recent_contents:
        # 用 set 确保同一条记录内的重复行只计一次
        unique_lines = set(content.strip().split('\n'))
        for line in unique_lines:
            s = line.strip()
            if s and len(s) > 3:
                counter[s] += 1
    return {line for line, count in counter.items() if count >= min_count}


def remove_stale_lines(text: str, stale_lines: set[str]) -> str:
    """移除在多条历史记录中反复出现的行"""
    lines = text.split('\n')
    filtered = [line for line in lines if line.strip() not in stale_lines]
    result = '\n'.join(filtered)
    return re.sub(r'\n{3,}', '\n\n', result).strip()


# ── 相似度去重 ───────────────────────────────────────────────────────────────
def text_similarity(a: str, b: str) -> float:
    """基于行集合的重叠率计算相似度，快速且够用"""
    lines_a = set(a.strip().split('\n'))
    lines_b = set(b.strip().split('\n'))
    if not lines_a or not lines_b:
        return 0.0
    overlap = len(lines_a & lines_b)
    return overlap / max(len(lines_a), len(lines_b))


def load_recent_contents(n: int = 10) -> list[str]:
    """加载今日最近 N 条记录的内容，用于相似度比较"""
    today = datetime.now().strftime('%Y-%m-%d')
    output_file = OUTPUT_DIR / f"{today}.jsonl"
    if not output_file.exists():
        return []
    contents = []
    with open(output_file, 'r', encoding='utf-8') as f:
        for line in f:
            try:
                r = json.loads(line)
                contents.append(r.get('content', ''))
            except Exception:
                pass
    return contents[-n:]


def is_duplicate(content: str, recent_contents: list[str]) -> bool:
    """检查内容是否与最近记录高度相似"""
    for existing in recent_contents:
        if text_similarity(content, existing) >= SIMILARITY_THRESHOLD:
            return True
    return False


# ── 存储 ─────────────────────────────────────────────────────────────────────
def content_hash(content: str) -> str:
    return hashlib.md5(content.encode()).hexdigest()[:8]


def save_record(record: dict) -> bool:
    """追加写入 jsonl，返回是否实际写入"""
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    today = datetime.now().strftime('%Y-%m-%d')
    output_file = OUTPUT_DIR / f"{today}.jsonl"

    record['content_hash'] = content_hash(record.get('content', ''))
    record['timestamp'] = datetime.now().isoformat()
    record['date'] = today

    with open(output_file, 'a', encoding='utf-8') as f:
        f.write(json.dumps(record, ensure_ascii=False) + '\n')
    return True


# ── 采集 ─────────────────────────────────────────────────────────────────────
# OCR 首行推断应用名的映射表
APP_HINT_PATTERNS = [
    (re.compile(r'^Chrome\b', re.IGNORECASE), 'Google Chrome'),
    (re.compile(r'^Safari\b', re.IGNORECASE), 'Safari'),
    (re.compile(r'^iTerm', re.IGNORECASE), 'iTerm2'),
    (re.compile(r'^Sublime\s*Text', re.IGNORECASE), 'Sublime Text'),
    (re.compile(r'^(VSCode|Visual Studio Code)', re.IGNORECASE), 'Visual Studio Code'),
    (re.compile(r'^(访达|Finder)', re.IGNORECASE), 'Finder'),
    (re.compile(r'^Warp\b', re.IGNORECASE), 'Warp'),
    (re.compile(r'^Terminal\b', re.IGNORECASE), 'Terminal'),
]


def infer_app_from_text(text: str) -> str:
    """从 OCR 文本前几行推断应用名"""
    for line in text.split('\n')[:5]:
        s = line.strip()
        if not s:
            continue
        for pat, app_name in APP_HINT_PATTERNS:
            if pat.search(s):
                return app_name
    return ''


def collect_once(verbose: bool = True) -> int:
    """执行一次采集，返回新增记录数"""
    ts = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    t_start = time.time()

    # 第一步：截屏 + 获取窗口元数据
    t0 = time.time()
    capture = capture_screenshot()
    t_capture = time.time() - t0
    if not capture:
        print(f"[{ts}] 截屏失败 | 截屏={t_capture:.1f}s")
        return 0

    app = capture['app']
    window_title = capture['window_title']
    screenshot = capture['screenshot']

    # 第二步：截图去重（MD5 精确匹配，完全相同则跳过 VLM）
    img_hash = hashlib.md5(open(screenshot, 'rb').read()).hexdigest()
    last_hash = LAST_HASH_FILE.read_text().strip() if LAST_HASH_FILE.exists() else ''
    if img_hash == last_hash:
        t_total = time.time() - t_start
        print(f"[{ts}] 截图未变化，跳过 | app={app} | 截屏={t_capture:.1f}s 总={t_total:.1f}s")
        try:
            Path(screenshot).unlink(missing_ok=True)
        except OSError:
            pass
        return 0

    # 第三步：用 VLM 提取语义内容
    t0 = time.time()
    text = vlm_ocr(screenshot)
    t_vlm = time.time() - t0
    if not text or len(text) < MIN_CONTENT_LENGTH:
        print(f"[{ts}] 内容不足，跳过 | app={app} | 截屏={t_capture:.1f}s VLM={t_vlm:.1f}s")
        return 0

    # 第四步：去重检查
    t0 = time.time()
    recent = load_recent_contents()
    if is_duplicate(text, recent):
        t_total = time.time() - t_start
        print(f"[{ts}] 重复，跳过 | app={app} | 截屏={t_capture:.1f}s VLM={t_vlm:.1f}s 总={t_total:.1f}s")
        return 0
    t_dedup = time.time() - t0

    # 第五步：保存
    content = text[:MAX_CONTENT_LENGTH]
    record = {
        'app': app,
        'window_title': window_title,
        'screenshot': screenshot,
        'content': content,
        'content_length': len(text),
    }
    t0 = time.time()
    saved = save_record(record)
    t_save = time.time() - t0
    t_total = time.time() - t_start

    if saved:
        LAST_HASH_FILE.parent.mkdir(parents=True, exist_ok=True)
        LAST_HASH_FILE.write_text(img_hash)
        preview = content[:40].replace('\n', ' ')
        print(f"[{ts}] 新增 | app={app} | {len(text)}字 | 截屏={t_capture:.1f}s VLM={t_vlm:.1f}s 总={t_total:.1f}s | {preview}...")
        return 1
    return 0


# ── daemon / launchd / show-today ────────────────────────────────────────────
def daemon_mode(interval: int):
    """前台循环采集，固定间隔（从启动到启动）"""
    print(f"[{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}] daemon 启动 | 间隔 {interval}s | 输出: {OUTPUT_DIR}", flush=True)
    while True:
        t0 = time.time()
        collect_once()
        elapsed = time.time() - t0
        remaining = interval - elapsed
        if remaining > 0:
            time.sleep(remaining)


def install_launchd(interval: int, script_path: str):
    """安装 launchd 定时任务（daemon 常驻模式）"""
    python_path = sys.executable
    plist_content = f"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN"
  "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>Label</key>
    <string>{LAUNCHD_LABEL}</string>
    <key>ProgramArguments</key>
    <array>
        <string>{python_path}</string>
        <string>-u</string>
        <string>{script_path}</string>
        <string>--daemon</string>
        <string>{interval}</string>
    </array>
    <key>KeepAlive</key>
    <true/>
    <key>RunAtLoad</key>
    <true/>
    <key>StandardOutPath</key>
    <string>{Path.home()}/screen-watcher/collector.log</string>
    <key>StandardErrorPath</key>
    <string>{Path.home()}/screen-watcher/collector.err</string>
</dict>
</plist>"""

    LAUNCHD_PLIST.parent.mkdir(parents=True, exist_ok=True)
    LAUNCHD_PLIST.write_text(plist_content)
    subprocess.run(['launchctl', 'load', str(LAUNCHD_PLIST)], check=True)
    print(f"已安装 launchd 定时任务，每 {interval} 秒采集一次")
    print(f"  日志: ~/screen-watcher/collector.log")
    print(f"  数据: ~/screen-watcher/YYYY-MM-DD.jsonl")


def uninstall_launchd():
    if LAUNCHD_PLIST.exists():
        subprocess.run(['launchctl', 'unload', str(LAUNCHD_PLIST)])
        LAUNCHD_PLIST.unlink()
        print("已卸载 launchd 定时任务")
    else:
        print("未找到已安装的定时任务")


def show_today():
    """打印今日采集摘要"""
    today = datetime.now().strftime('%Y-%m-%d')
    output_file = OUTPUT_DIR / f"{today}.jsonl"
    if not output_file.exists():
        print(f"今日（{today}）暂无采集记录")
        return

    records = []
    with open(output_file, 'r', encoding='utf-8') as f:
        for line in f:
            try:
                records.append(json.loads(line))
            except Exception:
                pass

    print(f"\n今日采集摘要（{today}）共 {len(records)} 条\n")
    print(f"{'时间':^10} {'窗口':^4} {'字数':^6}  {'应用':<12} 内容预览")
    print('─' * 90)
    for r in records:
        ts = r.get('timestamp', '')[-8:-3]
        win = r.get('window', r.get('display', '-'))
        length = r.get('content_length', 0)
        app = (r.get('app', '') or '-')[:10]
        preview = (r.get('content', '') or '')[:35].replace('\n', ' ')
        print(f"{ts:^10} {str(win):^4} {length:^6,}  {app:<12} {preview}")


# ── 合并压缩 ─────────────────────────────────────────────────────────────────
def merge_contents(contents: list[str]) -> str:
    """将多条内容按行去重合并，保留顺序，还原完整文档"""
    seen_lines: set[str] = set()
    merged: list[str] = []
    for content in contents:
        for line in content.split('\n'):
            s = line.strip()
            if not s:
                # 保留空行作为段落分隔，但不连续重复
                if merged and merged[-1] != '':
                    merged.append('')
                continue
            if s not in seen_lines:
                seen_lines.add(s)
                merged.append(line)
    return '\n'.join(merged).strip()


def compact_file(date_str: str | None = None):
    """将指定日期的 JSONL 按 app+window_title 连续分组合并，输出到 .compact.jsonl"""
    if not date_str:
        date_str = datetime.now().strftime('%Y-%m-%d')
    input_file = OUTPUT_DIR / f"{date_str}.jsonl"
    output_file = OUTPUT_DIR / f"{date_str}.compact.jsonl"

    if not input_file.exists():
        print(f"文件不存在：{input_file}")
        return

    # 读取所有记录
    records = []
    with open(input_file, 'r', encoding='utf-8') as f:
        for line in f:
            try:
                records.append(json.loads(line))
            except Exception:
                pass

    if not records:
        print("无记录")
        return

    # 按 app+window_title 连续分组
    groups: list[list[dict]] = []
    current_group: list[dict] = [records[0]]
    for r in records[1:]:
        prev = current_group[-1]
        same_app = r.get('app', '') == prev.get('app', '')
        same_title = r.get('window_title', '') == prev.get('window_title', '')
        if same_app and same_title:
            current_group.append(r)
        else:
            groups.append(current_group)
            current_group = [r]
    groups.append(current_group)

    # 合并每组
    compacted = []
    for group in groups:
        contents = [r.get('content', '') for r in group]
        merged_content = merge_contents(contents)
        compacted.append({
            'app': group[0].get('app', ''),
            'window_title': group[0].get('window_title', ''),
            'content': merged_content,
            'content_length': len(merged_content),
            'first_seen': group[0].get('timestamp', ''),
            'last_seen': group[-1].get('timestamp', ''),
            'count': len(group),
            'date': date_str,
        })

    # 写入新文件
    with open(output_file, 'w', encoding='utf-8') as f:
        for r in compacted:
            f.write(json.dumps(r, ensure_ascii=False) + '\n')

    orig_size = input_file.stat().st_size
    compact_size = output_file.stat().st_size
    print(f"合并完成：{len(records)} 条 → {len(compacted)} 条")
    print(f"  文件: {output_file}")
    print(f"  大小: {orig_size//1024}KB → {compact_size//1024}KB ({compact_size*100//orig_size}%)")


# ── 入口 ──────────────────────────────────────────────────────────────────────
if __name__ == '__main__':
    parser = argparse.ArgumentParser(
        description='macOS 屏幕内容采集器（VLM 模式）',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__
    )
    parser.add_argument('--once', action='store_true',
                        help='单次采集（默认）')
    parser.add_argument('--daemon', type=int, metavar='SECONDS',
                        help='前台循环模式，如 --daemon 30')
    parser.add_argument('--install', type=int, metavar='SECONDS', nargs='?',
                        const=10, help='安装 launchd 后台任务，默认 10 秒')
    parser.add_argument('--uninstall', action='store_true',
                        help='卸载 launchd 后台任务')
    parser.add_argument('--show-today', action='store_true',
                        help='打印今日采集摘要')
    parser.add_argument('--compact', type=str, metavar='DATE', nargs='?',
                        const='today', help='合并压缩指定日期的记录，如 --compact 2026-03-23，默认今天')
    args = parser.parse_args()

    if not args.uninstall and not args.show_today and not args.compact:
        if not ensure_capture_tool():
            sys.exit(1)

    if args.uninstall:
        uninstall_launchd()
    elif args.install is not None:
        install_launchd(args.install, os.path.abspath(__file__))
    elif args.daemon:
        daemon_mode(args.daemon)
    elif args.show_today:
        show_today()
    elif args.compact:
        date_str = None if args.compact == 'today' else args.compact
        compact_file(date_str)
    else:
        collect_once()
