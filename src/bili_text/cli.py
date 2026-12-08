"""命令行入口：run / models / cookies / config。"""

from __future__ import annotations

import argparse
import re
import shutil
import sys
import tempfile
from pathlib import Path
from typing import Any

from . import __version__
from .config import Config, ConfigError, format_config, load_config, print_config_source
from .cookies import CookieSource, resolve_cookies
from .downloader import Downloader, part_url
from .errors import BiliTextError
from .models import download as download_model
from .models import list_models
from .subtitles import Cue, parse_srt_file
from .whisper import WhisperRunner
from .writers import video_title, video_uploader, write_outputs

COMMANDS = {"run", "models", "cookies", "config"}


# ---- 参数 ---------------------------------------------------------------
def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="bili-text",
        description="获取 Bilibili 视频文本：优先 CC/AI 字幕，无字幕时用 whisper.cpp 识别；输出 TXT / SRT。",
    )
    parser.add_argument("--version", action="version", version=f"bili-text {__version__}")
    sub = parser.add_subparsers(dest="command")

    run = sub.add_parser("run", help="处理一个视频链接（默认命令）")
    run.add_argument("url", nargs="?", help="视频链接，或 BV 号，如 BV1GJ411x7h7")
    run.add_argument("--config", help="配置文件路径（默认 ./config.toml）")
    run.add_argument("--mode", choices=["auto", "subtitle", "whisper"],
                     help="auto=字幕优先，失败转 whisper（默认）；subtitle=仅字幕；whisper=强制识别")
    run.add_argument("--format", action="append", metavar="txt,srt",
                     help="输出格式，可逗号分隔或重复指定（默认按配置 txt,srt）")
    run.add_argument("--output-dir", help="输出目录（默认按配置 output）")
    run.add_argument("--filename", help="文件名模板，如 '{title} [{bvid}]'")
    run.add_argument("--overwrite", action="store_true", default=None, help="覆盖同名输出")
    run.add_argument("--subtitle-lang", help="指定字幕语言，如 zh-CN / zh-Hans")
    run.add_argument("--model", help="whisper 模型名或 .bin 路径（如 large-v3-turbo）")
    run.add_argument("--whisper-binary", help="whisper.cpp 可执行文件路径")
    run.add_argument("--models-dir", help="模型目录")
    run.add_argument("--cookies", choices=["auto", "browser", "file", "none"],
                     help="Cookie 来源模式")
    run.add_argument("--cookies-file", help="Netscape 格式 cookies.txt 路径")
    run.add_argument("--cookies-browser",
                     help="浏览器，如 firefox、firefox:/path/to/profile、chromium")
    run.add_argument("--part", type=int, help="只处理第 N 个分P")
    run.add_argument("--all-parts", action="store_true", help="处理合集/分P的全部视频")
    run.add_argument("--info", action="store_true", help="只打印视频信息与可用字幕，不下载")
    run.add_argument("--keep-audio", action="store_true", default=None, help="保留音频到输出目录")
    run.add_argument("--download-video", action="store_true", default=None, help="同时下载视频")
    run.add_argument("--no-simplify", action="store_true", help="不做繁转简（whisper 结果）")
    run.add_argument("--threads", type=int, help="whisper.cpp 线程数，0=自动")
    run.add_argument("--extra-arg", action="append", metavar="ARG",
                     help="追加给 whisper-cli 的参数，可重复（如 --no-gpu）")
    run.add_argument("--work-dir", help="临时工作目录（保留中间文件，便于排查）")
    run.add_argument("--verbose", "-v", action="store_true", help="输出更多信息并保留工作目录")

    models = sub.add_parser("models", help="列出或下载 whisper.cpp 模型")
    models.add_argument("--config", help="配置文件路径")
    models.add_argument("--download", metavar="NAME", help="下载模型（逗号分隔可多个，如 large-v3-turbo）")
    models.add_argument("--force", action="store_true", help="已存在也重新下载")
    models.add_argument("--list", action="store_true", help="列出内置模型（默认行为）")

    cookies = sub.add_parser("cookies", help="检查 Cookie 来源与 B 站登录状态")
    cookies.add_argument("--config", help="配置文件路径")

    conf = sub.add_parser("config", help="打印实际生效的配置")
    conf.add_argument("--config", help="配置文件路径")
    return parser


