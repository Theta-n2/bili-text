"""yt-dlp 封装：元数据、字幕、音频、视频下载。

刻意不使用命令行 yt-dlp，避免用户全局配置（~/.config/yt-dlp/config）里的
`-x`、固定输出目录、固定 cookies 等设置干扰本工具。Python API 不会读取该配置。
"""

from __future__ import annotations

import contextlib
import io
import sys
import time
import urllib.parse
from pathlib import Path
from typing import Any

import yt_dlp
from yt_dlp.utils import DownloadError

from .config import Config
from .cookies import CookieSource
from .errors import BiliTextError


class _Progress:
    """把 yt-dlp 的下载进度压缩成一行（仅终端下刷新）。"""

    def __init__(self) -> None:
        self._last = 0.0
        self._active = False
        self._tty = sys.stderr.isatty()

    def hook(self, d: dict[str, Any]) -> None:
        status = d.get("status")
        if status == "downloading":
            total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
            done = d.get("downloaded_bytes") or 0
            now = time.monotonic()
            if total and now - self._last > 0.3:
                self._last = now
                pct = done * 100 / total
                if self._tty:
                    sys.stderr.write(f"\r    下载中 {pct:5.1f}%  ({_size(done)} / {_size(total)})")
                    sys.stderr.flush()
                    self._active = True
        elif status == "finished":
            if self._active:
                sys.stderr.write("\r" + " " * 60 + "\r")
                sys.stderr.flush()
                self._active = False

    def close(self) -> None:
        if self._active:
            sys.stderr.write("\n")
            self._active = False


def _size(num: float) -> str:
    for unit in ("B", "KiB", "MiB", "GiB"):
        if num < 1024 or unit == "GiB":
            return f"{num:.1f} {unit}" if unit != "B" else f"{int(num)} B"
        num /= 1024
    return f"{num:.1f} GiB"


def part_url(entry: dict[str, Any]) -> str:
    url = entry.get("webpage_url") or entry.get("url") or ""
    if url.startswith("http"):
        return url
    ident = entry.get("id") or url
    if ident.startswith("BV"):
        return f"https://www.bilibili.com/video/{ident}"
    if str(ident).isdigit():
        return f"https://www.bilibili.com/video/av{ident}"
    return url


def with_part(url: str, part: int) -> str:
    """给 B 站视频链接加上 ?p=N。"""
    parsed = urllib.parse.urlsplit(url)
    if "bilibili.com" not in parsed.netloc:
        raise BiliTextError("--part 仅支持 bilibili.com 的完整链接；短链请先在浏览器打开。")
    query = dict(urllib.parse.parse_qsl(parsed.query, keep_blank_values=True))
    query["p"] = str(part)
    return urllib.parse.urlunsplit(
        (parsed.scheme, parsed.netloc, parsed.path, urllib.parse.urlencode(query), parsed.fragment)
    )


