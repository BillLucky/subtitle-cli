# Subtitle Studio

[English](README.md) · [简体中文](README.zh-CN.md) · [版本发布](https://github.com/BillLucky/subtitle-cli/releases) · [Apache-2.0](LICENSE)

本地双语字幕工作室：在 Apple Silicon 上用本机语音识别转写音视频，通过任意 Chat Completions 接口（包括本地 LLM）翻译成时间码一致的英语与简体中文字幕，再在浏览器波形编辑器里复听校对，并按交付规格检查后导出。

![字幕工作台的视频预览、音频波形与中英双语编辑区](docs/images/studio.png)

## 主要能力

- **两份配套字幕，而不是叠在一轨里。** 每次处理都会输出 `<name>.en.srt` 和 `<name>.zh.srt`，两轨逐句时间码完全一致，可直接用于播放器、剪辑软件或 100LS 的学习语言/母语轨道。支持十种语言（`zh`、`en`、`ja`、`ko`、`es`、`fr`、`de`、`it`、`pt`、`ru`）；源语言不在中英文之内时，会额外保留原语言轨道。
- **本地优先的语音识别。** Qwen3-ASR-1.7B 与 Qwen3-ForcedAligner-0.6B 通过 MLX 在 Apple Silicon 上运行。`--offline` 只使用已缓存权重，`--source` 可指定口语语言，`--source auto` 会按文件自动识别。
- **自带翻译服务。** 既可接云端 Chat Completions API，也可接本机模型服务。配置一次写入 `~/.config/subtitle-cli/config.toml`，或用 `--config` 指定私有配置，或用环境变量覆盖。
- **默认支持断点续跑。** 已完成的 ASR 分块与翻译批次缓存在 `.state/`。按 Ctrl+C 中断后，用同一命令、同一输出目录重跑即可接着做。
- **面向真实批量任务。** `subtitle /path/to/folder` 会把整个文件夹规划成一个可续跑的批次：后续视频的音频提取在 CPU 上并行预取，语音识别与翻译共用一条串行的 GPU 重任务通道。单个文件失败会被记录并跳过，其余文件继续跑完；重跑同一命令即可从缓存重试失败项。需要按清单排队时仍可使用 `scripts/batch_subtitles.py`。
- **校对与交付一站完成。** 波形试听、双轨同步改文字与时间码、拆分/合并预览、刷新后仍可撤销、术语表替换、行宽与读速检查、自定义交付规格、逐帧时间工具，以及基于文件的审阅交接。
- **默认就交付能直接播的成片。** 每次运行都会把视频和同名语言标记字幕（`<name>.mp4`、`<name>.en.srt`、`<name>.zh.srt`）放进同一个成片文件夹，VLC、IINA、mpv、Plex、Jellyfin 等播放器与媒体库自动识别并切换字幕轨；JSON、状态和缓存放进旁边的 `.process` 过程信息文件夹。视频默认用硬链接（不占额外空间、不改动原文件），也可复制或只交付字幕。

## 环境要求

| 使用场景 | 需要 |
| --- | --- |
| 语音识别（`run`、`make`、`subtitle video.mp4`） | Apple Silicon 的 macOS、FFmpeg（`ffmpeg` 与 `ffprobe` 在 `PATH` 中），以及 `uv sync --locked --extra mlx` |
| 编辑、翻译、转换或检查已有字幕 | Python 3.11+，执行 `uv sync --locked`；支持 macOS 与 Linux（CLI 使用 Unix 文件锁，不支持 Windows） |
| 翻译 | 已配置的 Chat Completions 接口，可为本地或远端服务 |

## 快速开始

### 1. 安装

```sh
git clone https://github.com/BillLucky/subtitle-cli.git
cd subtitle-cli
uv sync --locked --extra mlx          # 只处理已有字幕时可不加 --extra mlx
python3 scripts/install_global.py     # 将 ~/.local/bin/subtitle 链接到本仓库
subtitle --version
```

`install_global.py` 创建的是指向本仓库 `.venv/bin/subtitle` 的符号链接，因此请保留这份仓库目录，更新代码后执行 `uv sync --locked`。如果 `~/.local/bin` 不在 `PATH` 中，请先加入，或在仓库内使用 `uv run --no-sync subtitle`。

### 2. 配置翻译

保存 `~/.config/subtitle-cli/config.toml`（或用 `--config` 指向私有配置）：

```toml
[llm]
base_url = "http://127.0.0.1:8000/v1"   # API 根地址，会自动拼接 /chat/completions
model = "your-served-model-name"
workers = 2                             # 并行翻译批次数，1–4
json_mode = true                        # 要求返回 JSON 对象
# qwen_thinking = false                 # 仅当端点支持时启用
```

服务需实现 `POST <base_url>/chat/completions`。也可以使用本机模型，例如运行在 `http://127.0.0.1:8001/v1` 的 MLX 服务。需要鉴权时在环境中设置 `SUBTITLE_LLM_API_KEY`；`SUBTITLE_LLM_BASE_URL` 和 `SUBTITLE_LLM_MODEL` 会覆盖 TOML 中的同名配置。只做原文转写（`--original-only`）时无需翻译配置。

### 3. 生成第一对字幕

```sh
subtitle video.mp4                         # 自动识别语言，输出中英双轨 SRT
subtitle video.mp4 --source en --offline   # 指定语言，仅用已缓存的 ASR 权重
subtitle "/path/to/lessons"                # 逐个处理整个文件夹
```

不知道还有哪些选项时直接看帮助：`subtitle --help` 给出最快用法与默认输出结构，`subtitle make --help`（或任意子命令 `--help`）列出全部选项和示例；不带参数运行 `subtitle` 也会显示帮助。

处理长片前建议先做 60 秒预览，确认术语和译文质量。`run` 支持 `--duration`，而 `make` 和简写 `subtitle INPUT` 会处理整个输入：

```sh
subtitle run "videos/interview.mkv" --source en --duration 60 -o output/preview
subtitle run "videos/interview.mkv" --source en --config /path/to/config.toml -o output/interview
```

默认输出就是播放器能直接识别的干净结构：字幕与视频同名同目录，过程文件单独放。

```text
output/interview/                # 成片目录：视频 + 字幕，没有别的文件
  interview.mp4                  # 默认硬链接源视频（原文件不动、不占额外空间）
  interview.en.srt               # 英文字幕轨
  interview.zh.srt               # 简体中文字幕轨，时间码与英文一致
output/interview.process/        # 过程信息目录：只放 JSON、状态与缓存
  interview.qa.json              # 每轨的排版、读速、时长警告计数
  .state/                        # 音频预取、ASR 分块与翻译缓存，续跑时请保留
```

翻译已有字幕（`translate`）没有视频可放，成片目录里就只有字幕文件。`run`/`translate`/`make` 还会在过程目录写入 `<name>.source.json` 记录处理参数，用于跳过已完成结果；需要强制重做时加 `--force`。需要 WebVTT 或纯文本时加 `--format srt,vtt,txt`，需要更多目标语言时重复 `--also ja`。`-o DIR` 改成片目录，`--process DIR` 改过程目录，`--video-mode copy|none` 决定复制视频或只交付字幕。文件夹运行的过程目录还会写入 `batch-status.json`（每次任务状态变化原子刷新，记录状态、起止时间、耗时、字幕条数、当前阶段/进度与失败原因）和 `batch-report.md`（复核表格：各轨读速与过短字幕数、未翻译条目、错误）。

## 常用场景

| 目标 | 命令或选项 |
| --- | --- |
| 单个音视频生成中英双轨 | `subtitle video.mp4` 或 `subtitle make video.mp4` |
| 整个文件夹按顺序处理、可续跑 | `subtitle "/path/to/videos" --offline --config /path/to/config.toml` |
| 先看 60 秒预览 | `subtitle run video.mkv --source en --duration 60 -o output/preview` |
| 翻译已有英文 SRT（保留原时间轴） | `subtitle translate episode.en.srt --source en -o output/episode` |
| 其他源语言 | `subtitle run lesson.mp4 --source es` 或 `subtitle translate lesson.es.srt --source es` |
| 增加目标语言 | 追加 `--also ja --also fr` |
| 只输出原文轨，全程本地 | `subtitle run video.mp4 --source en --offline --original-only -o output/source` |
| 转换字幕格式 | `subtitle convert episode.en.srt episode.en.vtt`（SRT、VTT、TXT） |
| 校验两轨字幕 | `subtitle check episode.en.srt episode.zh.srt` |
| 视频与字幕放到一起、分离过程文件 | 默认行为：`subtitle .` 或 `subtitle video.mp4` 直接生成 |
| 自定义成片目录 / 过程目录 | 加 `-o DIR` / `--process DIR` |
| 复制视频而不是硬链接 / 成片里不要视频 | `--video-mode copy` / `--video-mode none` |
| 校对、修改并导出 | `subtitle studio --media video.mp4 --en episode.en.srt --zh episode.zh.srt` |
| 查看语言代码 | `subtitle languages` |

## 批量与长时间任务

### 文件夹模式

`subtitle "/path/to/videos" --config /path/to/config.toml --offline` 会递归扫描文件夹，并把全部文件规划为一个批次。若媒体旁边有同名的语言标记字幕（如 `lesson.mp4` 与 `lesson.en.srt`），会优先翻译该字幕而不重复识别音轨。

调度会按资源类型分工：

- **并行音频预取（CPU/磁盘）：** 有界 FFmpeg 工作池提前为后续媒体任务提取 16 kHz 单声道音频。默认使用 `max(2, min(4, CPU 核数 // 4))` 个低优先级 worker；可用 `--extract-workers N` 调整（`0` 关闭预取）。预取 WAV 存放在 `.state/audio/`，转写完成后删除（中断时保留，重跑无需重新提取）。
- **串行的重任务通道（GPU）：** 语音识别和翻译仍逐文件执行，因为 MLX 识别与本地 LLM 服务共享同一块 GPU/Metal 内存。任务内部的翻译批次已由 `[llm] workers` 并行。
- **单个失败不阻塞批次：** 某文件失败时，错误写入过程目录下的 `<name>/status.json`，其余文件继续处理，结束时在 `<process>/batch-status.json` 生成总结并以状态码 `1` 退出。
- **实时状态与续跑：** 日志行以 `[HH:MM:SS]` 开头；`batch-status.json` 在每次任务状态变化（开始、完成、失败、中断）后原子重写，运行中还会显示当前 `stage` 与 `value`/`total` 进度；完成任务打印 `[i/N] Complete: <文件> (547 条, 16m48s)`；收到 `SIGTERM` 也会记为 `interrupted`。用同一命令重跑会跳过已完成配对，并从缓存重试失败或中断的任务。单条字幕反复翻译失败时保留原文并列入 `untranslated`，不再拖死整个任务。监控命令与真实 28 个视频批次的调参经验见 [长时间批处理运维](docs/operations.zh-CN.md)。

源文件路径、大小、修改时间、选项与两轨时间码都一致时，已完成的配对会被跳过；更换模型或配置后需要重做时加 `--force`。成片默认放在输入旁边的 `<input>.subtitles`，过程文件默认放在旁边的 `<input>.subtitles.process`；`-o` 与 `--process` 可指定输入目录之外的位置。

需要续跑时重跑同一命令即可：已完成配对自动跳过，失败或中断的任务从已缓存的 ASR 分块和翻译批次继续，未处理任务接着执行。在不再需要续跑之前，请保留过程目录中的 `.state/`。

### 成片与过程信息为何分开

每次运行都会自动得到两个文件夹：

```text
videos.subtitles/                 # 成片目录：只放视频和字幕，直接拖进播放器
  Lesson One.mp4                  # 源视频的硬链接，原文件还在原处
  Lesson One.en.srt
  Lesson One.zh.srt
  Lesson Two.mp4
  Lesson Two.en.srt
  Lesson Two.zh.srt
videos.subtitles.process/         # 过程信息目录：JSON、状态、报告与缓存
  batch-status.json
  batch-report.md
  Lesson One/
    Lesson One.qa.json
    Lesson One.source.json
    status.json
    .state/
```

- `subtitle .` 在视频文件夹里运行后，成片目录就是旁边的 `<当前文件夹名>.subtitles`，过程目录是 `<当前文件夹名>.subtitles.process`；`subtitle video.mp4` 同理得到 `video.subtitles/` 与 `video.subtitles.process/`。
- 播放器只认视频同目录、同名的字幕，所以成片目录里不放任何 JSON。`VLC`、`IINA`、`mpv`、`Plex`、`Jellyfin` 会自动加载 `.en.srt` 与 `.zh.srt` 两条字幕轨。
- 视频默认硬链接（`--video-mode link`）：不占额外空间、不改动原文件；跨文件系统等无法硬链接时回退为符号链接。`--video-mode copy` 复制视频，`--video-mode none` 只交付字幕。需要把原始视频真正移到成片目录时用 `subtitle deliver ... --video-mode move`（见下）。
- 旧的 0.7 及更早版本项目（`.subtitles` 中是按标题分目录的 srt + JSON）在下次 `subtitle .` 时会自动升级成上述两个文件夹；也可以用 `subtitle deliver` 手动整理：

```sh
# 把旧项目整理成成片目录 + 过程信息目录（不移动源视频）
subtitle deliver "old.subtitles" -o "library" --process "library.process" --relocate

# 连原始视频也移动到成片目录
subtitle deliver "old.subtitles" -o "library" --process "library.process" \
  --video-mode move --relocate
```

### 清单队列

需要处理一批指定文件时，`scripts/batch_subtitles.py` 会逐个运行 `subtitle run`，记录实际命令，失败单片最多重试 3 次，遇到持续失败就停下，重跑时从断点继续。清单中每项需要绝对 `input` 路径、唯一且不含路径的 `name`，以及 `source` 语言代码（或 `auto`）：

```json
[
  {"input": "/abs/path/lesson-01.mp4", "name": "lesson-01", "source": "en"},
  {"input": "/abs/path/lesson-02.mp4", "name": "lesson-02", "source": "auto"}
]
```

```sh
# 先核对将要执行的命令
python3 scripts/batch_subtitles.py manifest.json \
  --output /path/to/subtitles --config /path/to/config.toml --offline --dry-run

# 后台运行并防止 macOS 空闲休眠
caffeinate -i nice -n 10 python3 scripts/batch_subtitles.py manifest.json \
  --output /path/to/subtitles --config /path/to/config.toml --offline
```

- 批量文件：`commands.txt` 保存计划执行的命令；后台启动器还可以写入 `queue.pid` 和批次级 `queue.log`。
- 单个视频文件：`<name>/process.log`、`<name>/status.json`、`<name>/<name>.qa.json`。
- 输出目录中同时有 `manifest.json` 与 `queue.pid` 时，可以把所有日志合并成一个实时时间线：

  ```sh
  python3 scripts/follow_batch_logs.py /path/to/subtitles
  tail -F /path/to/subtitles/live.log
  ```

- `--offline` 只限制 ASR 模型下载，翻译仍会请求配置的接口。
- 续跑只需对同一清单、同一输出目录重跑。已有中英字幕且通过 `check` 的视频会被跳过。
- `check` 只验证结构与两轨时间码一致；`.qa.json` 与 `batch-report.md` 中的 `fast`、`brief`、`layout`、`untranslated` 仍需复核。切句阶段已会让短字幕借用后续空隙延长到舒适阅读时长。

## 在 Studio 中校对与交付

```sh
subtitle studio --media video.mp4 \
  --en output/interview/interview.en.srt \
  --zh output/interview/interview.zh.srt \
  --title "Interview"
```

打开 <http://127.0.0.1:8765>。不带参数启动时，点 **Open files** 选择字幕对，也可以再选择媒体边播边校。用 `--port` 指定其他端口。浏览器无法直接播放的封装格式可先生成预览副本：

```sh
ffmpeg -i input.mkv -map 0:v:0 -map 0:a:0 \
  -vf 'scale=-2:480' -c:v libx264 -preset fast -crf 24 \
  -c:a aac -movflags +faststart preview.mp4
```

- 点字幕跳播、循环试听；拖时间轴上选中字幕的边缘会同步调整两轨；缩放到 5 秒可微调。
- 可直接改任一种语言文字或共享时间码。**Split** 同步拆分两轨；**Merge…** 先预览下一句再合并；**Undo**（在文本框外按 Cmd/Ctrl+Z）可撤销最近 40 步修改，刷新页面后仍有效。
- **Needs attention** 列出长行、过短和读速过快的字幕。**Glossary** 按语言保存项目术语，预览命中项后应用到指定轨道。
- **Quality check** 按句统计行宽、读速与时长。点问题可跳转，按 **N** 继续看同类问题；**Save report** 导出 JSON 报告。

  | 规格 | 每轨最多行数 | 英文 / 中文每行显示列 | 英文 / 中文每秒显示列 | 显示时长 |
  | --- | --- | --- | --- | --- |
  | Standard | 2 | 42 / 42 | 24 / 24 | 0.83–6.5 秒 |
  | Studio | 2 | 42 / 32 | 20 / 18 | 1–6 秒 |

  Standard 会在导出时拦截无效时间码和排版超限，读速、时长只作提示；Studio 也会拦截读速与时长超限。一个全角汉字通常占两列。

- **Reflow** 调整当前字幕的换行；**Reflow layouts…** 预览并批量修复全片可安全处理的字幕。
- **Timing tools** 分析视频帧，用 `,` 和 `.` 逐帧移动，吸附候选镜头切点，并从播放头设置 In/Out 应用到两轨。启动时加 `--alignment output/interview/.state/asr/<job>/transcript.json` 可显示可选的 ASR 字词级时间戳。
- **Manage delivery profiles** 可保存和复用命名的交付规格（行宽、读速、时长、最小间隔），也支持 JSON 交换。
- **Review** 导出可移交的项目 JSON，包含字幕、术语表、交付规格、批注和版本历史。队友通过 **Open files → Open project copy** 打开并挂载同一视频，以另一位审阅者身份写批注、退回或批准。通过签核要求版本已送审、批注均已解决且交付检查通过。
- **Export** 把两轨字幕打包为 ZIP 下载。草稿、术语表和撤销历史保存在当前浏览器项目中；通过文件选择器加载的媒体刷新后需要重新关联。

## 翻译配置

可从 [examples/config.example.toml](examples/config.example.toml) 复制。默认配置路径为 `~/.config/subtitle-cli/config.toml`（设置了 `XDG_CONFIG_HOME` 时为 `$XDG_CONFIG_HOME/subtitle-cli/config.toml`）。

| `[llm]` 配置 | 默认值 | 作用 |
| --- | --- | --- |
| `base_url` | 必填 | Chat Completions API 根地址，包含 `/v1` 或网关前缀 |
| `model` | 必填 | 端点接受的模型标识 |
| `api_key` | 不设置 | 可选的 Bearer 令牌；建议改用 `SUBTITLE_LLM_API_KEY` |
| `workers` | `1` | 并行翻译批次数，`1`–`4` |
| `json_mode` | `true` | 请求 `response_format: {"type": "json_object"}`；不支持时关闭 |
| `qwen_thinking` | 不设置 | 发送 `chat_template_kwargs.enable_thinking`；仅在端点支持时使用 |

非空的 `SUBTITLE_LLM_BASE_URL`、`SUBTITLE_LLM_MODEL`、`SUBTITLE_LLM_API_KEY` 环境变量会覆盖 TOML 值。翻译只向接口发送字幕文本、时间信息、相邻对白和 `--context`，不会上传媒体。翻译失败时任务会报错退出，不会把未翻译原文当作成功译文写出。解析或排版检查反复失败的批次会拆成更小的批次重试，拆分成功的结果会写回父批次缓存；本地模型用中文引号当 JSON 分隔符的情况会自动修复。重跑同一输出目录即可复用缓存。

## 故障排查

| 现象 | 处理方法 |
| --- | --- |
| `Configure [llm] base_url and model` | 创建配置文件、传 `--config`、设置环境变量，或改用 `run --original-only` |
| `Cannot lay out speech near Ns` | 升级到最新版本；旧版本遇到混合文字或超长 ASR token 会失败。用同一输出目录重跑可复用已缓存的转写稿 |
| 文件夹中部分任务失败 | 查看 `<输出目录>/batch-status.json` 与失败任务的 `status.json`，修复原因后重跑同一命令；已完成任务会跳过，失败任务从缓存续跑 |
| `deliver` 报 `video source not found` | 源视频已被移动或删除；恢复视频位置后重跑，或加 `--video-mode none` 只交付字幕 |
| `deliver` 报 `Nothing to deliver` | 该目录已经是只有字幕和视频的成片目录；它不需要再整理 |
| `Local ASR could not initialize` / 无 Metal 设备 | 在可访问 GPU 的正常 Apple Silicon 桌面会话中运行；重新下载权重无法解决 |
| 翻译 HTTP 或连接错误 | 错误行会给出请求地址、模型与配置来源；据此检查端点、密钥和网络，再用同一输出目录重跑 |
| 端点拒绝 JSON 模式 | 设置 `json_mode = false`；端点不支持时不要启用 `qwen_thinking` |
| 翻译回复无法解析 | 可修复的情况会自动处理；失败批次拆分后的结果会缓存，重跑同一命令即可 |
| `--offline` 报缺少缓存模型 | 联网运行一次以缓存模型，或用 `--asr-model`、`--aligner` 指向本地目录 |
| 识别语言不对 | 用正确的 `--source` 代码重跑 |
| `Another run is writing` | 等待正在运行的任务完成，或换一个输出目录；任务进行中不要删除锁文件 |
| `Time ranges differ` 或重叠报错 | 修正源字幕时间码，或让两轨时间码保持一致 |
| `check` 通过但仍有警告 | `layout`、`fast`、`brief` 都是警告，交付前需要在 Studio 中复核 |
| 浏览器画面空白 | 生成 H.264/AAC 预览副本并传给 `--media` |
| 端口被占用 | 用另一个 `--port` 启动 Studio，并打开对应地址 |
| `subtitle: command not found` | 将 `~/.local/bin` 加入 `PATH`，或重跑 `python3 scripts/install_global.py` |

## 文档

- [中文 CLI 手册](docs/cli.zh-CN.md) · [English CLI handbook](docs/cli.md) —— 全部参数、工作流、输出文件、退出码与故障处理
- [架构与技术说明](docs/architecture.zh-CN.md) · [Architecture and technical notes](docs/architecture.md) —— 模块划分、调度与资源模型、缓存键与续跑设计
- [长时间批处理运维](docs/operations.zh-CN.md) · [Operating long batches](docs/operations.md) —— 实时状态文件、并发调参，以及 28 个视频实战批次的经验教训
- [可运行样例](examples/README.md) —— 时间码一致的小字幕文件与不含凭据的配置模板
- [本地 Agent 技能](docs/skills.md) —— 为 Codex 类 Agent 安装随仓库维护的 `subtitle-studio` 技能
- [更新日志](CHANGELOG.md) —— 版本历史与行为变化
- [协作指南](CONTRIBUTING.md) —— 开发环境、测试与问题标签

## 适用范围与限制

- 本机语音识别依赖 Apple Silicon 上的 MLX；编辑、翻译和转换已有字幕不需要。
- 自动语言识别会为每个文件确定一种口语语言，不保证同一文件内混合语种逐句切换。已知语言素材请用 `--source` 指定。
- CLI 不负责提取内嵌字幕轨，也不做画面文字 OCR。可先用 `ffprobe`/`ffmpeg` 导出文字字幕，再执行 `subtitle translate`，见[提取内嵌字幕](docs/cli.zh-CN.md#提取内嵌字幕)。
- `check` 与 `*.qa.json` 只是时间轴和排版的警告，不等于编辑审校通过；人名、数字、单位、否定和技术术语仍需复核。
- CLI 使用 Unix 文件锁，不支持 Windows。接收方的交付规格与内置规格不同时，以对方规格为准。

## 许可证

本项目依据 [Apache License 2.0](LICENSE) 授权。你可以按许可证条款使用、修改和分发本项目（包括商业用途），但需保留版权与许可证声明。
