# bili-text

获取 Bilibili 视频文本的小工具：给它一个视频链接，输出 **TXT**（可读的纯文本）和/或 **SRT**（带时间轴字幕）。

- 优先走 B 站官方字幕（UP 主上传的 CC 字幕 / 平台 AI 字幕）——快、准、不占 CPU；
- 没有字幕时自动回退到 **whisper.cpp** 本地语音识别；
- Cookie、模型、输出格式、文件名、字幕语言等全部通过 `config.toml` 配置；
- 不读取、不修改系统里的 yt-dlp / whisper.cpp 全局配置。

## 工作原理

```
URL ──► yt-dlp 解析元数据 ──► 有可用字幕？ ──是──► 下载 SRT ──► 清洗/繁转简 ──► TXT + SRT
                                   │
                                   否（或 --mode whisper）
                                   ▼
                     yt-dlp 下载音频 ──► ffmpeg 转 16k 单声道 WAV
                                   ──► whisper-cli 识别 ──► 清洗 SRT ──► TXT + SRT
```

字幕接口要求登录：工具会从浏览器配置里读取已登录的 B 站 Cookie（只交给 yt-dlp 访问 B 站，不会上传到别处）。

## 依赖

| 依赖 | 用途 | 安装 |
| --- | --- | --- |
| [uv](https://docs.astral.sh/uv/) | Python 环境与依赖管理 | `pacman -S uv` 或 `paru -S uv` |
| Python ≥ 3.11 | 运行 | `pacman -S python` |
| yt-dlp | 解析/下载（由 uv 自动装进项目 `.venv`） | 无需手动安装 |
| ffmpeg | 音频转 WAV、字幕/视频合并 | `pacman -S ffmpeg` |
| whisper.cpp | 无字幕时的语音识别（`whisper-cli`） | `pacman -S whisper.cpp` 或自行编译 |
| opencc（可选） | whisper 结果繁转简 | `pacman -S opencc`；未安装时自动跳过 |
| Firefox/Chromium | 自动读取已登录的 B 站 Cookie（可选） | 系统已装 |

> 下文以 Arch Linux 为例；其他发行版的包名和工具路径可能不同，按需调整即可。

## 快速开始

```bash
cd bili-text
uv sync                      # 首次：创建 .venv 并安装 yt-dlp
./bili-text BV1GJ411x7h7     # 等价于 uv run bili-text BV1GJ411x7h7
```

首次运行前建议检查 Cookie：

```bash
./bili-text cookies
```

输出默认写到 `bili-text/output/`。例如：

```
output/
├── BV1GJ411x7h7.txt
└── BV1GJ411x7h7.srt
```

TXT 开头带标题、UP 主、链接、时长、来源，正文按自然段合并，并标了起始时间：

```text
# 【标题】

- UP 主：……
- 链接：https://www.bilibili.com/video/BV……
- 时长：3:32（212 秒）
- 来源：B站字幕（zh-Hans）
- 生成：bili-text 0.1.0，YYYY-MM-DD HH:MM

---

[0:18] 第一段文字……
```

## 加入 PATH（可选）

希望在任意目录直接输入 `bili-text` 时，可把项目目录加入当前用户的 PATH：

```bash
./scripts/add-to-path.sh        # 写入 ~/.bashrc 的受管区块，可重复执行
source ~/.bashrc                # 当前终端生效；新终端会自动生效
./scripts/remove-from-path.sh   # 移除该区块
```

脚本只修改 `~/.bashrc`，不需要 root。默认加入项目根目录；需要改其他 shell 启动文件时可用 `BILI_TEXT_RC_FILE=/path/to/rc` 指定。脚本不会改变当前已打开终端的 PATH，移除后新开终端生效。

## 常用命令

```bash
# 只看看视频信息、有哪些字幕，不下载
./bili-text --info "https://www.bilibili.com/video/BV1GJ411x7h7"

# 只用字幕（没有字幕就报错），只要 SRT
./bili-text --mode subtitle --format srt "https://www.bilibili.com/video/BV1GJ411x7h7"

# 强制语音识别，指定模型
./bili-text --mode whisper --model large-v3-turbo "BV1GJ411x7h7"

# 处理多 P 视频的指定分 P / 全部分 P
./bili-text --part 2 "https://www.bilibili.com/video/BV1xx411c7mD"
./bili-text --all-parts "https://www.bilibili.com/video/BV1xx411c7mD"

# 同时下载视频原文件、保留音频
./bili-text --download-video --keep-audio "BV1GJ411x7h7"

# 输出到指定目录，文件名用标题+UP主+日期
./bili-text --output-dir ~/Videos/notes --filename "{date} {title} - {uploader}" "BV1GJ411x7h7"

# 模型管理
./bili-text models                 # 列出内置模型与大小
./bili-text models --download large-v3-turbo
./bili-text models --download large-v3-turbo-q5_0,tiny

# 查看实际生效的配置（含默认值）
./bili-text config
```

完整参数：`./bili-text run --help`。

命令行参数优先级高于 `config.toml`，例如 `--mode`、`--model`、`--format`、`--output-dir`、`--cookies` 等。

## 配置

默认配置文件是项目根目录的 [`config.toml`](config.toml)，每项都有注释。查找顺序（只使用第一个找到的文件）：

1. `--config <路径>`
2. 环境变量 `BILI_TEXT_CONFIG`
3. 当前目录的 `config.local.toml`（个人覆盖，已被 `.gitignore` 忽略）
4. 当前目录的 `config.toml`
5. `~/.config/bili-text/config.toml`
6. 都没有 → 使用内置默认值

`config.local.toml` 不会与 `config.toml` 合并：找到它时不会读取 `config.toml`，其中没写的配置项使用内置默认值。入口脚本会在项目目录内启动，因此从任意目录执行 `bili-text` 时，第 3、4 项指项目根目录下的文件。

配置中的相对路径都相对于**配置文件所在目录**解析，因此换目录运行也不会把输出写到奇怪的地方。

### 主要配置项

| 配置项 | 默认值 | 说明 |
| --- | --- | --- |
| `[general] mode` | `auto` | `auto` 字幕优先、失败转识别；`subtitle` 仅字幕；`whisper` 强制识别 |
| `[general] output_dir` | `output` | 输出目录 |
| `[general] formats` | `["txt", "srt"]` | 输出格式组合 |
| `[general] filename` | `{bvid}` | 可用 `{title}` `{bvid}` `{aid}` `{uploader}` `{date}` `{part}` `{part_title}` |
| `[general] overwrite` | `false` | 同名文件追加 `(2)` 还是覆盖 |
| `[subtitle] languages` | 简体优先 | 字幕语言优先级 |
| `[whisper] model` | `large-v3-turbo` | 模型名（放 `models/ggml-<名字>.bin`）或 `.bin` 完整路径 |
| `[whisper] language` | `zh` | `zh` / `en` / `auto` |
| `[whisper] convert_t2s` | `true` | 需要 opencc，缺失时自动跳过 |
| `[cookies] mode` | `auto` | `auto` / `browser` / `file` / `none` |
| `[download] keep_audio` | `false` | 音频复制到输出目录 |
| `[download] save_video` | `false` | 同时保存视频 |

## Cookie 配置

B 站字幕接口在未登录时只返回弹幕，CC/AI 字幕列表为空。三种带 Cookie 的方式任选，也可以完全不用 Cookie：

### 1. 自动探测浏览器（默认，推荐）

```toml
[cookies]
mode = "auto"
```

工具会依次查找：

- `~/.config/mozilla/firefox/*/cookies.sqlite`（Arch/Firefox 默认位置）
- `~/.mozilla/firefox/*/cookies.sqlite`
- `~/snap/firefox/common/.mozilla/firefox/*/cookies.sqlite`
- Chromium 系的 `~/.config/chromium/Default/Cookies` 等

优先选择含 B 站 `SESSDATA` 的配置；Firefox 正在运行时也能安全读取（只读、不改浏览器数据库）。

### 2. 指定浏览器 / 配置目录

```toml
[cookies]
mode = "browser"
browser = "firefox"
# 留空自动探测；也可写：
# profile = "/home/you/.config/mozilla/firefox/xxxxxxxx.default-release"
```

Chromium 系可写 `browser = "chromium"`，`profile = "Default"`。

### 3. cookies.txt 文件

```toml
[cookies]
mode = "file"
file = "cookies.txt"      # 相对配置文件目录，也支持绝对路径
```

用浏览器扩展（如 “Get cookies.txt LOCALLY”）导出 **Netscape 格式** 的 `cookies.txt`，至少包含 `bilibili.com` 的 `SESSDATA`。

- 文件只读也没关系：工具会复制一份到临时目录再交给 yt-dlp，避免退出时回写失败。
- 检查是否可用：`./bili-text cookies`（未检测到登录会返回退出码 1）。

### 4. 不使用 Cookie

```toml
[cookies]
mode = "none"
```

能解析视频，但字幕通常拿不到；`auto` 模式会自动转 whisper 识别。

## whisper.cpp 与模型

### 检查环境

```bash
whisper-cli --help | head
ffmpeg -version | head -1
```

若 `whisper-cli` 不在 PATH，在配置里写绝对路径：

```toml
[whisper]
binary = "/usr/bin/whisper-cli"
```

### 下载模型

工具内置了常用模型名与下载地址（默认先走 `hf-mirror.com`，失败再试 `huggingface.co`）：

```bash
./bili-text models
./bili-text models --download large-v3-turbo
```

模型默认放在项目下的 `models/`（已被 `.gitignore` 忽略），文件名规则 `ggml-<模型名>.bin`，即：

```
bili-text/models/ggml-large-v3-turbo.bin
```

也可以手动下载后放到该目录（或任意位置，在 `[whisper] model` 写完整路径）：

```bash
# 直连或镜像二选一
curl -L -o models/ggml-large-v3-turbo.bin \
  https://hf-mirror.com/ggerganov/whisper.cpp/resolve/main/ggml-large-v3-turbo.bin
```

> HuggingFace 原站在部分网络环境下会超时；镜像通常可用。模型不放进 git 仓库。

### 推荐模型（中文为主）

| 模型 | 文件大小 | 适用场景 |
| --- | --- | --- |
| `large-v3-turbo` | ~1.5 GiB | **默认推荐**。中文口播、课程、访谈、播客；质量接近 large-v3，速度快数倍 |
| `large-v3-turbo-q5_0` | ~547 MiB | 低配 CPU / 内存紧张，质量略降，速度快 |
| `large-v3-turbo-q8_0` | ~834 MiB | 量化与原版之间的折中 |
| `large-v3` | ~2.9 GiB | 追求最高质量、有 GPU 或愿意等 |
| `small` | ~465 MiB | 快速草稿、短音频 |
| `tiny` / `base` | 74 / 141 MiB | 只用来验证流程，中文准确率低，不建议正式使用 |

选择建议：

- **中文视频/播客**：`large-v3-turbo`；CPU 较弱用 `large-v3-turbo-q5_0`。
- **英文/多语内容**：`large-v3-turbo`，并把 `[whisper] language` 设为 `en` 或 `auto`。
- **纯音乐、歌曲、强 BGM**：任何 whisper 模型效果都差，优先找现成字幕/歌词，不建议用本工具识别。
- **只要字幕、不在乎 CPU**：直接用默认 `auto`，有字幕时根本不会加载模型。

### 性能与 GPU

- 实际耗时取决于模型大小、CPU/GPU、线程数与音频长度；建议先用短视频试跑。有字幕时不会加载模型，通常几秒完成。
- 部分发行版的 whisper.cpp 包可能带 OpenCL/Vulkan 后端。若 GPU 驱动异常导致报错，在配置里加：

```toml
[whisper]
extra_args = ["-ng"]        # 禁用 GPU，强制 CPU
```

或临时：`./bili-text --mode whisper --extra-arg=-ng URL`。

- 使用 NVIDIA GPU 需要自行编译 CUDA 版 whisper.cpp，并把 `[whisper] binary` 指向它。

## 输出说明

- **SRT**：清洗后的标准字幕（去掉 `<i>` 等标签、HTML 实体、零宽字符），按时间轴编号。
- **TXT**：元数据头 + 合并后的自然段，每段前缀 `[mm:ss]`。字幕行通常没有标点，合并时中文相邻行会补 `，`，英文/混合内容补空格；原始标点在 SRT 中保持不变。
- 文件名会过滤 `/ \ : * ? " < > |` 等非法字符。
- 默认不覆盖：已存在同名文件时生成 `标题 (2).txt`。

## 常见问题

**提示 “Subtitles are only available when logged in” / 字幕列表为空**

在 Firefox 登录 bilibili.com 后运行 `./bili-text cookies` 检查；或改用 cookies.txt。部分视频 UP 主关闭了字幕、AI 字幕尚未生成，也会导致无字幕。

**视频提示地区限制 / 大会员专享**

登录 Cookie 只能解决登录问题；地区限制、付费内容仍可能失败。错误信息会原样显示 yt-dlp 的原因。

**为什么不用系统的 yt-dlp 配置？**

系统里可能存在 `~/.config/yt-dlp/config`（例如固定 `-x`、固定输出目录、固定 cookies 路径）。本工具通过 Python API 调用 yt-dlp，不读取该文件，避免参数互相干扰。

**uv 报 “Read-only file system” 或无法创建缓存**

如果 `~/.cache/uv` 不可写，项目入口脚本会自动回退到项目内 `.uv-cache/`；也可手动：

```bash
UV_CACHE_DIR=.uv-cache uv run bili-text URL
```

**需要保留中间文件**

本工具下载的音频、WAV 都在临时目录，用完即删，不影响结果。需要保留中间文件或排查问题时，可用 `--verbose` 或 `--work-dir ./.cache`。

**opencc 未安装**

`convert_t2s = true` 时会尝试 `import opencc`，失败则原样输出，不会报错。需要繁转简请 `pacman -S opencc`。

**想处理合集/多 P**

`--all-parts` 会逐个处理；单个分 P 失败不会中断其余分 P，最终退出码为 1。也可用 `--part N` 只处理一个。

## 目录结构

```
bili-text/
├── bili-text              # 入口脚本（uv run 包装）
├── config.toml            # 默认配置（带注释）
├── config.local.toml      # 可选个人覆盖配置（git 忽略）
├── scripts/
│   ├── add-to-path.sh     # 加入 PATH
│   └── remove-from-path.sh
├── pyproject.toml
├── src/bili_text/
│   ├── cli.py             # 命令行
│   ├── config.py          # TOML 配置
│   ├── cookies.py         # 浏览器/cookies.txt
│   ├── downloader.py      # yt-dlp 封装
│   ├── subtitles.py       # SRT 解析、清洗、分段
│   ├── whisper.py         # ffmpeg + whisper-cli
│   ├── writers.py         # TXT/SRT 输出
│   └── models.py          # 模型列表/下载
├── tests/                 # pytest
├── models/                # 模型（git 忽略）
└── output/                # 默认输出（git 忽略）
```

## 开发

```bash
uv sync
uv run pytest
```

## 已知限制

- B 站字幕接口属于非公开接口，平台调整后可能需要更新 yt-dlp。
- 无字幕视频依赖本地算力；长视频（>1 小时）在 CPU 上会较慢。
- 音乐/歌曲识别质量差，这不是模型调参能解决的。
- 纯音乐或长时间无语音时，whisper 可能输出重复的“幻觉”句（例如反复出现同一句字幕）。这类视频应优先使用 B 站字幕，或改用 `--mode subtitle` 检查是否有字幕。
- 请仅下载/转录你有权访问和使用的内容，遵守 B 站用户协议与版权规定。

## 参考

- [yt-dlp](https://github.com/yt-dlp/yt-dlp)
- [whisper.cpp](https://github.com/ggerganov/whisper.cpp)
- [bili-transcriber](https://github.com/Asaceoo/bili-transcriber)、[bilibili-auto-transcript](https://github.com/54Lynnn/bilibili-auto-transcript) 提供了字幕降级与 SRT 写作思路。
