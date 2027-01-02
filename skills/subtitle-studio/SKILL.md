---
name: subtitle-studio
description: "用本地 Subtitle Studio CLI 为选中的视频、音频或已有 SRT/VTT 制作、翻译、校对并导出时间码一致的中英双轨字幕；支持十种源语言及额外目标语言。用于字幕制作、提取可用文字字幕、翻译字幕、批量处理媒体与格式转换。"
---

# Subtitle Studio

默认交付独立的 `.zh.srt` 和 `.en.srt`，两轨逐句时间码一致。源语言不是中英文时另保留原轨。除非用户明确只要原文，保持这份配套交付。

## 定位与调用

本技能随 `subtitle-cli` 仓库维护。相对路径按技能文件的真实路径解析；本地安装通常是指向仓库的符号链接。

通过本技能的 `scripts/subtitle.py` 调用实际 CLI：

```sh
python3 /path/to/subtitle-studio/scripts/subtitle.py --version
python3 /path/to/subtitle-studio/scripts/subtitle.py --help
```

将示例路径换成本技能的实际绝对路径。包装器会找到仓库的 `.venv/bin/subtitle`，保留当前目录、参数、环境和退出码。技能被单独复制时，设置 `SUBTITLE_CLI_PROJECT` 为仓库绝对路径。缺依赖时按提示在仓库执行 `uv sync --locked`；Apple Silicon 上做 ASR 再加 `--extra mlx`。不自动安装或下载模型。

用户终端可在仓库运行 `python3 scripts/install_global.py`，把 `subtitle` 链接进 `~/.local/bin`。此后可用 `subtitle video.mp4`、`subtitle /path/to/folder` 或显式 `subtitle make INPUT`。简易入口默认逐文件处理、保留独立中英 SRT，按路径和文件名判断已有字幕；无源语言标记的独立 SRT/VTT 需加 `--source CODE`。详细参数见 CLI 手册。

按当前任务阅读 [中文 CLI 手册](../../docs/cli.zh-CN.md) 或 [English CLI handbook](../../docs/cli.md)：参数、配置、缓存、批量示例和退出码以手册及当前 `--help` 为准。可运行样例在仓库 [examples](../../examples)。如果技能是复制安装，或用环境变量选择另一仓库，改从 `SUBTITLE_CLI_PROJECT` 指向的仓库读取 `docs/`、`examples/`，不要沿用上面的相对链接。

## 选择输入路线

1. 用户已有 SRT/VTT：用 `translate --source en|zh|其他代码`，保留原时间轴。只有转换格式时才用 `convert`。
2. 用户要提取媒体里的现成字幕：先用 `ffprobe` 查看字幕流及语言，再用 FFmpeg 显式选中合适的文字字幕流导出 SRT，然后走 `translate`。具体命令见手册[提取内嵌字幕](../../docs/cli.zh-CN.md#提取内嵌字幕)。CLI 没有 `extract` 子命令；图片字幕和烧录在画面中的字幕不能靠此步骤变成文字，需另做 OCR，或改走音轨识别并说明来源。
3. 无可用字幕或用户要重新识别对白：用 `run`。先检查音轨，正确设置从 0 开始的 `--audio-track`。已知语言就用 `--source`；不确定时用默认 `auto`。先 `--duration 60` 试跑，再在另一目录处理全片。
4. 用户选择多个文件：优先传入包含这些媒体的文件夹执行 `subtitle 文件夹`（`make`），它会统一规划批次、并行预取后续音频、串行执行 ASR/翻译；单个失败会继续处理其余文件并写入 `status.json`/`batch-status.json`，重跑同一命令即可跳过已完成并从缓存重试失败项。若需要显式清单、或每个文件单独输出目录，可逐个执行并正确引用路径（同名媒体用目录或唯一名字区分）；长期清单队列也可用仓库中的 `scripts/batch_subtitles.py`，它会生成 `commands.txt`、各视频 `process.log` 和 `status.json`，先用 `--dry-run` 核对命令；配合 `scripts/follow_batch_logs.py OUTPUT_DIR` 汇总到 `live.log`。

普通媒体任务不默认为飞书妙记、Echo 口播剪辑或宣传片制作；明确要求这些工作流时再转用相应技能。

## 执行要点

- 默认 `run` / `translate` 都需要已配置的 Chat Completions 服务；优先复用已有 `--config` 或环境变量。模板见 `examples/config.example.toml`，凭据仅从现有环境或私有配置读取，不写进技能、日志或仓库。翻译会向该服务发送字幕及上下文。
- 固定包含 `--format srt`，需要时增加 `vtt,txt`。TXT 没有时间码，不能替代配套字幕。`--also ja` 等可增加目标语言；`languages` 列出当前支持的十种语言。
- `--offline` 只约束 ASR 模型必须已缓存，翻译仍会请求配置的端点。只有明确要纯本地原文时才用 `--offline --original-only`；这条路径不产出翻译双轨。
- `--context` 放人名、术语和领域背景，`--replace '误识别=正确写法'` 修复 ASR 源文；替换不是字幕校对的替代品，已有字幕应在 Studio 修改。
- 保留输出目录下 `.state`，同参数重跑可复用已完成识别与翻译；预览与全片、不同输入用不同目录。失败时检查退出码和实际文件，不能宣布双轨成功。
- 多文件各自可识别不同语言；单文件默认会沿用最初识别的语言，不能承诺混合语言逐句切换准确。

## 校对与交付

运行 `check path.en.srt path.zh.srt` 检查结构、无重叠及两轨时间码。查看输出的 `layout`、`fast`、`brief` 数量及 `*.qa.json`；`check` 返回 0 仍可能有排版、速度和时长警告，不能当作专业交付验收通过。

`translate` 保留导入字幕的分句，原来过长的句子不会自动拆开。需要处理长句、换行、读速或译文时，用 `studio --media ... --en ... --zh ...` 复听、拆句、重排并用 Quality check 验收。CLI 检查阈值与 Studio 自定义交付规格不同；两者不可混称。预览压缩显示不等于实际字幕已经修复。导出编辑后的两轨，并重新检查导出的文件。

交付时给出实际生成的中英字幕路径、可选原轨/其他语言、QA 结果和仍需人工复核的片段。没有复听、未确认术语或未调用真实翻译模型时，按实际验证范围说明。

默认输出已经是可直接播放的结构：成片目录（默认 `<输入>.subtitles`）里放着视频硬链接与同名的 `.en.srt` / `.zh.srt`，过程信息目录（默认 `<成片>.process`）放 QA、状态与缓存；用 `-o DIR` 与 `--process DIR` 可改位置，`--video-mode copy|none` 可复制视频或只交付字幕（`make` 不移动源视频）。旧项目可用 `deliver PROJECT -o DIR --process DIR --relocate` 整理，或用 `deliver ... --video-mode move` 把源视频移入成片目录。
