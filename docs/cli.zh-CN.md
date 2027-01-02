# CLI 使用手册

[English](cli.md) · [简体中文](cli.zh-CN.md) · [项目 README](../README.zh-CN.md)

Subtitle Studio 可以把视频、音频或已有字幕制作成时间轴完全对应的多语言字幕。正常的识别或翻译任务始终生成 **两个独立、配套的英文和简体中文字幕文件**。原语言为西班牙语等其他语言时，还会保留原语言字幕。各语言逐条共享起止时间，可供播放器、剪辑工具或 100LS 的学习语言与母语轨道使用。

本手册对应实际实现的 CLI。交付规范、双轨编辑、术语表、审阅版本和中英字幕 ZIP 导出在浏览器编辑器中完成。CLI 目前不生成把两种语言叠放在同一个文件中的字幕格式。

## 安装与第一次运行

运行 `uv sync --locked` 后，可用 `python3 scripts/install_global.py` 安装全局短命令。脚本把当前仓库的可执行文件链接到 `~/.local/bin/subtitle`，遇到同名的其他文件会停止。确保 `~/.local/bin` 在 `PATH` 中，即可在任意目录运行；更新仓库后重新执行 `uv sync --locked`。

以下命令在仓库根目录执行。示例使用 `uv run --no-sync subtitle`；激活项目虚拟环境后，可以直接使用等价的 `subtitle` 命令。

```sh
uv sync --locked
uv run --no-sync subtitle --help
uv run --no-sync subtitle --version
uv run --no-sync subtitle languages
```

本地语音识别使用 Apple Silicon Mac，并需安装可选的 MLX 依赖。请另外安装 FFmpeg，确保 `ffmpeg` 和 `ffprobe` 已加入 `PATH`。

```sh
uv sync --locked --extra mlx
ffmpeg -version
ffprobe -version
```

项目要求 Python 3.11 及以上版本。当前 CLI 使用 Unix 文件锁，不支持 Windows。浏览器编辑、格式转换、字幕校验和已有字幕翻译不需要 MLX 或 ASR 权重；媒体识别需要 MLX 扩展、FFmpeg 以及识别和对齐模型。

