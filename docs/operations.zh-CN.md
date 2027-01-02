# 长时间批处理运维 —— 监控、调参与实战经验

本文总结了真实 28 个视频文件夹批处理（总素材 19.4 小时，单个从 14 分钟到 2 小时不等）中
沉淀的运维方法、调参依据与踩过的坑。可与 [中文 CLI 手册](cli.zh-CN.md) 和
[架构与技术说明](architecture.zh-CN.md) 配合阅读。

## 安全地启动一个长批次

```sh
# 先看计划，并在长时间离开前确认端点可用。
cd "/path/to/videos"
subtitle . --offline --config /path/to/config.toml

# 后台运行、防止机器休眠（macOS），同时把输出写入日志。
caffeinate -i nice -n 10 subtitle "/path/to/videos" \
  --config /path/to/config.toml --offline \
  > /path/to/batch.log 2>&1 &
```

`subtitle INPUT` 等价于 `subtitle make INPUT`，单个文件和文件夹都支持。输出到输入文件夹旁的
`<输入文件夹名>.subtitles`（成片目录：视频硬链接 + 同名英中字幕）；JSON、状态与缓存放在旁边的
`<输入文件夹名>.subtitles.process`（过程目录）。`-o` 与 `--process` 可分别指定成片目录与过程目录。
下文的 `batch-status.json`、`status.json`、`batch-report.md` 与 `.state/` 均位于过程目录。

离开前确认三件事：

1. 日志开头出现 `Batch plan: N jobs, C complete, P to process` 以及 `Output: <成片目录>` 与 `Process: <过程目录>`。
2. 第一个任务启动后，`batch-status.json` 已经存在且是合法 JSON。
3. 已经用 60 秒预览（`subtitle run ... --duration 60`）确认过端点、模型和译文风格。

## 低干扰观察进度

以下操作全部只读，开销很小。

```sh
tail -n 20 /path/to/batch.log

python3 - <<'EOF'
import json
s = json.load(open("/path/to/output.process/batch-status.json"))
print(s["updated"], f'{s["complete"]}/{s["total"]} complete',
      s["failed"], "failed", s["running"], "running", s["pending"], "pending")
for job in s["jobs"]:
    if job["state"] not in ("complete", "pending"):
        print(job["index"], job["state"], job["name"], job.get("error", ""))
EOF

cat "/path/to/output.process/<任务名>/status.json"
```

- `batch-status.json` 在计划生成、任务开始、完成、失败、中断以及批次结束时都会原子重写一次。
  进程即使被强杀，留下的快照仍准确反映已完成情况。
- 每个任务条目带有 `state`、`started`、`finished`、`seconds`、`cues`（已知时），运行中附带
  `stage`/`value`/`total`/`unit`，失败或中断时附带 `error`。任务目录内的 `status.json` 记录同一任务的这些字段。
- 批次结束（或中断）时写入 `<process>/batch-report.md`：每个任务一行，含耗时、条数、各轨 `fast`/`brief` 数量、未翻译条目与错误。
- 每行日志都以本地时间 `[HH:MM:SS]` 开头，每完成一个任务多一行 `[i/N] Complete: <文件> (547 cues, 16m48s)`。可以用最近几个
  任务的耗时估算剩余时间；翻译耗时随字幕条数变化，所以一部很长但说话稀疏的视频会远快于
  它的时长。

## 资源与并发调参

| 开关 | 位置 | 默认值 | 调整时机 |
| --- | --- | --- | --- |
| 预取进程数 | `--extract-workers 0..8` | `max(2, min(4, CPU 核数 // 4))` | CPU 和磁盘有余量时可调高；用电池或共享机器时设为 `0` |
| 翻译并发 | `[llm] workers`（1..4） | `1` | 与服务端匹配：本地 `mlx_lm.server` 用 `--decode-concurrency 4` 启动时，48 GB 统一内存下 `workers = 4` 稳定 |
| 离线 ASR 权重 | `--offline` | 关闭 | 可复现的批次建议始终开启；首次先联网下载模型 |
| 重做已完成配对 | `--force` | 关闭 | 仅在更换模型、配置或模板后使用，否则续跑会跳过已完成配对 |

来自实战的建议：

- 音频预取是 CPU/磁盘工作，可以安全并行。ASR（MLX Metal）与本地 LLM 共用统一内存，所以识别
  和翻译始终放在单个串行任务通道里。不要让两个 `subtitle` 批次写同一个输出目录。
- 在 9B 本地模型上把 `[llm] workers` 从 2 提到 4，翻译吞吐接近翻倍（约 47 → 90 条/分钟），
  swap 最高约 3 GB（4 GB 交换文件内），没有请求报错。若端点排队或超时就把值调回去；
  `workers` 超过服务端的 decode 并发只会增加延迟。
- 批次可能需要续跑时不要删除 `.state/` 下任何内容，它保存 ASR 分块、翻译批次、预取音频和输出锁。

## 三个状态文件各管什么

| 文件 | 写入时机 | 用途 |
| --- | --- | --- |
| `<过程目录>/batch-status.json` | 计划生成后与每次任务状态变化后 | 实时总览、失败列表、退出码上下文 |
| `<过程目录>/<任务>/status.json` | 任务开始、完成、失败或中断时 | 决定下次运行时重试哪些任务 |
| `<过程目录>/<任务>/<name>.qa.json` | 任务成功后 | 复核排版、语速、时长等提示 |

续跑规则（同一命令、同一输出目录）：

