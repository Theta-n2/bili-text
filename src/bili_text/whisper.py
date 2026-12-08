"""whisper.cpp 调用：音频转 16k 单声道 wav，跑 whisper-cli，输出清洗后的字幕。"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

from .config import Config, WhisperConfig
from .errors import BiliTextError
from .subtitles import Cue, parse_srt, to_simplified

_PROGRESS = re.compile(r"progress\s*=\s*(\d+)\s*%")


def normalize_language(lang: str) -> str | None:
    """把 zh-CN / en-US 之类映射成 whisper.cpp 的 -l 参数。"""
    lang = (lang or "").strip()
    if not lang or lang.lower() in {"auto", "none"}:
        return None
    return lang.split("-")[0].lower()


class WhisperRunner:
    def __init__(self, cfg: Config, work_dir: Path):
        self.cfg = cfg
        self.work_dir = work_dir

    # ---- 依赖检查 -------------------------------------------------------
    def binary(self) -> str:
        raw = (self.cfg.whisper.binary or "whisper-cli").strip()
        if "/" in raw:
            path = Path(raw).expanduser()
            if not path.is_file():
                raise BiliTextError(f"找不到 whisper.cpp 可执行文件：{path}")
            return str(path)
        found = shutil.which(raw)
        if not found:
            raise BiliTextError(
                f"找不到 {raw}。请安装 whisper.cpp 并在配置 [whisper] binary 中指定路径。"
            )
        return found

    def model(self) -> Path:
        path = self.cfg.whisper_model_path
        if not path.is_file():
            raise BiliTextError(
                f"未找到 whisper 模型：{path}\n"
                f"下载：bili-text models --download {self.cfg.whisper.model}\n"
                f"或手动放到：{self.cfg.models_dir}/ggml-<模型名>.bin"
            )
        return path

    def _ffmpeg(self) -> str:
        found = shutil.which("ffmpeg")
        if not found:
            raise BiliTextError("未找到 ffmpeg，请先安装（pacman -S ffmpeg）。")
        return found

    # ---- 转码 -----------------------------------------------------------
    def to_wav(self, audio: Path) -> Path:
        self.work_dir.mkdir(parents=True, exist_ok=True)
        wav = self.work_dir / "audio.wav"
        cmd = [
            self._ffmpeg(), "-y", "-hide_banner", "-loglevel", "error",
            "-i", str(audio), "-ar", "16000", "-ac", "1", "-c:a", "pcm_s16le", str(wav),
        ]
        proc = subprocess.run(cmd, capture_output=True, text=True)
        if proc.returncode != 0 or not wav.is_file():
            detail = (proc.stderr or proc.stdout).strip().splitlines()
            raise BiliTextError("音频转码失败：" + ("；".join(detail[-3:]) if detail else "未知错误"))
        return wav

    # ---- 识别 -----------------------------------------------------------
    def _command(self, model: Path, wav: Path, out_stem: Path) -> list[str]:
        w: WhisperConfig = self.cfg.whisper
        cmd = [
            self.binary(), "-m", str(model), "-f", str(wav),
            "-osrt", "-otxt", "-of", str(out_stem), "--print-progress",
        ]
        lang = normalize_language(w.language)
        if lang:
            cmd += ["-l", lang]
        threads = w.threads or 0
        if threads > 0:
            cmd += ["-t", str(threads)]
        else:
            cmd += ["-t", str(min(8, os.cpu_count() or 4))]
        if w.prompt.strip():
            cmd += ["--prompt", w.prompt.strip()]
        cmd += list(w.extra_args)
        return cmd

    def _run(self, cmd: list[str]) -> None:
        tail: list[str] = []
        tty = sys.stderr.isatty()
        proc = subprocess.Popen(
            cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1
        )
        assert proc.stdout is not None
        try:
            for line in proc.stdout:
                line = line.rstrip()
                if not line:
                    continue
                tail.append(line)
                del tail[:-40]
                m = _PROGRESS.search(line)
                if m and tty:
                    sys.stderr.write(f"\r    识别中 {int(m.group(1)):3d}%")
                    sys.stderr.flush()
        except KeyboardInterrupt:
            proc.terminate()
            raise BiliTextError("已中断。") from None
        finally:
            if tty:
                sys.stderr.write("\r" + " " * 40 + "\r")
                sys.stderr.flush()
        code = proc.wait()
        if code != 0:
            detail = "\n".join(tail[-8:])
            raise BiliTextError(f"whisper.cpp 运行失败（退出码 {code}）：\n{detail}")

    def transcribe(self, audio: Path) -> list[Cue]:
        binary = self.binary()
        model = self.model()
        wav = self.to_wav(audio)
        stem = self.work_dir / "transcript"
        cmd = self._command(model, wav, stem)
        self._run(cmd)
        srt_path = stem.with_suffix(".srt")
        if not srt_path.is_file():
            raise BiliTextError(f"whisper.cpp 未生成字幕文件：{srt_path}")
        cues = parse_srt(srt_path.read_text(encoding="utf-8", errors="replace"))
        if not cues:
            raise BiliTextError("whisper.cpp 识别的字幕为空。")
        if self.cfg.whisper.convert_t2s:
            cues = to_simplified(cues)
        return cues
