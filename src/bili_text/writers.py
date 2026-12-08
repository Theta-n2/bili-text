"""输出 TXT / SRT：文件名模板、元数据头、原子写入。"""

from __future__ import annotations

import os
import re
import tempfile
from datetime import datetime
from pathlib import Path
from typing import Any

from . import __version__
from .config import Config
from .errors import BiliTextError
from .subtitles import Cue, clock, to_srt

_UNSAFE = re.compile(r'[\\/:*?"<>|\x00-\x1f]')
_EXTS = {"txt": ".txt", "srt": ".srt"}


def sanitize(name: str, max_len: int = 150) -> str:
    name = _UNSAFE.sub("_", name)
    name = re.sub(r"\s+", " ", name).strip(" ._")
    if len(name) > max_len:
        name = name[:max_len].rstrip()
    return name or "untitled"


def video_title(info: dict[str, Any]) -> str:
    return str(info.get("title") or info.get("fulltitle") or info.get("id") or "untitled")


def video_uploader(info: dict[str, Any]) -> str:
    return str(info.get("uploader") or info.get("channel") or "")


def build_stem(cfg: Config, info: dict[str, Any]) -> str:
    upload_date = str(info.get("upload_date") or "")
    if len(upload_date) == 8 and upload_date.isdigit():
        date = f"{upload_date[:4]}-{upload_date[4:6]}-{upload_date[6:]}"
    else:
        ts = info.get("timestamp")
        date = (
            datetime.fromtimestamp(ts).strftime("%Y-%m-%d")
            if isinstance(ts, (int, float))
            else ""
        )
    fields = {
        "title": sanitize(video_title(info)),
        "bvid": str(info.get("id") or ""),
        "aid": str(info.get("aid") or ""),
        "uploader": sanitize(video_uploader(info)),
        "part": str(info.get("part") or info.get("part_number") or ""),
        "part_title": sanitize(str(info.get("part_title") or "")),
        "date": date,
    }
    template = cfg.general.filename or "{title}"
    try:
        name = template.format(**fields)
    except KeyError as exc:
        raise BiliTextError(
            f"文件名模板中有未知占位符 {exc}；可用：title、bvid、aid、uploader、part、part_title"
        ) from exc
    return sanitize(name)


def _unique_stem(directory: Path, stem: str, exts: list[str], overwrite: bool) -> str:
    if overwrite:
        return stem
    candidate = stem
    n = 2
    while any((directory / f"{candidate}{ext}").exists() for ext in exts):
        candidate = f"{stem} ({n})"
        n += 1
    return candidate


def _atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".bili-text-", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())
        os.chmod(tmp, 0o644)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def text_document(cfg: Config, info: dict[str, Any], cues: list[Cue], source: str) -> str:
    from .subtitles import text_body

    duration = info.get("duration") or 0
    lines = [
        f"# {video_title(info)}",
        "",
        f"- UP 主：{video_uploader(info) or '未知'}",
        f"- 链接：{info.get('webpage_url') or ''}",
        f"- 时长：{clock(duration)}（{int(duration)} 秒）",
        f"- 来源：{source}",
        f"- 生成：bili-text {__version__}，{datetime.now().astimezone():%Y-%m-%d %H:%M}",
        "",
        "---",
        "",
        text_body(cues),
        "",
    ]
    return "\n".join(lines)


def write_outputs(
    cfg: Config,
    info: dict[str, Any],
    cues: list[Cue],
    source: str,
) -> list[Path]:
    formats = [f.lower() for f in cfg.general.formats]
    unknown = [f for f in formats if f not in _EXTS]
    if unknown:
        raise BiliTextError(f"不支持的输出格式：{', '.join(unknown)}（可用 txt、srt）")
    out_dir = cfg.output_dir
    out_dir.mkdir(parents=True, exist_ok=True)
    exts = [_EXTS[f] for f in formats]
    stem = _unique_stem(out_dir, build_stem(cfg, info), exts, cfg.general.overwrite)

    written: list[Path] = []
    if "txt" in formats:
        path = out_dir / f"{stem}.txt"
        _atomic_write(path, text_document(cfg, info, cues, source))
        written.append(path)
    if "srt" in formats:
        path = out_dir / f"{stem}.srt"
        _atomic_write(path, to_srt(cues))
        written.append(path)
    return written
