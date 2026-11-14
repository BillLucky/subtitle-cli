# Subtitle CLI

从视频或音频生成两份可直接配对的中英字幕。中文音轨保留中文原稿并翻成英文，英文音轨保留英文原稿并翻成简体中文。默认导出 UTF-8 SRT，也支持 WebVTT 和纯文本。其他语言输入会同时输出原语种、中、英三轨。

## 在 Mac 上跑

Apple Silicon Mac，安装 FFmpeg 和 uv。仓库默认用 Python 3.12。

```sh
uv sync --locked --extra mlx
uv run --no-sync subtitle run "/path/to/video.mkv" -o output/episode
```

音频抽取和识别在本机进行。默认复用 Hugging Face 缓存中的 Qwen3-ASR-1.7B 和 Qwen3-ForcedAligner-0.6B。首次缺少模型时会下载，已有权重时可用 `--offline` 要求本地权重完成识别。翻译阶段将字幕文字和相邻字幕上下文发送给配置的 LLM。

```sh
# 先跑开头一分钟，视频时间码从 0 开始
uv run --no-sync subtitle run "/path/to/video.mkv" --duration 60 -o output/preview

# 指定原音语言，加入人名提示和已确认的拼写修正，并导出两种时间码格式
uv run --no-sync subtitle run "/path/to/video.mkv" --source en \
  --context "Chris Koerner, Ozempic" --replace "Chris Kerner=Chris Koerner" \
  --format srt,vtt -o output/episode

# 在已有字幕上翻译，保留已有时间轴
uv run --no-sync subtitle translate episode.en.srt --source en --name episode -o output/translation

# 转格式或检查两条字幕的时间码
uv run --no-sync subtitle convert episode.zh.srt episode.zh.vtt
uv run --no-sync subtitle check episode.en.srt episode.zh.srt
```

多音轨文件可用 `--audio-track 1` 选择第二条音轨。短音频自动语种判断可能出错，可以用 `--source` 指定。字幕翻译、转换和校验子命令可用 `uv sync --locked` 安装，无需 MLX 或模型。

## 配置翻译模型

默认读取 `~/.config/subtitle-cli/config.toml`。可用 `--config` 指定另一份文件，或用 `SUBTITLE_LLM_BASE_URL`、`SUBTITLE_LLM_MODEL`、`SUBTITLE_LLM_API_KEY` 覆盖。配置文件建议权限为 `0600`。

```toml
[llm]
base_url = "http://127.0.0.1:8000/v1"
model = "your-served-model-name"
# api_key = "..." # 也可以用 SUBTITLE_LLM_API_KEY 从环境传入
# qwen_thinking = false # Qwen / vLLM 可通过模板参数控制思考
# json_mode = true # 除非网关不接受 response_format
# workers = 2 # 并行翻译批次，默认 1，上限 4
```

项目通过兼容 `/chat/completions` 的接口翻译。使用 SSH 端口转发时，`base_url` 填本机转发端口加 `/v1`。只需在本机跑原语种字幕时，用 `run --original-only` 跳过 LLM。重新运行相同命令会复用输出目录内的 ASR 分块和已完成的翻译批次。改导出格式、重译和更正字幕用词都可以复用已有转写。

## 语言与导入

| 代码 | 语言 | 代码 | 语言 |
| --- | --- | --- | --- |
| zh | 简体中文 | fr | 法语 |
| en | 英语 | de | 德语 |
| ja | 日语 | it | 意大利语 |
| ko | 韩语 | pt | 葡萄牙语 |
| es | 西班牙语 | ru | 俄语 |

`--also ja --also fr` 可在中英轨之外增导日语和法语。输入的原语种始终保留。

导入 100LS 时，选视频，在学习语言栏放对应的 SRT，在母语栏放另一份。两份文件的每条字幕起止时间完全一致。100LS 自身的导入规则还会合并相邻的未完句。CLI 的 `check` 可用于检查原始轨道。需要给 iOS 播放的 MKV 可先按 100LS 支持的容器和编码转封装或转码。

## 字幕质量

