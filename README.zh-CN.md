# Screen Watcher — AI 驱动的屏幕记忆

[English](README.md)

<p align="center">
  <img src="https://img.shields.io/badge/macOS-14%2B-black?style=for-the-badge&logo=apple&logoColor=white" alt="macOS">
  <img src="https://img.shields.io/badge/Python-3.10%2B-3776AB?style=for-the-badge&logo=python&logoColor=white" alt="Python">
  <img src="https://img.shields.io/badge/Swift-5.9%2B-F05138?style=for-the-badge&logo=swift&logoColor=white" alt="Swift">
  <img src="https://img.shields.io/badge/License-MIT-blue?style=for-the-badge" alt="MIT License">
</p>

<p align="center">
  <strong>Screen Watcher</strong> 是一个 macOS 本地优先的 AI 屏幕记忆系统。<br>
  它监视前台窗口，通过本地 VLM 提取语义内容，构建你所看到一切的可搜索时间线。<br>
  <strong>所有模型和数据都在你的设备上，绝不上传。</strong>
</p>

<p align="center">
  无需浏览器插件。无需云端 API。无需辅助功能配置。<br>
  只有本地截屏 + 本地 AI 理解。
</p>

---

## 隐私优先

Screen Watcher 以**绝对隐私**为核心设计原则：

- **仅本地模型** — AI 推理完全在你的机器上通过 [Ollama](https://ollama.com) 运行。无需 API 密钥，不调用任何云服务。
- **仅本地数据** — 所有采集内容以纯文本 JSONL 格式存储在 `~/screen-watcher/`。无同步、无上传、无遥测。
- **截图即阅即焚** — 截屏图片传给本地 VLM 后立即删除，不会持久化保存。
- **数据完全自主** — 你的数据就是你的。纯文本文件，随时可读、可搜索、可删除、可迁移。
- **零外部网络** — 唯一的网络调用是 `localhost:11434`（Ollama）。无任何外部连接。

> 你的屏幕内容是电脑上最敏感的数据。Screen Watcher 以此为前提设计。

---

## 工作原理

```
┌─────────────────────────────────────────────────────────────┐
│  ScreenCaptureKit     截取前台窗口                            │
│         ↓                                                    │
│  本地 VLM (Ollama)    从截图中提取语义内容                      │
│         ↓                                                    │
│  去重 + 过滤           MD5 图片哈希 + 文本相似度                │
│         ↓                                                    │
│  ~/screen-watcher/    追加写入 YYYY-MM-DD.jsonl               │
└─────────────────────────────────────────────────────────────┘
```

任何应用，任何窗口。你能看到的，Screen Watcher 都能捕获和理解。

## 核心特性

- **VLM 驱动** — 使用视觉语言模型*理解*屏幕内容的语义，而非简单 OCR。
- **100% 本地** — 模型推理走 Ollama，数据存本地文件。没有任何内容离开你的机器。
- **零配置** — 无需浏览器扩展，无需 AppleScript 注入，无需针对特定应用适配。
- **智能去重** — MD5 图片哈希跳过未变化的屏幕；文本相似度跳过冗余内容。
- **噪声过滤** — 自动过滤菜单栏、UI 控件、状态指示器等干扰内容。
- **常驻运行** — 以 launchd 守护进程运行，重启不中断，资源占用极低。
- **合并压缩** — 按应用/窗口维度整合每日记录，生成去重摘要。
- **工作洞察 Skill** — OpenClaw 技能，读取时间线、构建记忆、提供主动工作洞察。

## 环境要求

- macOS 14+（ScreenCaptureKit + Vision framework）
- Python 3.10+
- Xcode 命令行工具（`xcode-select --install`）
- [Ollama](https://ollama.com) 本地运行

## 安装

```bash
git clone https://github.com/anthropics/screen-watcher.git
cd screen-watcher

# 拉取 VLM 模型（100% 本地运行）
ollama pull qwen3.5:4b
```

> [!NOTE]
> 首次运行需授权**屏幕录制**权限：
> 系统设置 → 隐私与安全性 → 屏幕录制 → 启用你的终端应用。

## 快速开始

```bash
# 单次采集
./scripts/run.sh

# 前台循环（每 30 秒采集一次）
./scripts/run.sh --daemon 30

# 安装后台服务（开机自启）
./scripts/install.sh           # 默认 10 秒间隔
./scripts/install.sh 30        # 自定义间隔

# 卸载后台服务
./scripts/uninstall.sh

# 查看今日摘要
./scripts/run.sh --show-today

# 合并压缩当日记录
./scripts/run.sh --compact
```

## 输出格式

每行一条 JSON，写入 `~/screen-watcher/YYYY-MM-DD.jsonl`：

```json
{
  "app": "Google Chrome",
  "window_title": "ChatGPT - Agent 记忆架构讨论",
  "content": "如何给 Agent 产品增加长期记忆？核心在于构建感知-存储-检索-遗忘的闭环...",
  "content_length": 6823,
  "content_hash": "a3f2b1c4",
  "timestamp": "2026-03-21T16:30:00",
  "date": "2026-03-21"
}
```

## 工作洞察 Skill（OpenClaw）

`skills/work-insights/` 目录包含一个 [OpenClaw](https://github.com/openclaw/openclaw) 技能，将屏幕时间线转化为可操作的工作洞察：

- **增量读取** — 仅读取上次之后的新记录（事务性，支持 commit/rollback）
- **深度理解** — AI 逐行阅读，提取项目、协作者、决策、问题
- **记忆构建** — 积累每日笔记和长期记忆，持续理解你的工作模式
- **主动提醒** — 检测即将到来的会议、@提及、卡住的问题、截止日期
- **工作分析** — 时间分配、效率建议、项目追踪

```bash
# 安装为 OpenClaw 技能
cp -r skills/work-insights ~/.openclaw/skills/

# 配置 @提及检测（可选）
export SCREEN_WATCHER_USER="your_name"
```

## 运行测试

```bash
python3 -m pytest tests/ -v
```

## 项目结构

```
screen-watcher/
├── README.md                     # English documentation
├── README.zh-CN.md               # 中文文档
├── src/
│   ├── collect.py                # 主程序：调度、去重、存储
│   └── screen_capture.swift      # 前台窗口截屏（ScreenCaptureKit + Vision）
├── scripts/
│   ├── run.sh                    # 运行采集
│   ├── install.sh                # 安装 launchd 守护进程
│   └── uninstall.sh              # 卸载 launchd 守护进程
├── skills/
│   └── work-insights/            # OpenClaw 技能：AI 工作洞察
│       ├── SKILL.md
│       └── scripts/
│           ├── read_increment.py     # 增量 JSONL 读取器
│           └── detect_important.py   # 会议/提及/截止日期检测器
└── tests/
    ├── test_collect.py           # collect.py 单元测试
    ├── test_detect_important.py  # 重要信息检测器测试
    └── test_read_increment.py    # 增量读取器测试
```

## License

[MIT](LICENSE)