def _apply_overrides(cfg: Config, args: argparse.Namespace) -> None:
    g = cfg.general
    if args.mode:
        g.mode = args.mode
    if args.format:
        formats = [x.strip().lower().lstrip(".") for item in args.format for x in item.split(",") if x.strip()]
        bad = [f for f in formats if f not in {"txt", "srt"}]
        if bad or not formats:
            raise ConfigError(f"--format 只支持 txt、srt：{args.format}")
        g.formats = formats
    if args.output_dir:
        g.output_dir = args.output_dir
    if args.filename:
        g.filename = args.filename
    if args.overwrite is not None:
        g.overwrite = args.overwrite
    if args.work_dir:
        g.work_dir = args.work_dir
    if args.verbose:
        g.verbose = True

    w = cfg.whisper
    if args.model:
        w.model = args.model
    if args.whisper_binary:
        w.binary = args.whisper_binary
    if args.models_dir:
        w.models_dir = args.models_dir
    if args.threads is not None:
        w.threads = args.threads
    if args.no_simplify:
        w.convert_t2s = False
    if args.extra_arg:
        w.extra_args.extend(args.extra_arg)

    if args.keep_audio is not None:
        cfg.download.keep_audio = args.keep_audio
    if args.download_video is not None:
        cfg.download.save_video = args.download_video

    c = cfg.cookies
    if args.cookies:
        c.mode = args.cookies
    if args.cookies_file:
        c.file = args.cookies_file
        c.mode = "file"
    if args.cookies_browser:
        c.browser = args.cookies_browser
        c.mode = "browser"

    if args.subtitle_lang:
        cfg.subtitle.languages = [args.subtitle_lang] + [
            x for x in cfg.subtitle.languages if x.lower() != args.subtitle_lang.lower()
        ]


# ---- URL ----------------------------------------------------------------
def normalize_url(raw: str) -> str:
    raw = raw.strip()
    if re.fullmatch(r"[Bb][Vv][0-9A-Za-z]{10}", raw):
        return f"https://www.bilibili.com/video/{raw}"
    if re.fullmatch(r"[Aa][Vv]\d+", raw):
        return f"https://www.bilibili.com/video/{raw}"
    if raw.isdigit():
        return f"https://www.bilibili.com/video/av{raw}"
    if raw.startswith(("http://", "https://")):
        return raw
    raise BiliTextError(f"无法识别的链接：{raw}（需要完整 URL 或 BV 号）")


# ---- 字幕选择 -----------------------------------------------------------
def choose_language(info: dict[str, Any], preferred: list[str]) -> str | None:
    subs = info.get("subtitles") or {}
    keys = [k for k in subs if k.lower() != "danmaku"]
    if not keys:
        return None
    for want in preferred:
        low = want.lower()
        for key in keys:
            if key.lower() == low:
                return key
        for key in keys:
            if key.lower().startswith(low + "-"):
                return key
    for key in keys:
        if key.lower().startswith("zh"):
            return key
    return keys[0]


def _print_info(info: dict[str, Any], cookies: CookieSource) -> None:
    from .subtitles import clock

    duration = info.get("duration") or 0
    subs = info.get("subtitles") or {}
    names = [k for k in subs if k.lower() != "danmaku"]
    print(f"标题       ：{video_title(info)}")
    print(f"UP 主      ：{video_uploader(info) or '未知'}")
    print(f"链接       ：{info.get('webpage_url') or ''}")
    print(f"时长       ：{clock(duration)}（{int(duration)} 秒）")
    part = info.get("part")
    if part:
        print(f"分P        ：{part}")
    print(f"可用字幕   ：{', '.join(names) if names else '无（需登录且有 CC/AI 字幕）'}")
    login = {True: "已检测到 B 站登录 Cookie", False: "未检测到登录 Cookie", None: "未知"}[cookies.has_login]
    print(f"Cookie     ：{cookies.description}（{login}）")


