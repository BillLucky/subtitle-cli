# Subtitle Studio

[English](README.md) · [简体中文](README.zh-CN.md) · [版本发布](https://github.com/BillLucky/subtitle-cli/releases)

从音视频生成时间码一致的英语和简体中文字幕，再在本地浏览器里同步校对。CLI 也支持日语、韩语、西班牙语、法语、德语、意大利语、葡萄牙语和俄语。

[完整 CLI 手册](docs/cli.zh-CN.md) · [English CLI handbook](docs/cli.md) · [可运行样例](examples/README.md) · [本地技能安装](docs/skills.md)

在仓库执行 `uv sync --locked` 后，运行一次 `python3 scripts/install_global.py`，即可在任意目录使用 `subtitle video.mp4` 或 `subtitle /path/to/videos`。文件夹按顺序逐个处理，默认输出独立的中英 SRT。详细输入选择和产物目录见 [自动文件/文件夹工作流](docs/cli.zh-CN.md#自动处理单文件或文件夹)。

![字幕工作台的视频预览、音频波形与中英双语编辑区](docs/images/studio.png)

## 打开编辑器

安装 [uv](https://docs.astral.sh/uv/)，克隆仓库后运行：

```sh
git clone https://github.com/BillLucky/subtitle-cli.git
cd subtitle-cli
uv sync --locked
uv run --no-sync subtitle studio
```

打开 [127.0.0.1:8765](http://127.0.0.1:8765)，点 **Open files**，选择一对时间码相同的 UTF-8 SRT 或 WebVTT 字幕。也可以选择音视频边听边校。

命令行预载音视频时，工作台可用 FFmpeg 生成波形：

```sh
uv run --no-sync subtitle studio \
  --media video.mp4 --en video.en.srt --zh video.zh.srt \
  --title "我的视频"
```

可用 `--port 8766` 指定端口。浏览器预览可用 H.264/AAC MP4、WebM 或 MP3。如果浏览器无法播放原始 MKV，可以先生成预览副本：

```sh
ffmpeg -i input.mkv -map 0:v:0 -map 0:a:0 \
  -vf 'scale=-2:480' -c:v libx264 -preset fast -crf 24 \
  -c:a aac -movflags +faststart preview.mp4
```

## 校对和修复

- 点字幕即可跳播，也可循环试听。拖动时间轴上选中字幕的左右边缘，可同步调整两轨。将时间轴缩放到 5 秒可微调。
- **Split** 同步拆分两轨。**Merge…** 先预览当前句及时间轴上的下一句，确认后再合并。合并后的字幕若太长，仍可继续编辑或拆句。
- 在文本框外按 Cmd/Ctrl+Z，或点击 **Undo**，可撤销已应用的编辑。最近 40 步字幕修改和草稿保存在当前浏览器，刷新后可继续撤销。
- 旧版误合并后，选中合并后的字幕。如果首尾时间码仍对应原始轨道，点 **Restore source…** 可以按原文件恢复该段的分句、时间码和文字。
- 画面上的预览每种语言最多两行。可以选 **Below video** 把字幕放到画面下方，完整文字保留在列表和编辑框。
- **Needs attention** 筛选长行、显示太短或读得太快的字幕。**Glossary** 可为当前项目保存常用术语，预览命中项后应用。**Export** 导出一份包含两轨独立字幕的 ZIP。

[查看项目术语表截图](docs/images/glossary.png)。

刷新后会恢复已应用的字幕修改。通过浏览器选入的媒体需要重新附上。要在其他浏览器或设备使用校对稿，请先导出。

## 交付质检

打开 **Quality check**，按行数、行宽、阅读速度或时长筛查。点一条可跳到字幕，随后用 **Next issue** 或按 **N** 继续检查同类问题。**Save report** 导出含实测数值和问题位置的 JSON。

| 规格 | 中英每轨最多行数 | 英文 / 中文每行显示列 | 英文 / 中文每秒显示列 | 显示时长 |
| --- | --- | --- | --- | --- |
| Standard | 2 | 42 / 42 | 24 / 24 | 0.83–6.5 秒 |
| Studio | 2 | 42 / 32 | 20 / 18 | 1–6 秒 |

Standard 会拦截时间码无效及排版超限的字幕，阅读速度、时长单独提示。Studio 也把这些提示纳入导出条件。一个全角汉字通常占两列。向平台交件时以接收方提供的规格为准。

**Reflow** 调整当前字幕的换行。**Reflow layouts…** 可预览后一次重排全片能安全修复的字幕，保留词序和时间码。**Split** 给出双轨分句与共享切点建议，确认前可复听调整。合并时会检查结果是否放得下，所有调整均可撤销。

## 工作室交接

- 从质检或导出窗口打开 **Manage delivery profiles**，设置中英每轨行宽及阅读速度、时长上下限和最小间隔。命名保存后可在不同项目复用，也可用 JSON 交换。自定义规格有任何超限都会阻断导出。
- 在时间轴打开 **Timing tools**。以 `--media` 启动后，可分析视频的帧时间戳，逐帧移动和跳转到候选镜头切点。拖边缘时可选择吸附；也可从播放头设置 In 或 Out，再应用到中英两轨。按 `,` 或 `.` 逐帧移动，候选切点需对照画面和对白复核。
- 启动时加 `--alignment /path/to/transcript.json` 可显示对应音视频的 Local ASR 字词时间戳。通常可在导出目录的 `.state/asr/<job>/transcript.json` 找到。
- 编辑在 **Review** 提交版本并下载项目 JSON。队友通过 **Open files → Open project copy** 打开副本，挂载同一视频，用另一位审阅者的名字写逐句批注、退回或批准。项目文件携带字幕、术语表、选用规格、批注和版本历史。版本对比可检查两轨的文字和时间码。
- 签核要求版本已经送审、批注均解决且交付检查通过。修改文字、时间码、术语表或交付规格后，当前稿重新进入 Draft。审阅通过文件跨机器交接，姓名由操作者本地填写。给队友交接时可将媒体文件与项目 JSON 放在一起。

## 生成新字幕

全部命令与参数、批量处理、内嵌字幕提取和故障处理见 [CLI 手册](docs/cli.zh-CN.md)。可用 `uv run --no-sync subtitle --version` 查看当前安装版本。

Apple Silicon Mac 可用 MLX 完成本地语音识别。安装 FFmpeg 后运行：

```sh
uv sync --locked --extra mlx
uv run --no-sync subtitle run video.mkv --duration 60 -o output/preview
uv run --no-sync subtitle run video.mkv --format srt,vtt -o output/episode
```

模型使用 Qwen3-ASR-1.7B 和 Qwen3-ForcedAligner-0.6B。首次按需下载，之后复用 Hugging Face 缓存。可以用 `--offline` 要求使用已缓存模型，`--source en` 手动指定源语言，或用 `--audio-track 1` 选择第二条音轨。

CLI 默认输出中英双轨，源语言为其他语种时另保留原轨。可重复使用 `--also` 增加目标语言，`subtitle languages` 查看代码。只转写原始语言时用 `--original-only`。在同一输出目录重跑相同命令，可复用已完成的识别分块和翻译批次。

## 配置翻译

将配置写到 `~/.config/subtitle-cli/config.toml`，或用 `--config` 指向其他配置文件。

```toml
[llm]
base_url = "http://127.0.0.1:8000/v1"
model = "your-served-model-name"
# qwen_thinking = false
# json_mode = true
# workers = 2
```

接口需要密钥时，设置 `SUBTITLE_LLM_API_KEY`。也可以用 `SUBTITLE_LLM_BASE_URL` 和 `SUBTITLE_LLM_MODEL` 覆盖地址和模型。翻译会将原文和相邻字幕发到你配置的 Chat Completions 服务。本地浏览器的编辑和导出无需翻译服务。

```sh
uv run --no-sync subtitle translate episode.en.srt --source en -o output/translation
uv run --no-sync subtitle convert episode.zh.srt episode.zh.vtt
uv run --no-sync subtitle check episode.en.srt episode.zh.srt
```

导入 100LS 时，将两份 SRT 分别放入学习语言和母语的轨道。自动识别和译文仍适合人工复听。CLI 会把阅读速度和行长等问题写进 `*.qa.json`。

## 使用本地技能

仓库附带 [`subtitle-studio` 技能](skills/subtitle-studio/SKILL.md)，按 [安装指南](docs/skills.md) 链接到本机 Codex 技能目录即可复用。它会根据输入选择已有字幕翻译、文字字幕提取或本地音轨识别，再检查中英两轨。配套调用脚本可以在仓库外运行，选中的媒体无需搬进项目。

示例：“用 `$subtitle-studio` 处理我选中的这些视频。优先保留可用的原始字幕，翻译后输出独立的中英 SRT，列出需要复核的句子。”

## 许可证

本项目依据 [Apache License 2.0](LICENSE) 授权。你可以按许可证条款使用、修改和分发本项目，包括商业用途，但需保留版权和许可证声明。

[协作指南和问题标签](CONTRIBUTING.md)
