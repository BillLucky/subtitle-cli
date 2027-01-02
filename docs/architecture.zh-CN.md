# 架构与技术说明

[English](architecture.md) · [简体中文](architecture.zh-CN.md) · [CLI 手册](cli.zh-CN.md) · [项目 README](../README.zh-CN.md)

本文说明 Subtitle Studio 的模块划分、文件夹任务的调度方式、缓存与断点续跑机制，以及失败处理。面向用户的参数说明以 [CLI 手册](cli.zh-CN.md) 为准。

## 设计目标

- 从媒体或已有字幕生成两份时间码一致的英语、简体中文字幕。
- 语音识别与可选翻译都留在本机完成。
- 长任务可以在识别分块、翻译批次和单文件三个粒度上续跑。
- 合理使用 CPU、磁盘与 GPU，避免批量任务把笔记本拖垮。
- 提供本地浏览器工作室，用于校对、交付质检与跨机器交接。

## 模块划分

| 模块 | 职责 |
| --- | --- |
| `src/subtitle_cli/cli.py` | 参数解析，`run`/`translate` 流程编排，输出锁，字幕渲染与 QA 报告 |
| `src/subtitle_cli/make.py` | 文件/文件夹规划，双通道调度器，音频预取池，逐任务 `status.json`，批次汇总与失败隔离 |
| `src/subtitle_cli/deliver.py` | 干净成片布局：视频与同名语言字幕配对、视频链接/复制/移动/跳过、过程文件分离、`delivery.json` |
| `src/subtitle_cli/asr.py` | 音频提取与缓存，MLX Qwen3-ASR 95 秒分块识别，转写缓存，提示词回声清理 |
| `src/subtitle_cli/layout.py` | 显示宽度计算、词清理、异常时间戳修复、动态规划切句、换行 |
| `src/subtitle_cli/translate.py` | Chat Completions 客户端、带上下文的批次翻译、响应校验与修复、翻译缓存、拆分与缓存回写 |
| `src/subtitle_cli/formats.py` | SRT/WebVTT/TXT 解析与渲染，时间轴校验，排版/读速/时长提示统计 |
| `src/subtitle_cli/core.py` | 语言表、`Cue`、`SubtitleError`、原子写入 |
| `src/subtitle_cli/studio_*.py` | 仅本机回环地址的编辑器服务、交付规格、拆分/重排、时间工具、审阅交接 |
| `src/subtitle_cli/studio/` | 浏览器界面（原生 JS/CSS） |
| `scripts/batch_subtitles.py` | 可选的清单队列，按清单逐个视频重试，遇到持续失败即停止 |
| `scripts/follow_batch_logs.py` | 将后台批次的日志汇总为带时间戳的 `live.log` |
| `scripts/install_global.py` | 把 `~/.local/bin/subtitle` 链接到当前仓库的虚拟环境 |

## 处理流水线

```text
subtitle INPUT
  │
  ├─ make.discover()        递归发现媒体或带语言后缀的字幕
  ├─ complete()?            源文件标记与配对时间码都匹配 -> Already complete
  │
  ├─ 预取池（CPU）          ffmpeg -> .state/audio/<key>.wav（有界并行，nice -n 10）
  │
  └─ 重任务通道（串行，一次一个任务）
       ├─ 输出锁             .state/lock（flock 非阻塞）
       ├─ run：              ASR 分块（GPU）-> transcript.json -> segment()
       ├─ translate：        读取 SRT/VTT 字幕
       ├─ 翻译               批量 Chat Completions 请求 -> 翻译缓存
       ├─ validate()         时间范围、顺序、两轨时间码一致
       └─ 导出               <name>.<lang>.<fmt>、<name>.qa.json、<name>.source.json、status.json
```

### 语音识别

- `asr.py` 用 FFmpeg 提取 16 kHz 单声道 PCM（`aresample=async=1:first_pts=0`），再按约 95 秒分块，切点尽量靠近低能量位置。
- 分块通过 MLX 在 Apple Silicon 上调用 Qwen3-ASR-1.7B 与 Qwen3-ForcedAligner-0.6B 识别并对齐；每块结果立即写入 `0001.json`、`0002.json` 等，因此中断后可从下一个未完成分块继续。
- 若某块返回了文本但缺少可用语言标签（模型偶尔在首个分块漏掉），该块会被挂起而不是判失败：等后续分块识别出语言后，用该语言强制重跑、对齐并写入缓存。只有全部分块都得不到受支持的语言时，任务才会停止并提示显式传入 `--source`。
- 转写签名包含媒体路径、大小与修改时间、源语言、解析后的模型与对齐器路径、上下文、音轨和时长。只有签名完全一致才复用已有 `transcript.json`。
- 预取音频保存在 `.state/audio/<key>.wav`，按媒体身份、音轨和时长区分。重任务通道直接复用；`transcript.json` 写完后删除。若中途中断，WAV 会保留，重跑时无需再次提取。

### 排版与换行