# ---- 处理单个视频 -------------------------------------------------------
def process_video(
    downloader: Downloader,
    cfg: Config,
    url: str,
    work_dir: Path,
    args: argparse.Namespace,
) -> None:
    info = downloader.extract(url)
    print(f"\n▶ {video_title(info)}")
    print(f"  UP 主：{video_uploader(info) or '未知'}  链接：{info.get('webpage_url') or url}")
    if args.info:
        _print_info(info, downloader.cookies)
        return

    mode = cfg.general.mode
    audio: Path | None = None
    cues: list[Cue] | None = None
    source = ""

    if mode in {"auto", "subtitle"}:
        lang = choose_language(info, cfg.subtitle.languages)
        if lang:
            try:
                path = downloader.download_subtitle(url, lang, work_dir / "subs", "sub")
                cues = parse_srt_file(path)
                source = f"B站字幕（{lang}）"
                print(f"  字幕：{lang}，{len(cues)} 条")
            except BiliTextError as exc:
                if mode == "subtitle":
                    raise
                print(f"  ⚠️  字幕获取失败，改用语音识别：{exc}")
        elif mode == "subtitle":
            raise BiliTextError(
                "该视频没有可用字幕。请确认：1) 浏览器已登录 B 站；"
                "2) 视频有 CC 字幕或 AI 字幕；或改用 --mode auto / whisper。"
            )
        else:
            print("  该视频没有可用字幕，改用 whisper.cpp 语音识别。")

    if cues is None:
        audio = downloader.download_audio(url, work_dir / "audio", "audio")
        runner = WhisperRunner(cfg, work_dir)
        cues = runner.transcribe(audio)
        source = f"whisper.cpp（{cfg.whisper.model}，语音识别）"
        print(f"  识别完成：{len(cues)} 条")

    written = write_outputs(cfg, info, cues, source)
    out_stem = written[0].stem
    for path in written:
        print(f"  ✅ {path}")

    out_dir = cfg.output_dir
    if cfg.download.keep_audio:
        if audio is None:
            audio = downloader.download_audio(url, work_dir / "audio", "audio")
        target = out_dir / f"{out_stem}{audio.suffix}"
        shutil.copy2(audio, target)
        print(f"  🎵 {target}")

    if cfg.download.save_video:
        video = downloader.download_video(url, out_dir, out_stem)
        print(f"  🎬 {video}")


