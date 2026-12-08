"""字幕处理：解析 SRT、清洗标签、繁转简、合并成可读段落。"""

from __future__ import annotations

import html
import re
from dataclasses import dataclass
from pathlib import Path

from .errors import BiliTextError

_TIMING = re.compile(
    r"^(?:(\d+):)?(\d{1,2}):(\d{1,2})[,.](\d{1,3})\s*-->\s*"
    r"(?:(\d+):)?(\d{1,2}):(\d{1,2})[,.](\d{1,3})"
)
_TAG = re.compile(r"</?[A-Za-z][^<>]*>")
_ZERO_WIDTH = dict.fromkeys(map(ord, "\u200b\u200e\u200f\u2060\ufeff"), None)


@dataclass
class Cue:
    start: float
    end: float
    text: str


def _ts(sec: float, sep: str = ",") -> str:
    total_ms = max(0, int(round(sec * 1000)))
    h, rem = divmod(total_ms, 3_600_000)
    m, rem = divmod(rem, 60_000)
    s, ms = divmod(rem, 1000)
    return f"{h:02d}:{m:02d}:{s:02d}{sep}{ms:03d}"


def clock(sec: float) -> str:
    """TXT 头部用的 mm:ss / hh:mm:ss。"""
    sec = max(0.0, sec)
    h = int(sec // 3600)
    m = int(sec % 3600 // 60)
    s = int(sec % 60)
    return f"{h:d}:{m:02d}:{s:02d}" if h else f"{m:d}:{s:02d}"


def clean_text(text: str) -> str:
    text = html.unescape(text)
    text = _TAG.sub("", text)
    text = text.translate(_ZERO_WIDTH)
    # 去掉 B 站字幕里常见的双引号包裹与多余空白
    text = text.replace('"', "").replace("“", "").replace("”", "")
    return " ".join(text.split()).strip()


def _seconds(hours: str | None, minutes: str, seconds: str, millis: str) -> float:
    ms = int((millis + "00")[:3])
    return int(hours or 0) * 3600 + int(minutes) * 60 + int(seconds) + ms / 1000.0


def parse_srt(text: str) -> list[Cue]:
    text = text.replace("\r\n", "\n").replace("\r", "\n").lstrip("\ufeff")
    cues: list[Cue] = []
    for block in re.split(r"\n{2,}", text.strip()):
        lines = [ln for ln in block.split("\n") if ln.strip()]
        if not lines:
            continue
        pos = 1 if lines[0].strip().isdigit() else 0
        if pos >= len(lines):
            continue
        match = _TIMING.match(lines[pos].strip())
        if not match:
            continue
        start = _seconds(*match.group(1, 2, 3, 4))
        end = _seconds(*match.group(5, 6, 7, 8))
        body = clean_text(" ".join(lines[pos + 1:]))
        if not body:
            continue
        if end <= start:
            end = start + 0.5
        cues.append(Cue(start=start, end=end, text=body))
    return dedupe(cues)


def parse_srt_file(path: Path) -> list[Cue]:
    try:
        raw = path.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        raise BiliTextError(f"读取字幕失败：{path}：{exc}") from exc
    cues = parse_srt(raw)
    if not cues:
        raise BiliTextError(f"字幕为空或格式无法识别：{path}")
    return cues


def dedupe(cues: list[Cue]) -> list[Cue]:
    """去掉 B 站滚动字幕常见的重复行。"""
    out: list[Cue] = []
    for cue in cues:
        if out and out[-1].text == cue.text and abs(out[-1].start - cue.start) < 0.05:
            continue
        out.append(cue)
    return out


def to_simplified(cues: list[Cue]) -> list[Cue]:
    """用 opencc 繁转简；未安装 opencc 时原样返回（不影响可用性）。"""
    try:
        from opencc import OpenCC  # type: ignore
    except Exception:  # noqa: BLE001 - opencc 可选依赖，任何导入失败都退回原文
        return cues
    try:
        cc = OpenCC("t2s")
        return [Cue(c.start, c.end, cc.convert(c.text)) for c in cues]
    except Exception:  # noqa: BLE001
        return cues


def to_srt(cues: list[Cue]) -> str:
    lines: list[str] = []
    for i, cue in enumerate(cues, 1):
        lines.append(str(i))
        lines.append(f"{_ts(cue.start)} --> {_ts(cue.end)}")
        lines.append(cue.text)
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def to_paragraphs(
    cues: list[Cue],
    max_chars: int = 280,
    max_seconds: float = 60.0,
    gap: float = 8.0,
) -> list[Cue]:
    """把一行一句的字幕合并成自然段，作为 TXT 正文。"""
    paragraphs: list[Cue] = []
    current: list[Cue] = []

    def flush() -> None:
        nonlocal current
        if current:
            paragraphs.append(
                Cue(current[0].start, current[-1].end, _join_cues(current))
            )
            current = []

    for cue in cues:
        if current:
            length = sum(len(c.text) for c in current)
            span = cue.end - current[0].start
            if (
                length + len(cue.text) > max_chars
                or span > max_seconds
                or cue.start - current[-1].end > gap
            ):
                flush()
        current.append(cue)
        if cue.text.endswith(("。", "！", "？", "!", "?")) and len("".join(c.text for c in current)) > 80:
            flush()
    flush()
    return paragraphs


def text_body(cues: list[Cue]) -> str:
    paras = to_paragraphs(cues)
    return "\n\n".join(f"[{clock(p.start)}] {p.text}" for p in paras)


_CJK = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff]")
_PUNCT = "。！？!?；;：:，,、…"


def _join_cues(cues: list[Cue]) -> str:
    """字幕行通常没有标点：中文相邻行补逗号，其余情况补空格，便于阅读。"""
    out = ""
    for cue in cues:
        text = cue.text
        if not out:
            out = text
            continue
        if out.endswith(_PUNCT) or text.startswith(_PUNCT):
            out += text
        elif _CJK.match(out[-1]) and _CJK.match(text[0]):
            out += "，" + text
        else:
            out += " " + text
    return out