- `layout.py` 在切句前修复异常对齐：折叠到同一时间戳的重复词按可用时长重新分布，宽度超过两行的单个 token 拆成带时间的子词。
- 切句使用基于词边界的动态规划，约束包括显示宽度（全角汉字通常占两列）、每行/每句行数限制与时长限制。
- 混合文字可在宽字符之间换行；只有不含空格的超长 token 使用字符级兜底，带空格的正常句子仍在词边界换行。仍无法排出合法字幕时报告 `Cannot lay out speech near Ns`。
- 切句后，过短字幕会借用后续空隙延长到阅读时长目标（24 列/秒，最低 850ms），上限为下一句开始时间与 `MAX_DURATION`，不会重叠或移动语音。

### 翻译

- `translate.py` 把 24 条字幕作为一批，连同相邻对白、字幕时长和术语上下文发送到 `<base_url>/chat/completions`。
- 响应会校验 id 是否齐全、归一化空白并检查换行宽度。超长草稿会触发修正轮次，必要时调用 `shorten` 生成更短候选；仍失败的批次会递归拆半重试。
- 拆分成功的子批次结果会回写到父批次缓存，续跑时直接复用而不是重试整组。本地模型把中文引号当 JSON 字符串分隔符时，会在解析前修复。
- 单条字幕在拆分与 `shorten` 后仍校验失败时，保留原文并记录到 `translations/untranslated.<source>-<target>.json` 与 `.qa.json`，任务继续完成。该降级结果不写缓存，包含它的父批次也不缓存，重跑会重试；连接与瞬态错误仍会让任务失败。
- 翻译缓存键包含提示词版本、服务地址、模型、thinking/JSON 模式、源语言与目标语言，以及完整字幕载荷（文本、时间、相邻句、上下文）。
- 配置按 `--config`、`$XDG_CONFIG_HOME/subtitle-cli/config.toml`（默认 `~/.config`）的顺序加载，`SUBTITLE_LLM_*` 环境变量会覆盖单个键。非瞬态 HTTP 错误会指出请求地址、模型与配置来源（文件路径及被覆盖的键名），但不会泄露凭据。

### Studio

`studio_server.py` 只监听回环地址并提供静态编辑器。草稿、术语表和撤销历史保存在当前浏览器项目中。交付规格、重排、拆分建议、时间工具、审阅版本与批注作用于字幕和项目 JSON；媒体与字幕不会离开本机。项目 JSON 是交接格式。

## 调度与资源模型（文件夹任务）

文件夹任务分为两个通道：

1. **预取池（并行，CPU/磁盘）：** 最多 `--extract-workers` 个 FFmpeg 进程提前为后续媒体任务提取音频。默认 `max(2, min(4, CPU 核数 // 4))`，上限 8；设为 `0` 关闭预取。可用时以 `nice -n 10` 运行。预取窗口为 `workers + 1`，因此磁盘上最多只有几个待处理 WAV。
2. **重任务通道（串行，GPU）：** 语音识别和翻译逐文件执行。两者竞争同一块 Metal GPU（MLX 识别与本地 LLM 服务），同时加载多个 ASR/LLM 任务容易造成内存紧张和换页。单个任务内部的翻译批次已由 `[llm] workers`（1–4，默认 1；本地服务建议 2）并行。

已有转写缓存或已完成配对的任务不会触发预取。调度器在开始某任务前会等待它的音频预取完成；若预取失败，重任务通道会自行重新提取。转写完成后预取音频即删除，让窗口继续为后续任务服务。

经验参数：

- M4 Pro（14 核）默认自动选择 3 个提取 worker，足以让音频提取与 ASR/翻译重叠，又不会与 GPU 争抢资源。
- 内存或磁盘紧张的机器可传 `--extract-workers 1` 或 `0`；重任务通道仍可正常工作。
- 本地翻译服务通常保持 `[llm] workers = 2`，除非服务端声明支持更高并发解码。
- 远端翻译接口下仍建议重任务通道保持串行；音频预取的重叠依然有效。

## 成片布局与过程信息分离

每次产出（`make`、`run`、`translate`）默认写入两个相邻文件夹：

- **成片目录**（`<输入>.subtitles`，或 `-o DIR`）：只放媒体与字幕。媒体任务会在 `<name>.<语言>.<格式>` 旁放置 `<name><扩展名>` 的硬链接（无法硬链接时回退为符号链接），播放器与媒体库会自动加载带语言标记的两条字幕轨。
- **过程目录**（`<成片>.process`，或 `--process DIR`）：QA 报告、源标记、`status.json`、批次 `batch-status.json` / `batch-report.md` 以及 `.state/` 缓存。`export_tracks` 把字幕写入成片目录，把全部 JSON/缓存/状态写入过程目录；`output_lock` 锁定过程目录，因此成片目录里不会出现 `.state`。