- 转写保留原文和标点，按词级时间戳切字幕。先找句尾、停顿和连接词，长句按语义线索切开。中文使用词边界辅助切分。
- 原片时间码精确到毫秒，每条字幕最多两行，每行最多 42 个显示列。密集对白尽量使用可用的停顿延长显示时间。
- 译文带上下文分批生成，通过 cue ID 校验齐全后复用原文时间码。译文太长会重新请求，校验失败显示出错位置，可重复运行。
- 每次导出附 `*.qa.json`。其中 `fast` 标记显示超过 24 列/秒的 cue，`brief` 标记不足 830 毫秒的 cue。转写错误、说话人抢话、短音频语种判断和译文语气需要抽听复核。已有 SRT/VTT 的转换和翻译要求时间轴有序、无重叠。

## 产品参考

- Premiere 将语音识别、字幕排版和独立翻译轨串起来。CLI 同样保留源语轨和译轨，并把字幕编排从翻译中独立出来。[Premiere 字幕创建](https://helpx.adobe.com/ie/premiere/desktop/add-text-images/insert-captions/create-captions.html)、[Premiere 字幕翻译](https://helpx.adobe.com/ca/premiere/desktop/add-text-images/insert-captions/translate-captions.html)
- Subtitle Edit 和 Maestra 把文字、波形、时间轴和导出放在同一工作流。后续做成服务时，可沿用 CLI 的分块与质检结果，给用户一个按时间码试听、联读和修订的页面。[Subtitle Edit](https://github.com/SubtitleEdit/subtitleedit/blob/main/docs/overview.md)、[Maestra Studio](https://help.maestra.ai/studio/subtitle-editor)
- 断句与分行采用完整句优先、两行上限和保留语法单位的原则。口语识别仍需复核，尤其是多人重叠说话的素材。[Netflix 字幕模板指南](https://partnerhelp.netflixstudios.com/hc/en-us/articles/219375728-Timed-Text-Style-Guide-Subtitle-Templates)、[YouTube 自动字幕指南](https://support.google.com/youtube/answer/6373554?hl=en)

## 验证

```sh
uv run --no-sync python -m unittest discover -s tests -v
```

## 本地字幕工作台

```sh
uv run --no-sync subtitle studio
```

打开 [http://127.0.0.1:8765](http://127.0.0.1:8765)，用 **Open files** 选择两份时间码相同的中英文 SRT 或 VTT，按需附上视频或音频。也可以从命令行预载：

```sh
uv run --no-sync subtitle studio \
  --media "/path/to/video.mp4" \
  --en "/path/to/video.en.srt" --zh "/path/to/video.zh.srt" \
  --title "My video" --port 8765
```

点字幕或波形跳到对应时间，用 **Needs attention** 筛选阅读偏快、显示时间偏短或文字超长的条目。选中一条后可循环试听，同步改起止时间、拆句或合并下一句，也可以在一条语言轨内查找并替换术语。**Apply edit** 把修改保存在当前浏览器中，**Export** 可下载包含两份独立字幕的 ZIP。刷新时可恢复已应用的编辑，浏览器中临时选中的视频需要重新附上。命令行预载的素材可生成波形，浏览器选入的素材可直接播放和跳转。

浏览器预览建议用 H.264/AAC 的 MP4。MKV 或播放器无法解码的文件可以先生成兼容副本，保持原视频时间轴：

```sh
ffmpeg -i input.mkv -map 0:v:0 -map 0:a:0 \
  -vf 'scale=-2:480' -c:v libx264 -preset fast -crf 24 \
  -c:a aac -movflags +faststart preview.mp4
```

工作台只监听本机回环地址，浏览、校稿和导出均在本机运行。从视频生成新字幕仍用 `subtitle run`。已有字幕的编辑不需要 MLX 或翻译服务。预览、波形与时间轴借鉴 [Maestra](https://help.maestra.ai/studio/subtitle-editor) 和 [Subtitle Edit](https://github.com/SubtitleEdit/subtitleedit/blob/main/docs/overview.md)，术语替换借鉴 [Premiere 的字幕搜索](https://helpx.adobe.com/premiere/desktop/add-text-images/insert-captions/find-and-replace-text-in-transcription.html)，逐句时间码和键盘导航参考 [YouTube Studio](https://support.google.com/youtube/answer/2734795)。