- 已完成配对会校验源标记并确认两轨时间码一致后跳过。
- `failed`、`running`（崩溃或强杀遗留）、`interrupted` 的任务会被重试。已写入的 ASR 分块和
  已获取的翻译批次会被复用；识别完成后重跑会直接跳过识别。
- `pending` 任务轮到时正常执行。中断时保留的预取音频会被复用，不重复提取。
- 退出码：`0` 全部完成，`1` 至少一个失败或配置错误，`130` 被 Ctrl+C 或 SIGINT 中断。
  只有退出码 `0` 才能证明整个文件夹都处理完了。

## 实战经验教训

### 1. 含义模糊的 HTTP 403 掩盖了端点配置问题

批次在翻译中途报 `LLM HTTP 403; check the configured endpoint, model and key`。默认配置指向
某个远端网关，其权限或隧道时好时坏，而本地 8001 端口的 `mlx_lm.server` 是健康的。环境变量
与配置文件会静默叠加，导致实际生效的端点不直观。

从 0.5.2 起，这类错误会带上完整请求 URL、模型和配置来源，例如：

```text
LLM HTTP 403 from http://127.0.0.1:8001/v1/chat/completions (model mlx-community/Qwen3.5-9B-MLX-4bit, config /home/me/.config/subtitle-cli/config.toml); check the configured endpoint, model and key
```

运维原则：长批次尽量用 `--config` 显式指定配置；跑前先确认端点可用
（`curl <base_url>/models` 或 60 秒预览）；记住 `SUBTITLE_LLM_*` 环境变量会覆盖文件配置。

### 2. Qwen3-ASR 偶尔在首个分块漏掉语言标签

有 4 个视频都报同一个错误：`Unsupported detected language: . Use --source to override.`。
模型对首个 95 秒分块返回了完整文本，却缺少 `<|lang:…|>` 标记；同一文件后面的分块能正常
返回 English。旧代码遇到空语言立刻终止整个任务，且不缓存该分块，因此每次重跑都在同一处失败。

从 0.5.1 起，这类分块先挂起，等后续分块识别出语言后强制该语言重跑、对齐并缓存；只有所有
分块都得不到受支持语言时才停止，并提示用 `--source CODE`。

运维原则：单个任务反复在 ASR 第 1 块报语言为空，就是这个问题 —— 升级或指定 `--source` 后
重跑即可，已完成分块和预取音频会复用。

### 3. “批次结束了吗”必须在运行中就能看出来

早期版本只在进程退出时写 `batch-status.json`，所以续跑期间看到的是几小时前的旧快照
（明明已完成 25 个，文件里还是 12 complete / 4 failed），一眼看去很像卡死。0.5.2 改为每次
状态变化都刷新，并记录时间戳、单任务秒数和字幕条数；日志也会打印每个任务的完成行。

运维原则：看 `batch-status.json` 时要同时看它的 `updated` 字段和 `running` 数量；对非
complete 的任务再看各自目录里的 `status.json`。

### 4. 进程崩溃与重启需要外部守护

单个任务失败由 CLI 内部隔离，但进程被杀、崩溃或机器重启会带走整个批次。实战中用了一个外部
守护脚本轮询 `batch-status.json`：只要 CLI 已不在运行且 `complete < total`，就用同一命令从
缓存续跑（限制尝试次数，连续两轮无进展即停），并在 8001 端口无响应时尝试重启本地 LLM 服务。
修复 4 个失败任务后，该守护自动续跑了剩余 16 个视频（11.3 小时素材），用时 5 小时 40 分钟，
约 2 倍实时，全部完成后自行退出。

运维原则：无人值守时用一个小型守护循环包住 CLI，检查退出码与 `batch-status.json`，并让
机器保持唤醒（macOS 用 `caffeinate`）。CLI 本身保持单次执行、行为确定；守护是运维层，
不是藏在代码里的隐式重试。

### 5. 音频预取失败绝不能致命

预取运行在后台线程，提取失败（缺少编码、文件读不了）只会打印 `Audio prefetch skipped: …`，
主通道在任务真正开始时会重新提取，并把真实错误写入 `status.json`。反过来，当
`--extract-workers 0` 或音频/转写缓存已存在时，预取会被直接跳过，不影响结果。

### 6. 基于实测数据的容量估算

在 48 GB Apple Silicon 笔记本、本地 ASR 加 4-bit 9B 翻译模型下：

- 识别速度约为 3 倍实时（95 秒分块耗时 20–35 秒）。
- 端到端文件夹吞吐稳定在约 2 倍实时。
- 最长的 4 个任务（63–122 分钟）占据了主要壁钟时间；20 分钟左右的短视频每个 5–10 分钟完成。
- swap 峰值约 3 GB；无论翻译并发 2 还是 4，都没有任务因内存或超时失败。

类似配置可按「素材小时数 ÷ 2」估算总耗时，再为首个任务（加载模型）和密集语速（字幕条数多、
翻译更久）留出余量。

## 无人值守批次的起飞前清单

- [ ] 已用目标端点与配置跑通 60 秒预览。
- [ ] 选定输出的过程目录下已经出现 `batch-status.json`。
- [ ] 磁盘空间足够容纳字幕产物和 `.state` 缓存；输出目录在输入文件夹之外。
- [ ] 机器保持唤醒，日志已重定向到文件。
- [ ] 已记下续跑命令：同一条 `subtitle ...` 命令 + 相同输出目录。
- [ ] 如使用外部守护，清楚其日志位置。