class Downloader:
    def __init__(self, cfg: Config, cookies: CookieSource, work_dir: Path, verbose: bool = False):
        self.cfg = cfg
        self.cookies = cookies
        self.work_dir = work_dir
        self.verbose = verbose

    # ---- 内部工具 -------------------------------------------------------
    def _opts(
        self,
        dest: Path | None = None,
        stem: str | None = None,
        extra: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        opts: dict[str, Any] = {
            "quiet": True,
            "no_warnings": True,
            "noprogress": True,
            "noplaylist": True,
            "overwrites": True,
            "consoletitle": False,
            "socket_timeout": 30,
            "retries": self.cfg.download.retries,
            "fragment_retries": self.cfg.download.retries,
            "cachedir": str(self.work_dir / "yt-dlp-cache"),
        }
        if dest is not None and stem is not None:
            opts["outtmpl"] = {"default": str(dest / f"{stem}.%(ext)s")}
        opts.update(self.cookies.ydl_opts)
        if extra:
            opts.update(extra)
        return opts

    def _extract(self, url: str, extra: dict[str, Any] | None = None) -> dict[str, Any]:
        opts = self._opts(extra={"writesubtitles": True, "extract_flat": False} | (extra or {}))
        try:
            # 抑制 yt-dlp 直接打印到 stdout 的信息（部分提取器会输出语言表等）
            with contextlib.redirect_stdout(io.StringIO()):
                with yt_dlp.YoutubeDL(opts) as ydl:
                    info = ydl.extract_info(url, download=False)
        except DownloadError as exc:
            raise BiliTextError(_friendly_error(str(exc))) from exc
        except (OSError, ValueError) as exc:
            raise BiliTextError(f"解析视频信息失败：{exc}") from exc

        if not info:
            raise BiliTextError("解析视频信息失败：返回为空")
        if info.get("_type") in {"playlist", "multi_video"}:
            entries = [e for e in (info.get("entries") or []) if e]
            if not entries:
                raise BiliTextError("该链接不是可处理的视频（可能是空合集）")
            return self._extract(part_url(entries[0]), {"noplaylist": True})
        return info

    def _download(
        self,
        url: str,
        dest: Path,
        stem: str,
        extra: dict[str, Any],
        want: tuple[str, ...],
    ) -> Path:
        dest.mkdir(parents=True, exist_ok=True)
        progress = _Progress()
        opts = self._opts(dest=dest, stem=stem, extra={**extra, "progress_hooks": [progress.hook]})
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                with yt_dlp.YoutubeDL(opts) as ydl:
                    ydl.download([url])
        except DownloadError as exc:
            raise BiliTextError(_friendly_error(str(exc))) from exc
        finally:
            progress.close()

        wanted = {w if w.startswith(".") else f".{w}" for w in want}
        candidates = [
            p
            for p in dest.glob(f"{stem}.*")
            if p.is_file() and not p.name.endswith((".part", ".ytdl"))
        ]
        matched = [p for p in candidates if p.suffix.lower() in wanted]
        if not matched:
            raise BiliTextError(f"下载完成但未找到预期文件（{stem}.*）：{dest}")
        # 若同时存在多个（例如转换前后的文件），取最新写入的
        return max(matched, key=lambda p: p.stat().st_mtime)

    # ---- 对外接口 -------------------------------------------------------
    def extract(self, url: str) -> dict[str, Any]:
        return self._extract(url, {"noplaylist": True})

    def list_parts(self, url: str) -> list[dict[str, Any]]:
        opts = self._opts(extra={"extract_flat": "in_playlist", "noplaylist": False})
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                with yt_dlp.YoutubeDL(opts) as ydl:
                    info = ydl.extract_info(url, download=False)
        except DownloadError as exc:
            raise BiliTextError(_friendly_error(str(exc))) from exc
        if not info:
            raise BiliTextError("解析视频信息失败：返回为空")
        if info.get("_type") not in {"playlist", "multi_video"}:
            return [info]
        return [e for e in (info.get("entries") or []) if e]

    def download_subtitle(self, url: str, lang: str, dest: Path, stem: str) -> Path:
        extras = {
            "skip_download": True,
            "writesubtitles": True,
            "writeautomaticsub": True,
            "subtitleslangs": [lang],
            "convertsubtitles": "srt",
        }
        return self._download(url, dest, stem, extras, ("srt", "vtt", "ass"))

    def download_audio(self, url: str, dest: Path, stem: str) -> Path:
        extras = {"format": self.cfg.download.audio_format}
        return self._download(url, dest, stem, extras, (".m4a", ".webm", ".mp3", ".aac", ".opus", ".ogg", ".flac", ".wav"))

    def download_video(self, url: str, dest: Path, stem: str) -> Path:
        extras = {"format": self.cfg.download.video_format}
        return self._download(
            url, dest, stem, extras,
            (".mp4", ".mkv", ".webm", ".flv", ".mov", ".avi"),
        )


def _friendly_error(message: str) -> str:
    text = message.replace("ERROR: ", "").strip()
    lower = text.lower()
    if "subtitles are only available when logged in" in lower:
        return "获取字幕需要登录：请确认浏览器已登录 B 站，或检查 cookies 配置。"
    if "unable to download webpage" in lower or "timed out" in lower:
        return f"网络请求失败，请检查网络/代理后重试。原始信息：{text}"
    if "video is unavailable" in lower or "not available" in lower:
        return f"视频不可用（可能已删除、地区限制或需要大会员）。原始信息：{text}"
    if "unsupported url" in lower:
        return f"不支持的链接：{text}"
    return text
