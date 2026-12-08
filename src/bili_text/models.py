"""whisper.cpp 模型注册表与下载（默认走 hf-mirror，失败再试 HuggingFace）。"""

from __future__ import annotations

import os
import shutil
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

from .config import Config
from .errors import BiliTextError

HF_PATH = "ggerganov/whisper.cpp/resolve/main"

MODELS: dict[str, dict[str, object]] = {
    "tiny": {"size": 77_691_713, "desc": "最快，准确率低，仅用于试跑/核对流程"},
    "base": {"size": 147_951_125, "desc": "快，中文一般，适合短音频草稿"},
    "small": {"size": 487_601_967, "desc": "速度与质量平衡，中文可用"},
    "small-q5_1": {"size": 190_085_367, "desc": "small 量化版，省内存"},
    "medium": {"size": 1_533_763_467, "desc": "质量较好，CPU 较慢"},
    "large-v3": {"size": 3_099_511_147, "desc": "质量最好，显存/内存与速度要求高"},
    "large-v3-turbo": {"size": 1_624_555_275, "desc": "接近 large-v3 的质量，速度快数倍（推荐）"},
    "large-v3-turbo-q5_0": {"size": 574_000_000, "desc": "turbo 量化版，低配 CPU 推荐"},
    "large-v3-turbo-q8_0": {"size": 874_000_000, "desc": "turbo 8bit 量化，质量接近原版"},
}


def _spec(name: str) -> tuple[str, str]:
    """返回 (模型文件 URL，本地文件名)。"""
    name = name.strip()
    if name.endswith(".bin") or "/" in name:
        raise BiliTextError(
            f"只支持内置模型名：{', '.join(MODELS)}；自定义模型请用 curl 放到 models 目录。"
        )
    if name not in MODELS:
        raise BiliTextError(f"未知模型：{name}；可用：{', '.join(MODELS)}")
    filename = f"ggml-{name}.bin"
    return f"https://huggingface.co/{HF_PATH}/{filename}", filename


def model_path(cfg: Config, name: str) -> Path:
    return cfg.models_dir / f"ggml-{name}.bin"


def _human(num: float) -> str:
    for unit in ("B", "KiB", "MiB", "GiB"):
        if num < 1024 or unit == "GiB":
            return f"{num:.1f} {unit}" if unit != "B" else f"{int(num)} B"
        num /= 1024
    return f"{num:.1f} GiB"


def _download_once(url: str, dest: Path, expected: int) -> None:
    req = urllib.request.Request(url, headers={"User-Agent": "bili-text/0.1"})
    part = dest.with_name(dest.name + ".part")
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            total = int(resp.headers.get("Content-Length") or expected or 0)
            done = 0
            start = time.monotonic()
            last = 0.0
            tty = sys.stderr.isatty()
            with part.open("wb") as fh:
                while True:
                    chunk = resp.read(256 * 1024)
                    if not chunk:
                        break
                    fh.write(chunk)
                    done += len(chunk)
                    now = time.monotonic()
                    if now - last > 0.3 and total:
                        last = now
                        rate = done / max(now - start, 0.001)
                        eta = (total - done) / rate if rate else 0
                        line = (
                            f"    {done * 100 / total:5.1f}%  {_human(done)} / {_human(total)}"
                            f"  {_human(rate)}/s  剩余 {eta:4.0f}s"
                        )
                        if tty:
                            sys.stderr.write("\r" + line)
                            sys.stderr.flush()
                if tty:
                    sys.stderr.write("\r" + " " * 80 + "\r")
                    sys.stderr.flush()
        if total and done < total:
            raise BiliTextError(f"下载不完整（{done}/{total} 字节）：{url}")
        part.replace(dest)
    except BaseException:
        part.unlink(missing_ok=True)
        raise


def download(cfg: Config, name: str, force: bool = False) -> Path:
    rel_url, filename = _spec(name)
    dest = cfg.models_dir / filename
    cfg.models_dir.mkdir(parents=True, exist_ok=True)
    if dest.is_file() and not force:
        print(f"模型已存在：{dest}（加 --force 重新下载）")
        return dest
    expected = int(MODELS[name]["size"])  # type: ignore[arg-type]
    errors: list[str] = []
    for base in cfg.models.base_urls:
        url = f"{base.rstrip('/')}/{HF_PATH}/{filename}"
        print(f"下载 {name}（{_human(expected)}）← {url}")
        try:
            _download_once(url, dest, expected)
            size = dest.stat().st_size
            print(f"完成：{dest}（{_human(size)}）")
            if expected and abs(size - expected) > expected * 0.05:
                print(f"警告：文件大小与预期（{_human(expected)}）不一致，可能下载源不对。", file=sys.stderr)
            return dest
        except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, OSError, BiliTextError) as exc:
            errors.append(f"{url} → {exc}")
            print(f"下载失败，尝试下一个源：{exc}", file=sys.stderr)
    raise BiliTextError("所有下载源均失败：\n" + "\n".join(errors))


def list_models() -> None:
    print(f"{'名称':<24}{'大小':>10}  说明")
    print("-" * 72)
    for name, meta in MODELS.items():
        size = _human(float(meta["size"]))  # type: ignore[arg-type]
        print(f"{name:<24}{size:>10}  {meta['desc']}")


def ffmpeg_available() -> bool:
    return shutil.which("ffmpeg") is not None or os.path.exists("/usr/bin/ffmpeg")
