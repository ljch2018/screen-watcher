# Screen Watcher — AI 驱动的屏幕记忆

[English](README.md)

<p align="center">
  <img src="https://img.shields.io/badge/macOS-14%2B-black?style=for-the-badge&logo=apple&logoColor=white" alt="macOS">
  <img src="https://img.shields.io/badge/Python-3.10%2B-3776AB?style=for-the-badge&logo=python&logoColor=white" alt="Python">
  <img src="https://img.shields.io/badge/Swift-5.9%2B-F05138?style=for-the-badge&logo=swift&logoColor=white" alt="Swift">
  <img src="https://img.shields.io/badge/License-MIT-blue?style=for-the-badge" alt="MIT License">
</p>

<p align="center">
  <strong>Screen Watcher</strong> 是一个本地优先的 macOS AI 屏幕记忆工具。<br>
  它监视你的前台窗口，通过本地 VLM 提取语义内容，为你看到的一切构建可搜索的时间线。<br>
  <strong>所有模型和数据都留在你的设备上，绝不上传。</strong>
</p>

<p align="center">
  无需浏览器插件。无需云端 API。无需辅助功能黑魔法。<br>
  只有本地截屏 + 本地 AI 理解。
</p>

---

## 隐私优先

Screen Watcher 以**绝对隐私**作为核心设计原则：

- **仅本地模型** — AI 推理完全通过 [Ollama](https://ollama.com) 在你的机器上运行。无需 API 密钥，没有云端调用，不访问 OpenAI/Anthropic/Google 的任何接口。
- **仅本地数据** — 所有采集内容都以纯文本 JSONL 文件形式存放在 `~/screen-watcher/` 下。不同步、不上传、无遥测。
- **截图即阅即焚** — 截屏图片交给本地 VLM 理解后立即删除，绝不持久化到磁盘。
- **一切由你掌控** — 你的数据就属于你。纯文本文件，随时可以阅读、grep、删除或搬走。
- **零网络访问** — 唯一的网络调用是 `localhost:11434`（Ollama）。没有任何外部连接。

> 屏幕内容是你电脑上最敏感的数据。Screen Watcher 正是按这个前提来对待它的。

---

## 工作原理

<p align="center">
  <img src="docs/how-it-works.png" alt="Screen Watcher 工作原理" width="800">
</p>

任何应用，任何窗口。只要你能看到，Screen Watcher 就能捕获并理解。

## 核心特性

- **VLM 驱动** — 用视觉语言模型从语义层面*理解*屏幕内容，而不只是做 OCR。
- **100% 本地** — 模型推理走 Ollama，数据以本地文件保存。没有任何内容离开你的机器。
- **零配置** — 不需要浏览器扩展，不需要 AppleScript 注入，也不需要针对某个应用做专门集成。
- **智能去重** — 用 MD5 图片哈希跳过未变化的画面；用文本相似度跳过冗余内容。
- **噪声过滤** — 自动剔除菜单栏、UI 控件、状态指示器等干扰元素。
- **常驻运行** — 以 launchd 守护进程运行，重启不中断，资源占用近乎为零。
- **紧凑合并** — 按应用/窗口维度整合每日记录，生成去重后的摘要。
- **工作洞察 Skill** — 一个 OpenClaw 技能，读取你的时间线、构建记忆，并提供主动的工作洞察。

## 环境要求

- macOS 14+（ScreenCaptureKit + Vision framework）
- Python 3.10+
- Xcode 命令行工具（`xcode-select --install`）
- 本地运行 [Ollama](https://ollama.com)

## 安装

```bash
git clone https://github.com/anthropics/screen-watcher.git
cd screen-watcher

# 拉取 VLM 模型（100% 本地运行）
ollama pull qwen3.5:4b
```

> [!NOTE]
> 首次运行需要授予**屏幕录制**权限：
> 系统设置 → 隐私与安全性 → 屏幕录制 → 启用你的终端应用。

## 快速开始

```bash
# 单次采集
./scripts/run.sh

# 前台循环（每 30 秒一次）
./scripts/run.sh --daemon 30

# 安装为后台服务（开机自启）
./scripts/install.sh           # 默认间隔 10 秒
./scripts/install.sh 30        # 自定义间隔

# 卸载后台服务
./scripts/uninstall.sh

# 查看今日摘要
./scripts/run.sh --show-today

# 合并压缩当日记录（按应用 + 窗口）
./scripts/run.sh --compact
```

## 输出格式

每行一条 JSON 记录，写入 `~/screen-watcher/YYYY-MM-DD.jsonl`：

```json
{
  "app": "Google Chrome",
  "window_title": "ChatGPT - Agent 记忆架构",
  "content": "如何为 Agent 产品增加长期记忆？关键在于构建感知-存储-检索-遗忘的闭环……",
  "content_length": 6823,
  "content_hash": "a3f2b1c4",
  "timestamp": "2026-03-21T16:30:00",
  "date": "2026-03-21"
}
```

## 工作洞察 Skill（OpenClaw）

`skills/work-insights/` 目录里有一个 [OpenClaw](https://github.com/openclaw/openclaw) 技能，能把你的屏幕时间线变成可操作的工作洞察：

- **增量读取** — 只读取上次运行之后的新记录（事务性，支持 commit/rollback）
- **深度理解** — AI 逐行阅读，提取项目、协作者、决策与问题
- **记忆构建** — 累积每日笔记与长期记忆，持续理解你的工作模式
- **主动提醒** — 发现即将到来的会议、@提及、卡住的问题、截止日期
- **工作分析** — 时间分配、效率建议、项目追踪

```bash
# 安装为 OpenClaw 技能
cp -r skills/work-insights ~/.openclaw/skills/

# 配置 @提及检测（可选）
export SCREEN_WATCHER_USER="your_name,Your Full Name"
```

## 测试

```bash
python3 -m pytest tests/ -v
```

## 项目结构

```
screen-watcher/
├── README.md                     # 英文文档
├── readme_cn.md                  # 中文文档
├── src/
│   ├── collect.py                # 主采集器：调度、去重、存储
│   └── screen_capture.swift      # 前台窗口截屏（ScreenCaptureKit + Vision）
├── scripts/
│   ├── run.sh                    # 运行采集器
│   ├── install.sh                # 安装 launchd 守护进程
│   └── uninstall.sh              # 卸载 launchd 守护进程
├── skills/
│   └── work-insights/            # OpenClaw 技能：AI 工作洞察
│       ├── SKILL.md              # 技能定义与说明
│       └── scripts/
│           ├── read_increment.py     # 增量 JSONL 读取器（支持 commit/rollback）
│           └── detect_important.py   # 会议、提及、截止日期、问题检测器
└── tests/
    ├── test_collect.py           # collect.py 单元测试
    ├── test_detect_important.py  # 提醒检测测试
    └── test_read_increment.py    # 增量读取器测试
```

## License

[MIT](LICENSE)