# ---- 子命令 -------------------------------------------------------------
def cmd_run(args: argparse.Namespace) -> int:
    if not args.url:
        print("用法：bili-text run <URL 或 BV号> [选项]  （bili-text <URL> 亦可）", file=sys.stderr)
        return 2
    cfg = load_config(args.config)
    _apply_overrides(cfg, args)
    bad_formats = [f for f in cfg.general.formats if f not in {"txt", "srt"}]
    if not cfg.general.formats or bad_formats:
        raise ConfigError(
            f"输出格式不合法：{bad_formats or '（空）'}；支持 txt、srt。"
        )
    if args.part is not None and args.part < 1:
        raise ConfigError("--part 必须是大于 0 的整数。")
    if args.threads is not None and args.threads < 0:
        raise ConfigError("--threads 不能为负数（0 表示自动）。")
    if cfg.general.verbose:
        print_config_source(cfg)
    else:
        for warning in cfg.warnings:
            print(f"⚠️  {warning}", file=sys.stderr)

    url = normalize_url(args.url)
    if args.all_parts and args.part:
        raise ConfigError("--part 与 --all-parts 不能同时使用")
    if args.part:
        from .downloader import with_part
        url = with_part(url, args.part)

    keep = bool(cfg.general.work_dir or cfg.general.verbose)
    if cfg.general.work_dir:
        work_root = cfg.resolve_path(cfg.general.work_dir)
        work_root.mkdir(parents=True, exist_ok=True)
    else:
        work_root = Path(tempfile.mkdtemp(prefix="bili-text-"))

    try:
        cookies = resolve_cookies(cfg, work_root)
        print(f"Cookie：{cookies.description}")
        if cookies.has_login is False:
            print("⚠️  未检测到 B 站登录 Cookie：字幕接口大概率不可用，auto 模式会转语音识别。", file=sys.stderr)
        downloader = Downloader(cfg, cookies, work_root, verbose=cfg.general.verbose)

        if args.all_parts:
            entries = downloader.list_parts(url)
            if len(entries) <= 1:
                process_video(downloader, cfg, url, work_root / "part1", args)
            else:
                failures = 0
                for i, entry in enumerate(entries, 1):
                    print(f"\n===== [{i}/{len(entries)}] =====")
                    try:
                        process_video(downloader, cfg, part_url(entry), work_root / f"part{i}", args)
                    except BiliTextError as exc:
                        failures += 1
                        print(f"❌ 第 {i} 个分P失败：{exc}", file=sys.stderr)
                if failures:
                    return 1
        else:
            process_video(downloader, cfg, url, work_root / "video", args)
    finally:
        if not keep:
            shutil.rmtree(work_root, ignore_errors=True)
        else:
            print(f"中间文件：{work_root}")
    return 0


def cmd_models(args: argparse.Namespace) -> int:
    cfg = load_config(args.config)
    if args.download:
        for name in [n.strip() for n in args.download.split(",") if n.strip()]:
            download_model(cfg, name, force=args.force)
    else:
        list_models()
        print(f"\n模型目录：{cfg.models_dir}")
    return 0


def cmd_cookies(args: argparse.Namespace) -> int:
    cfg = load_config(args.config)
    work = Path(tempfile.mkdtemp(prefix="bili-text-cookies-"))
    try:
        source = resolve_cookies(cfg, work)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    print(f"来源：{source.description}")
    if source.file_path:
        print(f"文件：{source.file_path}")
    state = {True: "已检测到 B 站 SESSDATA，可访问字幕接口",
             False: "未检测到 B 站登录状态",
             None: "无法判断（需要实际请求验证）"}[source.has_login]
    print(f"登录：{state}")
    if source.has_login is not True:
        print("提示：在 Firefox 登录 bilibili.com 后重试；或在配置中改用 cookies.txt。")
        return 1
    return 0


def cmd_config(args: argparse.Namespace) -> int:
    cfg = load_config(args.config)
    print_config_source(cfg)
    print()
    print(format_config(cfg), end="")
    return 0


# ---- main ---------------------------------------------------------------
def _normalize_argv(argv: list[str]) -> list[str]:
    """允许省略 run 子命令：bili-text <URL> ..."""
    if not argv:
        return argv
    if not any(a in COMMANDS for a in argv) and any(not a.startswith("-") for a in argv):
        return ["run", *argv]
    return argv


def main(argv: list[str] | None = None) -> int:
    args_list = sys.argv[1:] if argv is None else list(argv)
    args_list = _normalize_argv(args_list)
    parser = build_parser()
    args = parser.parse_args(args_list)

    try:
        if args.command is None:
            parser.print_help()
            return 0
        if args.command == "run":
            return cmd_run(args)
        if args.command == "models":
            return cmd_models(args)
        if args.command == "cookies":
            return cmd_cookies(args)
        if args.command == "config":
            return cmd_config(args)
    except ConfigError as exc:
        print(f"配置错误：{exc}", file=sys.stderr)
        return 2
    except BiliTextError as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\n已中断。", file=sys.stderr)
        return 130
    parser.print_help()
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