正常运行 `run` 或 `translate` 前，先完成[翻译配置](#翻译配置)。建议先用一分钟检查效果：

```sh
uv run --no-sync subtitle run "videos/interview.mp4" \
  --source en --duration 60 --format srt,vtt \
  -o output/interview-preview
```

首次运行可能下载模型。检查一分钟的结果后，换一个输出目录处理完整内容：

```sh
uv run --no-sync subtitle run "videos/interview.mp4" \
  --source en --format srt,vtt -o output/interview
```

## 自动处理单文件或文件夹

```sh
subtitle video.mp4
subtitle /path/to/videos --offline
subtitle lesson.en.srt
subtitle make video.mp4 --source en --config /path/to/config.toml
```

`subtitle INPUT` 等同于 `subtitle make INPUT`。媒体默认由本地 ASR 自动识别语言，也可用 `--source` 指定。字幕文件需有 `.en.srt`、`.zh.vtt` 等语言后缀；没有时显式指定 `--source CODE`。同目录下媒体与同名的语言标记字幕并存时，优先用已有字幕。

文件夹会递归扫描并作为一个批次统一规划。一个有界的预取池会用低优先级 FFmpeg 并行提取后续媒体文件的 16 kHz 单声道音频（`--extract-workers N`，默认 `max(2, min(4, CPU 核数 // 4))`，设为 `0` 关闭）。语音识别和翻译仍在单个重任务通道里逐文件执行，因为两者都使用 GPU/Metal，本地翻译服务也共享同一块 GPU。这样把 CPU/磁盘密集的音频提取与 GPU 任务重叠起来，同时不会压垮笔记本；转写完成后预取的音频会被删除。

默认输出是可直接播放的成片目录与独立的过程信息目录：单文件成片默认在旁边的 `<文件主名>.subtitles`，文件夹成片默认在旁边的 `<文件夹名>.subtitles`（保留相对子目录），过程信息默认是 `<成片目录名>.process`。成片目录中，音视频与同名语言字幕放在一起（如 `interview.mp4`、`interview.en.srt`、`interview.zh.srt`），播放器会自动识别两条字幕轨；视频默认硬链接源文件（不改动原文件、不占额外空间），`--video-mode copy` 复制，`--video-mode none` 只放字幕。过程目录保存 `.qa.json`、`.source.json`、`status.json` 与 `.state/` 缓存。`-o DIR` 指定成片目录，`--process DIR` 指定过程目录，二者都必须在输入文件夹外。同一源路径、大小、修改时间、处理参数、所需格式和中英时间码都匹配时重跑会跳过；切换翻译服务或人工复核后可用 `--force` 强制重做。

单个任务失败时，批次会把错误写入过程目录下该任务的 `status.json`，继续处理剩余文件，并在总结后以状态码 `1` 退出。用同一命令重跑会跳过已完成配对，并利用已缓存的 ASR 分块与翻译批次重试失败或中断的任务。`<过程目录>/batch-status.json` 会列出每个任务的状态、起止时间、耗时、字幕条数与失败原因，并在每次任务状态变化后原子重写，运行中即可查看实时进度。任务运行期间，其 `status.json` 与批次条目还会记录当前 `stage`（`extract`、`asr`、`segment`、`translate`）以及 `value`、`total`、`unit`。日志行前缀本地时间 `[HH:MM:SS]`，收到 `SIGTERM` 会记为 `interrupted`，完成任务打印 `[i/N] Complete: <文件> (547 条, 16m48s)`；文件夹运行还会在过程目录写入 `batch-report.md` 复核表格。监控方法与调参经验见 [长时间批处理运维](operations.zh-CN.md)。

`make` 支持 `--source`、`--config`、`--context`、`--offline`、`--also`、`--format`、`--asr-model`、`--aligner`、`--audio-track`、`--extract-workers`、`--video-mode` 和 `--process`；格式必须包含 SRT。成片与过程目录必须位于输入文件夹外。`--offline` 只约束 ASR 模型下载，翻译仍调用配置的端点。`--video-mode` 只接受 `link`（默认）、`copy` 或 `none`，不移动源视频；需要把原视频移入成片目录时，请在确认批次成功后运行 `subtitle deliver --video-mode move`。旧的 0.7 及更早版本的 `.subtitles` 工作目录会在处理时自动升级为成片目录 + 过程目录。需要更细的控制时继续使用 `run`、`translate`。

## 选择工作流

| 输入或目标 | 命令 | 结果 |
| --- | --- | --- |
| 英文视频或音频 | `run INPUT --source en` | 英文原字幕和中文译文 |
| 中文视频或音频 | `run INPUT --source zh` | 中文原字幕和英文译文 |
| 其他支持语言的媒体 | `run INPUT --source es` | 西班牙语原字幕、中文和英文 |
| 已有原语言字幕 | `translate INPUT --source en` | 保留原时间轴，生成中英配套字幕 |
| 增加目标语言 | 添加 `--also ja --also fr` | 常规结果加日语和法语 |
| 仅在本地识别原文 | `run INPUT --original-only` | 只生成原语言字幕，跳过翻译 |
| 转换字幕格式 | `convert INPUT OUTPUT` | SRT、WebVTT 或纯文本 |
| 校验配套字幕 | `check EN.srt ZH.srt` | 校验时间轴并报告排版提示数量 |
| 视频与字幕同目录交付 | `deliver PROJECT -o LIBRARY` | 干净成片目录，视频与语言字幕同名配对 |
| 审校并制作交付文件 | `studio --en EN.srt --zh ZH.srt` | 本地浏览器编辑器 |

`run` 接受 FFmpeg 能够解码的媒体，例如 MKV、MP4、WAV、MP3、M4A，实际取决于所用编码。它对所选音轨进行语音识别，不读取视频内嵌字幕，也不识别画面上烧录的文字。已有文本字幕轨时，可使用下文的[内嵌字幕提取流程](#提取内嵌字幕)。

## 常用场景

### 英文、中文媒体识别

```sh
# 英文录音：保留英文，翻译为简体中文。
uv run --no-sync subtitle run "videos/product interview.mkv" \
  --source en --name interview --format srt,vtt,txt \
  --context "Acme; presenter: Maya; product: Field Notes" \
  -o output/interview

# 中文录音：保留中文，翻译为英文。
uv run --no-sync subtitle run "audio/中文访谈.m4a" \
  --source zh --name interview-zh -o output/interview-zh

# 使用第二条音轨，序号从 0 开始。
uv run --no-sync subtitle run "videos/multitrack.mkv" \
  --source en --audio-track 1 -o output/multitrack
```

`--context` 使用简短、相关的人名和术语，为识别和翻译提供上下文。已知的识别拼写错误可以用 `--replace '原文=替换文本'` 修正，支持重复指定。替换发生在源字幕整理阶段，不会改写缓存中的原始识别结果。

```sh
uv run --no-sync subtitle run "videos/interview.mp4" \
  --source en --replace 'Acmey=Acme' --replace 'fieldnotes=Field Notes' \
  -o output/interview
```

### 其他语言与额外输出

```sh
# 西班牙语原文 + 中文 + 英文 + 日语 + 法语。
uv run --no-sync subtitle run "videos/lesson-es.mp4" \
  --source es --also ja --also fr --format srt,vtt \
  -o output/lesson-es

# 由 ASR 自动识别口语语言。
uv run --no-sync subtitle run "audio/recording.wav" -o output/recording
```

自动识别会将首次检测到的口语语言用于该文件后续片段。批量处理时，各文件分别检测；同一录音内部切换语言的可靠性尚无保证。短片或已知语言建议显式指定 `--source`。CLI 暂无按说话人分配语言的选项，各目标语言也不会生成独立切分的时间轴。

### 翻译已有字幕

```sh
uv run --no-sync subtitle translate examples/sample.en.srt \
  --source en -o output/sample

uv run --no-sync subtitle translate examples/sample.zh.srt \
  --source zh --format srt,vtt -o output/sample-zh

uv run --no-sync subtitle translate examples/sample.es.srt \
  --source es --also ja -o output/sample-es
```

这些命令调用配置的 LLM，逐毫秒保留源文件的起止时间，不运行语音识别。`--source` 必须是输入字幕的实际语言；已有字幕不能使用 `auto`。

输入必须是 UTF-8 编码的 SRT 或 WebVTT，各条字幕需要非空、顺序正确且不重叠。滚动字幕存在重叠或时间码不合法时，先修复再翻译。纯文本没有时间轴，不能作为字幕输入。

### 使用已缓存模型，仅识别原文

```sh
uv run --no-sync subtitle run "videos/interview.mp4" \
  --source en --offline --original-only -o output/source-only
```

`--offline` 只控制 ASR 和对齐模型的下载，不会关闭翻译请求。与 `--original-only` 一起使用，并确保模型已在本机，可以仅在本地完成原文识别。`--original-only` 是常规中英配套输出的显式例外，不能与 `--also` 同时使用。

自行管理权重时，可以指定本地模型目录：

```sh
uv run --no-sync subtitle run "audio/recording.wav" \
  --source en --offline --original-only \
  --asr-model "/models/Qwen3-ASR-1.7B" \
  --aligner "/models/Qwen3-ForcedAligner-0.6B" \
  -o output/source-only
```

### 处理一组指定文件

每次 CLI 任务接受一个输入。可以通过顺序循环，让每个录音使用独立的默认输出目录和缓存：

```sh
(
  for input in "videos/lesson 1.mp4" "videos/lesson 2.mkv"; do
    uv run --no-sync subtitle run "$input" --source en --format srt,vtt || exit "$?"
  done
)
```

文件主名称相同时，应分别指定输出目录或名称。同一输出目录不能被多个任务同时写入。

较长的本地任务可以使用仓库附带的 `scripts/batch_subtitles.py`。它读取 JSON 清单，按顺序为每个媒体执行一次 `subtitle run`，并记录命令、日志与状态；`--dry-run` 只生成命令清单。清单元素包含绝对路径 `input`、唯一文件主名 `name`、源语言 `source`。示例：

```json
[{"input": "/path/to/video.mp4", "name": "lesson-01", "source": "en"}]
```

```sh
python3 scripts/batch_subtitles.py manifest.json \
  --output /path/to/subtitles --offline --dry-run
python3 scripts/batch_subtitles.py manifest.json \
  --output /path/to/subtitles --offline
```

运行前需配置翻译端点。`--offline` 只限制 ASR 模型下载，不限制翻译服务。重跑同一清单可跳过已通过时间轴校验的配套字幕，失败时停在该视频并保留缓存。仍应阅读每个 `.qa.json`；时间轴校验成功不代表阅读速度与译文已经验收。

`queue.log` 通常仅在切换视频时更新，当前视频的详细进度在它的 `process.log`。如果队列以后台进程运行，并在输出目录写有 `queue.pid`，可另启单一日志汇集器：

```sh
python3 scripts/follow_batch_logs.py /path/to/subtitles
tail -F /path/to/subtitles/live.log
```

汇集器从当前日志末尾开始，不重放之前所有内容；每条新增日志附上本地时间和视频名。队列退出后，它会写入完成数量并自行退出。

## 翻译配置

参考 [examples/config.example.toml](../examples/config.example.toml)。默认配置文件为 `~/.config/subtitle-cli/config.toml`，也可以用 `--config /path/to/config.toml` 指定。设置了 `XDG_CONFIG_HOME` 时，默认路径为 `$XDG_CONFIG_HOME/subtitle-cli/config.toml`。

```toml
[llm]
base_url = "http://127.0.0.1:8000/v1"
model = "your-model-name"
workers = 1
json_mode = true
# qwen_thinking = false
```

服务需在 `<base_url>/chat/completions` 实现 Chat Completions API。`base_url` 填 API 根地址，保留服务要求的 `/v1` 或网关前缀。支持 HTTP 和 HTTPS，不接受 URL 内的账号信息、查询参数或片段。

| `[llm]` 设置 | 默认值 | 用途 |
| --- | --- | --- |
| `base_url` | 必填 | Chat Completions API 根地址 |
| `model` | 必填 | 服务端接受的模型名称 |
| `api_key` | 未设置 | 可选 Bearer 凭据，建议通过环境变量提供 |
| `workers` | `1` | 同时翻译的批次数，整数 `1` 至 `4` |
| `json_mode` | `true` | 请求 `response_format: {type: "json_object"}`；服务不支持时可关闭 |
| `qwen_thinking` | 未设置 | 设置后发送 `chat_template_kwargs.enable_thinking`，仅用于支持该参数的服务 |

以下非空环境变量优先于同名 TOML 配置：

```sh
export SUBTITLE_LLM_BASE_URL="http://127.0.0.1:8000/v1"
export SUBTITLE_LLM_MODEL="your-model-name"
# 需要鉴权时，通过终端环境或密钥管理工具设置 SUBTITLE_LLM_API_KEY。
```

翻译会向该地址发送字幕文本、时间信息、相邻对话和提供的术语上下文，不上传视频或音频。本机可访问的本地 LLM 可以让翻译也留在本机；远程服务需要网络连接，即使使用了 `run --offline`。浏览器编辑、格式转换和字幕校验不会调用 LLM。

每条译文保留源字幕的顺序及毫秒级边界。翻译使用相邻对话理解上下文，同时保证一条输入对应一条输出。系统会校验模型回复、重试暂时性失败并缓存成功的批次。部分批次若反复无法通过解析或排版检查，会拆分为更小的批次重试；拆分成功的译文会同时写入原批次缓存，续跑时直接复用。本地模型偶发把中文引号用作 JSON 字符串分隔符时，解析前会自动修正。翻译最终失败时，任务会报错，不会把未翻译的原文伪装成目标语言字幕。交付前仍应检查人名、金额、单位、否定语义和专业术语。

## 全部命令与参数

### 全局选项

```text
subtitle --help
subtitle --version
subtitle COMMAND --help
```

全局及每个子命令均支持 `-h`、`--help`。全局 `--version` 输出当前安装的包版本。

### `run`

```text
subtitle run INPUT [共用选项] [识别选项]
```

`INPUT` 为视频或音频路径。含空格的路径需要加引号。

### `run` 与 `translate` 共用选项

| 选项 | 默认值 | 含义 |
| --- | --- | --- |
| `-o DIR`、`--output DIR` | 当前目录下的 `<name>.subtitles` | 成片目录：字幕与硬链接视频 |
| `--process DIR` | `<输出目录>.process` | 过程信息目录：QA JSON、状态与缓存 |
| `--name STEM` | 输入文件主名称 | 输出文件主名称，不能包含目录路径 |
| `--format LIST` | `srt` | 小写格式名，以逗号分隔：`srt,vtt,txt`；重复项会去重 |
| `--also CODE` | 无 | 额外语言，可重复指定 |
| `--config PATH` | 用户默认配置路径 | 翻译 TOML 配置文件 |
| `--context TEXT` | 空 | 本次录音相关的简短人名和术语 |

### `run` 专用识别选项

| 选项 | 默认值 | 含义 |
| --- | --- | --- |
| `--source CODE` | `auto` | 口语语言，支持 `auto` 或下表中的十个代码 |
| `--asr-model ID_OR_DIR` | `Qwen/Qwen3-ASR-1.7B` | Hugging Face 模型 ID 或本地目录 |
| `--aligner ID_OR_DIR` | `Qwen/Qwen3-ForcedAligner-0.6B` | Hugging Face 对齐模型 ID 或本地目录 |
| `--audio-track N` | `0` | 音轨序号，从 0 开始，不能为负数 |
| `--duration SECONDS` | 完整媒体 | 正数且有限的秒数，只处理开头 N 秒 |
| `--replace OLD=NEW` | 无 | 已知 ASR 拼写修正，支持重复指定，两侧均需非空 |
| `--offline` | 关闭 | 要求 ASR 与对齐权重已在本地可用 |
| `--original-only` | 关闭 | 跳过翻译配置，仅输出原语言字幕 |

`--duration` 没有配套的开始位置参数。处理中间片段时，先制作独立媒体片段，再以该片段的零点作为字幕时间起点。

### `translate`

```text
subtitle translate INPUT --source CODE [共用选项]
```

`INPUT` 为 UTF-8 `.srt` 或 `.vtt` 文件。必须指定 `--source`，且不支持 `auto`。上面的共用选项均可使用；`--offline`、`--duration`、`--replace`、`--original-only` 等识别选项不可使用。

未指定 `--name` 时，会去除输入主名称末尾的源语言后缀：`episode.en.srt --source en` 的输出主名称为 `episode`；`episode.draft.en.srt` 对应 `episode.draft`。显式提供的 `--name` 优先。

### `make`

```text
subtitle make INPUT [--source CODE] [--config PATH] [--context TEXT]
                    [--format LIST] [--also CODE] [--offline] [--force]
                    [--asr-model ID_OR_DIR] [--aligner ID_OR_DIR]
                    [--audio-track N] [--extract-workers N]
                    [--video-mode link|copy|none] [--process DIR]
```

`make` 也可简写为 `subtitle INPUT`。它会规划单个文件或递归发现的文件夹：有可用字幕时路由到 `translate`，媒体则走 `run`，并按路径顺序处理。共用选项与 `run`、`translate` 一致；`--force` 忽略已完成配对，`--extract-workers` 设置并行音频预取池大小（`0`–`8`，`0` 关闭预取，默认值随 CPU 核数决定）。同一时刻只运行一个 ASR/翻译任务；后续若干媒体文件的音频提取会以低优先级 FFmpeg 提前并行进行。结果默认直接写入干净的成片目录（视频硬链接 + 同名语言字幕），QA、状态与缓存写入旁边的 `<成片目录名>.process`。`--video-mode` 默认 `link`，可设为 `copy` 或 `none`；不支持 `move`，以免批次失败时源视频已离开原位。

### `deliver`

```text
subtitle deliver PROJECT [-o DIR] [--process DIR] [--relocate]
                         [--video-mode link|copy|move|none]
```

`PROJECT` 是旧版本（0.7 及更早）生成的、按标题分目录存放字幕与 JSON 的项目目录。新版本的 `make`/`run`/`translate` 默认已经生成干净的成片目录，通常不需要再运行 `deliver`；它用于手动整理旧项目、把单独的成片目录重新组装，或把源视频移动到成片目录。`deliver` 让视频与语言标记字幕同名同目录（例如 `Lesson One.mp4`、`Lesson One.en.srt`、`Lesson One.zh.srt`），VLC、IINA、mpv、Plex、Jellyfin 会自动识别并按语言切换。`-o/--output` 指定成片目录，省略时使用项目旁边的 `<名称>.delivery`（去掉 `.subtitles` 后缀）。`--process DIR` 是过程信息目录的旧称 `--meta` 的新名字，二者等价。

`--video-mode` 控制源视频如何进入成片目录：

| 模式 | 行为 |
| --- | --- |
| `link`（默认） | 在成片目录为源视频建立硬链接，不占额外空间，原文件保持原位；无法硬链接时回退为符号链接 |
| `copy` | 复制源视频到成片目录，原文件保持原位 |
| `move` | 把源视频移动到成片目录；目标已存在且不是同一文件时拒绝覆盖 |
| `none` | 不放置视频，只交付字幕 |

默认不修改项目目录：字幕复制到成片目录，项目中的字幕与 JSON 保持原样，成片动作记录在项目根目录的 `delivery.json`。加 `--relocate` 后，字幕从项目移到成片目录并清理空目录；同时提供 `--process DIR` 时，每个标题的 `*.qa.json`、`*.source.json`、`status.json`、`.state/`，以及项目根目录的 `batch-status.json`、`batch-report.md`、日志和 `delivery.json` 全部移到过程信息目录，清空后的项目目录会被删除。`--process` 必须与 `--relocate` 一起使用，且不能位于项目或成片目录内。

视频来源优先读取 `<name>.source.json` 的第一项（媒体路径），缺失时回退到 `batch-status.json` 中该任务的 `input`。文件夹结构会保留：输入的子目录在成片目录中对应同名子目录。目标文件名与其它标题冲突、成片目录位于项目内，或 `--process` 与项目/成片目录重叠时直接报错。已经只有视频和字幕的成片目录会提示 `Nothing to deliver`。找不到源视频的字幕仍会交付，但该标题记为失败，命令以状态码 `1` 结束并在 `delivery.json` 的 `failures` 中列出。重复运行是幂等的：已链接、已复制或已移动的视频会被识别并跳过。

```sh
# 把旧项目整理成成片目录 + 过程信息目录（不移动源视频）
subtitle deliver "old.subtitles" -o "library" --process "library.process" --relocate

# 把源视频也移入成片目录，并移除清空后的项目与原视频目录
subtitle deliver "old.subtitles" -o "library" --process "library.process" \
  --video-mode move --relocate

# 只生成成片目录，不改动处理项目
subtitle deliver "old.subtitles" -o "library"
```

### `convert`

```text
subtitle convert INPUT OUTPUT
```

输入为 UTF-8 SRT 或 WebVTT，输出扩展名选择 `.srt`、`.vtt` 或 `.txt`。SRT/VTT 转换保留时间轴；纯文本每条字幕输出一行，合并条目内换行，不含时间码。转换不会翻译或识别语音。输入和输出不能指向同一个文件。

```sh
uv run --no-sync subtitle convert examples/sample.en.srt output/sample.en.vtt
uv run --no-sync subtitle convert examples/sample.zh.srt output/sample.zh.txt
```

### `check`

```text
subtitle check TRACK [TRACK ...]
```

每个轨道都必须是合法的 UTF-8 SRT 或 WebVTT。命令会拒绝空字幕、非法或非正的时间区间、顺序错误和重叠。输入多个轨道时，完整且有序的 `(开始, 结束)` 时间列表必须完全一致，包括字幕条数。

```sh
uv run --no-sync subtitle check examples/sample.en.srt examples/sample.zh.srt
```

标准输出中每个轨道对应一行 JSON：

```json
{"file": "examples/sample.en.srt", "cues": 2, "layout": 0, "fast": 0, "brief": 0}
```

数值表示符合以下固定提示条件的字幕条数：

| 字段 | 计数条件 |
| --- | --- |
| `layout` | 超过两行、任一行超过 42 显示列，或显示时长超过 6,500 毫秒 |
| `fast` | 总文本宽度超过每秒 24 显示列 |
| `brief` | 显示时长不足 830 毫秒 |

全角汉字通常占两显示列。一条字幕可能同时计入多个类别。**这三个字段属于提示，不会让命令以非零状态退出**；时间轴非法或多轨时间不一致才会失败。脚本应等待最终退出码，前一个轨道输出正常后，后一个仍可能校验失败。

严格交付检查请在 Studio 的 **Quality check** 中选择交付规范。自定义规范和导出阻断属于浏览器功能，CLI 的 `check` 没有规范或严格模式参数。

### `languages`

```sh
uv run --no-sync subtitle languages
```

以制表符分隔输出语言代码和英文名称：

| 代码 | 语言 | 代码 | 语言 |
| --- | --- | --- | --- |
| `zh` | 中文 | `en` | 英语 |
| `ja` | 日语 | `ko` | 韩语 |
| `es` | 西班牙语 | `fr` | 法语 |
| `de` | 德语 | `it` | 意大利语 |
| `pt` | 葡萄牙语 | `ru` | 俄语 |

这些代码用于 `--source` 和 `--also`。中文语音识别结果和翻译生成的中文使用简体；已有中文源字幕保留提供的原文。识别与翻译质量取决于录音和模型；扩展到另一种语言前，请用真实素材验收。

### `studio`

```text
subtitle studio [--media PATH] [--en PATH --zh PATH]
                [--alignment PATH] [--title TEXT] [--port NUMBER]
```

| 选项 | 默认值 | 含义 |
| --- | --- | --- |
| `--media PATH` | 无 | 由本地服务加载、浏览器可播放的视频或音频 |
| `--en PATH` | 无 | 英文 UTF-8 SRT 或 VTT |
| `--zh PATH` | 无 | 中文 UTF-8 SRT 或 VTT |
| `--alignment PATH` | 无 | 同一媒体对应的本地 ASR `transcript.json`，用于单词时间 |
| `--title TEXT` | 编辑器默认值 | 项目标题 |
| `--port NUMBER` | `8765` | `1` 至 `65535` 的端口 |

`--en` 和 `--zh` 必须成对提供，或都不提供；提供的两轨时间必须完全一致。不提供时，在编辑器中使用 **Open files**。

```sh
uv run --no-sync subtitle studio \
  --media "videos/interview-preview.mp4" \
  --en output/interview/interview.en.srt \
  --zh output/interview/interview.zh.srt \
  --title "Interview — English / Chinese" --port 8765
```

打开 **http://127.0.0.1:8765**。服务绑定本机回环地址，请使用 `127.0.0.1` 及所选端口。保持终端运行，以 **Ctrl+C** 停止。需要可选中的原文单词时间时，追加 `--alignment output/interview/.state/asr/<job>/transcript.json`，把 `<job>` 换为实际缓存目录；该 transcript 必须与媒体、处理时长和时间零点对应。

由服务加载媒体后，可以使用 FFmpeg 波形和画面分析。MKV 或媒体编码无法在浏览器播放时，可制作保持同一时间轴的 H.264/AAC 预览：

```sh
ffmpeg -nostdin -i "videos/interview.mkv" \
  -c:v libx264 -crf 23 -preset fast -c:a aac \
  -movflags +faststart "videos/interview-preview.mp4"
```

在 Studio 中可编辑共享时间轴上的双语文本、拆分、预览合并、撤回与重做。选择 **Below video** 可将字幕放到画面外，使用 **Quality check** 逐项审校。**Export** 导出配套字幕 ZIP。便携项目副本保留字幕、术语表、规范、批注和审阅版本；媒体仍为独立文件。通过 **Open files → Open project copy** 重新打开项目 JSON。CLI 的 `translate` 不接受项目 JSON。

## 输出文件与断点续跑

英文媒体使用 `--name interview --format srt,vtt -o output/interview` 时生成成片目录与过程目录：

```text
output/interview/                 # 成片目录：只放视频与字幕，可直接交给播放器
  interview.mp4                   # 源视频硬链接（原文件保持原位；translate 无视频）
  interview.en.srt
  interview.zh.srt
  interview.en.vtt
  interview.zh.vtt
output/interview.process/         # 过程信息目录：JSON、状态与缓存
  interview.qa.json
  .state/
    lock
    audio/<key>.wav
    asr/<job>/transcript.json
    asr/<job>/0001.json
    translations/<batch>.json
```

`make` 创建的任务会在过程目录写入 `status.json`。文件夹运行的过程根目录还包含 `batch-status.json`，记录实时计数（`complete`、`failed`、`running`、`pending`、`interrupted`）、每个任务条目（`state`、`started`、`finished`、`seconds`、`cues`、`video`、`stage`、`value`、`total`、`unit`，失败时带 `error`，以及 `output` 成片目录与 `process` 过程目录路径）和失败信息；`batch-report.md` 是 Markdown 复核表。每个标题的 QA、源标记、`status.json` 与 `.state/` 位于过程目录的 `<相对路径>/<name>/` 下。`audio/<key>.wav` 是临时预取音频，在提取与 ASR 阶段复用，转写完成后删除；若中途中断则会保留，重跑时不必重新提取。

缓存内部布局属于实现细节，需要续跑时请保留整个目录。已有字幕翻译只有翻译缓存，没有 ASR transcript。西班牙语来源会额外生成 `interview.es.srt` 和 `.vtt`；每种 `--also` 语言都会生成全部请求格式的文件。纯文本同样使用 `<name>.<语言>.txt`。

`*.qa.json` 包含源语言、每轨条数、可获得的媒体时长，以及各轨 `layout`、`fast`、`brief` 提示对应的字幕序号，从 1 开始。它还记录原文拼写替换、已移除的无时间戳上下文回声词数量，以及 `untranslated`（单条字幕反复校验失败时保留的原文，重跑会重试）。这与 Studio 按交付规范生成的报告是两种报告。

识别结果进入切句阶段时，会先处理少数异常对齐：折叠到同一时间戳的重复词会按可用时长重新分配，超过两行宽度的单个词会拆成带时间的子词。混合语种文本可按宽字符换行；只有没有空格的超长词才使用字符级兜底，正常带空格的英文句子仍在词边界换行。若仍无法排出合法字幕，任务会报告具体时间位置。

相同命令、相同输出目录重新运行，会复用已完成的识别片段和翻译批次。完整识别结果的复用要求任务签名匹配，签名包括媒体绝对路径、文件大小和修改时间、源语言选项、模型与对齐器、上下文、音轨和处理时长。修改这些条件可能开始新的识别任务。新输出目录有独立缓存。翻译缓存则与实际字幕内容、上下文、目标语言、服务地址、模型和提示设置有关。文件夹批处理还会跳过源标记和时间码均已完成的配对，并重试 `status.json` 为 `failed` 或 `interrupted` 的任务；预取音频缓存按媒体身份、音轨和时长区分。

修改 `--format` 可以复用识别结果。修改 `--replace` 保留原始识别缓存，但可能改变字幕切分并重新翻译。修改服务地址或模型时，不会复用其他模型的译文。需要断点续跑或追溯单词时间时，请保留 `.state`。Hugging Face 模型权重通常另外保存在 `~/.cache/huggingface/hub`。

成功重跑会直接替换同名输出文件，不弹出确认。需要保留旧版本时，请使用新目录或新 `--name`。每个文件单独原子写入，但整组文件不是一次文件系统事务。生成的字幕路径写入标准输出，进度和错误写入标准错误。

`make`/`run`/`translate` 默认就按播放器与媒体库约定输出成片目录（`<stem>.<语言>.<格式>`，如 `interview.en.srt`、`interview.zh.srt`），同一目录的 `interview.mp4` 会自动加载两条字幕轨；`--process` 可把 JSON、状态和缓存放到别处，`--video-mode none` 可只交付字幕。

`deliver`（旧项目整理与移动源视频）每次运行都会在项目根目录（给出 `--process` 时为过程信息目录）写入 `delivery.json`，记录每个标题的视频来源、视频处理方式（`linked`、`symlinked`、`copied`、`moved`、`in place`、`not placed` 等）、交付的字幕文件、失败原因以及项目目录是否已移除。

## 提取内嵌字幕

视频已有文本字幕轨时，可以先用 FFmpeg 查看并提取，再翻译提取的文件：

```sh
mkdir -p output

ffprobe -v error -select_streams s \
  -show_entries stream=index,codec_name:stream_tags=language,title \
  -of json "videos/episode.mkv"

ffmpeg -nostdin -i "videos/episode.mkv" \
  -map 0:s:0 -c:s srt "output/episode.en.srt"

uv run --no-sync subtitle translate output/episode.en.srt \
  --source en -o output/episode-translated
```

提取前请确保输出目录已创建。`0:s:0` 表示第一条字幕轨，是从 0 开始的字幕轨序号，并非 ffprobe 显示的绝对 `stream.index`。应选中实际需要的语言。PGS、VobSub 等图片字幕需要在 CLI 外另行 OCR，本工具没有内嵌提取或 OCR 参数。

## 退出码与故障排查

| 退出码 | 含义 |
| --- | --- |
| `0` | 成功，包括带排版提示的 `check` |
| `1` | 输入、时间轴、模型、翻译、文件或子进程失败 |
| `2` | 命令用法错误，例如未知参数 |
| `130` | 处理任务被中断，已完成的缓存仍保留 |

Studio 的 Ctrl+C 属于正常服务关闭。将处理命令接入脚本时，应保留并检查退出码。

| 现象 | 处理方法 |
| --- | --- |
| 提示 “Configure [llm] base_url and model” | 配置 TOML 或环境变量；只做原文识别时使用 `run --original-only` |
| 提示 “Cannot lay out speech near Ns” | 升级到最新版本。旧版本在异常 ASR token 无法换行时会失败；当前排版会拆分超长 token 并重新分布折叠的时间戳。用同一输出目录重跑可复用已缓存的转写稿 |
| `--offline` 下找不到模型 | 指定完整本地模型目录，或在允许下载时先运行一次 |
| “Local ASR could not initialize” / “No Metal device” | 检查 GPU 访问权限与 MLX 运行环境；沙箱或无图形会话可能无法访问 Metal，重装权重不能解决 GPU 权限问题 |
| 翻译 HTTP 或连接错误 | 错误信息会给出请求地址、模型和配置来源（文件或环境变量覆盖）；据此核对地址、鉴权和网络，再用相同输出目录重跑 |
| 服务拒绝 JSON 或 thinking 参数 | 必要时设置 `json_mode = false`；仅在支持时设置 `qwen_thinking` |
| 翻译回复无法解析或单句过长 | 自动修正用中文引号作 JSON 字符串分隔符的回复，并将反复失败的批次拆小重试；拆分结果已缓存，用同一输出目录重跑即可复用 |
| 短片识别成错误语言 | 显式指定正确的 `--source` |
| 提示 “Could not detect the spoken language” | 所有分块都只返回文本而没有可用语言标签（纯音乐或混合语种素材常见）。用显式 `--source` 重跑；新版本对单个缺少语言标签的分块会在后续分块识别出语言后自动重试 |
| 音轨选择失败 | 用 `ffprobe` 检查，使用有效且从 0 开始的 `--audio-track` |
| 提示 “Another run is writing” | 等待正在运行的任务，或换输出目录；不要删除运行中的锁 |
| 文件夹中部分任务失败 | 查看 `<过程目录>/batch-status.json` 和失败任务的 `status.json`，修复原因后重跑同一命令；已完成任务会跳过，失败任务从缓存的转写稿与翻译批次续跑 |
| 成片目录里缺少视频 | 默认 `link` 在当前文件系统不可用时回退为符号链接；若源视频已被删除会报 `video source not found`，恢复源视频或改用 `--video-mode copy` |
| `deliver` 报 `video source not found` | 源视频被移动或删除；恢复位置后重跑，或用 `--video-mode none` 只交付字幕 |
| `deliver` 报 `Delivery path collision` | 两个标题映射到成片目录中的同一路径；调整 `--name` 或分批交付 |
| `deliver` 报 `Nothing to deliver` | 该目录已经是只有视频和字幕的成片目录，无需再整理 |
| 时间轴不一致或重叠校验失败 | 修复源时间轴，或重新选择正确配套的两份文件 |
| 过长字幕仍通过 `check` | 检查提示数量并审校对应条目，交付前使用 Studio 的规范检查 |
| 浏览器视频不显示 | 制作浏览器兼容的预览文件，通过 `--media` 加载 |
| 端口被占用 | 用其他 `--port` 启动，并打开对应 `127.0.0.1` 地址 |

可复用的 Agent 工作流见[仓库技能](../skills/subtitle-studio/SKILL.md)，长时间运行的监控与调参见[长时间批处理运维](operations.zh-CN.md)。浏览器编辑和交付流程见[英文 README](../README.md) 与[中文 README](../README.zh-CN.md)。