`make.process` 为每个标题保留一个过程目录（文件夹输入为 `<过程>/<相对路径>/<name>/`，单文件输入为过程根目录），并为每个输入子目录保留共享的成片目录。`_job_namespace` 把两个根目录传给 `export_tracks`；`make` 自己负责放置视频（`link`/`copy`/`none`），因此 ASR 任务与"字幕 + 伴随视频"任务都能得到可直接播放的成片目录。完成检查从过程目录读取源标记、从成片目录读取字幕与时间码，重跑因此会跳过已完成配对且不改动成片目录。如果成片路径上发现旧版本（0.8 之前）工作目录，`deliver.migrate_legacy` 会就地升级：字幕移到链接视频旁，JSON/状态移到过程目录，下一批直接沿用迁移后的标记续跑。

`deliver.py` 仍用于显式整理旧项目或移动源视频：

- **发现：** 扫描旧项目的 `<name>.<语言>.<格式>` 字幕，从 `<name>.source.json` 读取源视频，缺失时回退到 `batch-status.json`；保留嵌套目录。
- **视频模式：** `link` 硬链接（失败时符号链接）、`copy` 复制、`move` 移动原文件（目标存在且不同则拒绝覆盖）、`none` 跳过视频。
- **迁移：** 不加 `--relocate` 时不改动项目、只复制字幕；`--relocate` 把字幕移出；同时给出 `--process DIR` 时把剩余全部 JSON、日志与 `.state/` 缓存移入过程目录并删除空目录，动作记录在 `delivery.json`。路径冲突、目录重叠、`--process` 未配合 `--relocate`，以及已经是成片目录的情况，都会在改动文件前拒绝。

## 失败隔离与断点续跑

### 状态文件

- `<过程>/<name>/status.json`：`running`、`complete`、`failed` 或 `interrupted`，附带开始/结束时间、耗时秒数、完成任务的字幕条数、输入、输出与错误信息；运行中还会记录当前 `stage`/`value`/`total`/`unit`。
- `<过程>/batch-status.json`：实时批次计数（`complete`、`failed`、`running`、`pending`、`interrupted`）、失败列表以及每个任务的状态、耗时、字幕条数与阶段进度。
- `<过程>/batch-report.md`：文件夹批次的 Markdown 复核表（状态、耗时、条数、各轨 fast/brief 数、未翻译条目、错误）。它在计划生成后以及每次任务状态变化后原子重写，因此进程被杀也能留下准确快照。字段参考与实战经验见[长时间批处理运维](operations.zh-CN.md)。
- `<过程>/<name>.source.json`（`make` 生成）：用于判断配对是否完成的源文件标记与参数。
- `.state/lock`：每个过程目录的 `flock`；第二个写入者会收到 `Another run is writing`。

单个任务失败不会中断整个文件夹。调度器记录错误、继续处理剩余文件，全部尝试结束后打印总结并以状态码 `1` 退出。每完成一个任务会打印字幕条数与耗时（`[i/N] Complete: … (547 cues, 16m48s)`）。重跑同一命令会跳过已完成配对，并从缓存的 ASR 分块与翻译批次重试未完成、失败或中断的任务。按 Ctrl+C 会把当前任务标为 `interrupted`，保留缓存分块、翻译批次与预取 WAV，并以 `130` 退出。

### 退出码

| 状态码 | 含义 |
| --- | --- |
| `0` | 成功，包括带提示的 `check` |
| `1` | 输入、时间轴、模型、翻译、文件错误，或文件夹中有一个以上任务失败 |
| `2` | 命令行用法错误 |
| `130` | 被中断；缓存仍保留 |

## 测试与验证

- 不依赖 GPU 或网络的单元测试：`uv run --no-sync python -m unittest discover -s tests -v`（84 项）。
- `make` 测试通过模拟重任务通道验证失败隔离、`batch-status.json` 实时更新（含阶段进度）、重跑跳过已完成任务、音频预取就绪、Markdown 报告、成片/过程目录分离与旧项目自动升级；`deliver` 测试验证硬链接、符号链接回退、复制/移动/跳过模式、双文件夹重组、过程信息分离、嵌套目录、缺失源视频、路径校验、已成片目录与 CLI 命令；`cli` 测试验证帮助示例与视频随字幕链接；`asr` 测试验证音频缓存复用、有界 FFmpeg 命令，以及语言标签缺失分块的延后重试；`translate` 测试验证配置来源、HTTP 诊断、未翻译降级与整段空隙延展。
- 浏览器脚本语法检查：`node --check src/subtitle_cli/studio/app.js`。
- 环境变化后的真实 ASR 冒烟测试：`uv sync --locked --extra mlx`，再对示例媒体运行 `--duration 5 --offline --original-only`。

## 扩展点

- **新增源/目标语言：** 在 `core.py` 的 `LANGUAGES` 中登记，并保持提示词与格式测试通过。
- **新增字幕格式：** 在 `formats.py` 增加解析、渲染和提示规则，并扩展 `select_formats`。
- **调整调度策略：** 通道限制与预取策略集中在 `make.AudioPrefetcher` 与 `make.process`；除非后端明确支持安全并发，重 GPU 阶段应保持串行。
- **新增翻译后端：** 契约仍是 Chat Completions；任何实现 `/chat/completions` 的本地或托管服务都可接入，可选支持 `json_mode` 与 `qwen_thinking`。
