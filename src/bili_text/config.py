"""配置加载：TOML 文件 + 内置默认值。

路径约定：配置文件中的相对路径均相对于“配置文件所在目录”解析；
没有配置文件时相对于当前工作目录。
"""

from __future__ import annotations

import json
import os
import sys
import tomllib
from dataclasses import dataclass, field, fields
from pathlib import Path
from typing import Any

from .errors import BiliTextError as _BaseError


class ConfigError(_BaseError):
    """配置文件格式或取值错误。"""


@dataclass
class GeneralConfig:
    mode: str = "auto"
    output_dir: str = "output"
    formats: list[str] = field(default_factory=lambda: ["txt", "srt"])
    filename: str = "{bvid}"
    overwrite: bool = False
    work_dir: str = ""
    verbose: bool = False


@dataclass
class SubtitleConfig:
    languages: list[str] = field(
        default_factory=lambda: [
            "zh-Hans", "zh-CN", "zh-Hant", "zh-HK", "zh-TW", "zh",
            "ai-zh", "en-US", "en", "ai-en", "ja", "ko",
        ]
    )


@dataclass
class WhisperConfig:
    binary: str = "whisper-cli"
    model: str = "large-v3-turbo"
    models_dir: str = "models"
    language: str = "zh"
    threads: int = 0
    prompt: str = "以下是普通话的句子。"
    convert_t2s: bool = True
    extra_args: list[str] = field(default_factory=list)


@dataclass
class DownloadConfig:
    audio_format: str = "bestaudio/best"
    video_format: str = "bv*+ba/b"
    keep_audio: bool = False
    save_video: bool = False
    retries: int = 3


@dataclass
class CookiesConfig:
    mode: str = "auto"  # auto | browser | file | none
    browser: str = "firefox"
    profile: str = ""
    file: str = ""


@dataclass
class ModelsConfig:
    base_urls: list[str] = field(
        default_factory=lambda: ["https://hf-mirror.com", "https://huggingface.co"]
    )


@dataclass
class Config:
    general: GeneralConfig = field(default_factory=GeneralConfig)
    subtitle: SubtitleConfig = field(default_factory=SubtitleConfig)
    whisper: WhisperConfig = field(default_factory=WhisperConfig)
    download: DownloadConfig = field(default_factory=DownloadConfig)
    cookies: CookiesConfig = field(default_factory=CookiesConfig)
    models: ModelsConfig = field(default_factory=ModelsConfig)
    base_dir: Path = field(default_factory=Path.cwd)
    path: Path | None = None
    warnings: list[str] = field(default_factory=list)

    # ---- 路径解析 -------------------------------------------------------
    def resolve_path(self, value: str) -> Path:
        p = Path(value).expanduser()
        if not p.is_absolute():
            p = self.base_dir / p
        return p

    @property
    def output_dir(self) -> Path:
        return self.resolve_path(self.general.output_dir)

    @property
    def models_dir(self) -> Path:
        return self.resolve_path(self.whisper.models_dir)

    @property
    def whisper_model_path(self) -> Path:
        """把 whisper.model 解析成实际文件路径。

        - 含路径分隔符或以 .bin 结尾：按路径解析（相对配置文件目录）
        - 纯名称（如 large-v3-turbo）：在 models_dir 下找 ggml-<名称>.bin
        """
        value = self.whisper.model.strip()
        p = Path(value).expanduser()
        if p.is_absolute():
            return p
        if p.suffix == ".bin" or "/" in value or "\\" in value:
            return self.resolve_path(value)
        return self.models_dir / f"ggml-{value}.bin"


def _section(raw: dict[str, Any], name: str) -> dict[str, Any]:
    value = raw.get(name, {})
    if not isinstance(value, dict):
        raise ConfigError(f"配置节 [{name}] 必须是一个表（table）")
    return value


def _unknown(section: str, data: dict[str, Any], allowed: set[str], warnings: list[str]) -> None:
    for key in data:
        if key not in allowed:
            warnings.append(f"配置项 [{section}] {key} 不存在，已忽略")


def _str(data: dict[str, Any], key: str, default: str, where: str) -> str:
    value = data.get(key, default)
    if not isinstance(value, str):
        raise ConfigError(f"{where} 必须是字符串")
    return value


def _bool(data: dict[str, Any], key: str, default: bool, where: str) -> bool:
    value = data.get(key, default)
    if not isinstance(value, bool):
        raise ConfigError(f"{where} 必须是布尔值 true / false")
    return value


def _int(data: dict[str, Any], key: str, default: int, where: str) -> int:
    value = data.get(key, default)
    if isinstance(value, bool) or not isinstance(value, int):
        raise ConfigError(f"{where} 必须是整数")
    return value


def _str_list(data: dict[str, Any], key: str, default: list[str], where: str) -> list[str]:
    value = data.get(key, default)
    if not isinstance(value, list) or any(not isinstance(x, str) for x in value):
        raise ConfigError(f"{where} 必须是字符串数组，例如 [\"zh-Hans\", \"en\"]")
    return list(value)


def _build_general(data: dict[str, Any], warnings: list[str]) -> GeneralConfig:
    _unknown("general", data, {f.name for f in fields(GeneralConfig)}, warnings)
    cfg = GeneralConfig(
        mode=_str(data, "mode", "auto", "[general] mode"),
        output_dir=_str(data, "output_dir", "output", "[general] output_dir"),
        formats=_str_list(data, "formats", ["txt", "srt"], "[general] formats"),
        filename=_str(data, "filename", "{bvid}", "[general] filename"),
        overwrite=_bool(data, "overwrite", False, "[general] overwrite"),
        work_dir=_str(data, "work_dir", "", "[general] work_dir"),
        verbose=_bool(data, "verbose", False, "[general] verbose"),
    )
    cfg.mode = cfg.mode.lower()
    if cfg.mode not in {"auto", "subtitle", "whisper"}:
        raise ConfigError('[general] mode 只能是 "auto" / "subtitle" / "whisper"')
    cfg.formats = [f.lower().lstrip(".") for f in cfg.formats]
    bad = [f for f in cfg.formats if f not in {"txt", "srt"}]
    if bad or not cfg.formats:
        raise ConfigError('[general] formats 只能包含 "txt" 与 "srt"')
    return cfg


def _build_subtitle(data: dict[str, Any], warnings: list[str]) -> SubtitleConfig:
    _unknown("subtitle", data, {f.name for f in fields(SubtitleConfig)}, warnings)
    return SubtitleConfig(
        languages=_str_list(data, "languages", SubtitleConfig().languages, "[subtitle] languages"),
    )


def _build_whisper(data: dict[str, Any], warnings: list[str]) -> WhisperConfig:
    _unknown("whisper", data, {f.name for f in fields(WhisperConfig)}, warnings)
    cfg = WhisperConfig(
        binary=_str(data, "binary", "whisper-cli", "[whisper] binary"),
        model=_str(data, "model", "large-v3-turbo", "[whisper] model"),
        models_dir=_str(data, "models_dir", "models", "[whisper] models_dir"),
        language=_str(data, "language", "zh", "[whisper] language"),
        threads=_int(data, "threads", 0, "[whisper] threads"),
        prompt=_str(data, "prompt", "以下是普通话的句子。", "[whisper] prompt"),
        convert_t2s=_bool(data, "convert_t2s", True, "[whisper] convert_t2s"),
        extra_args=_str_list(data, "extra_args", [], "[whisper] extra_args"),
    )
    if cfg.threads < 0:
        raise ConfigError("[whisper] threads 不能为负数")
    return cfg


def _build_download(data: dict[str, Any], warnings: list[str]) -> DownloadConfig:
    _unknown("download", data, {f.name for f in fields(DownloadConfig)}, warnings)
    cfg = DownloadConfig(
        audio_format=_str(data, "audio_format", "bestaudio/best", "[download] audio_format"),
        video_format=_str(data, "video_format", "bv*+ba/b", "[download] video_format"),
        keep_audio=_bool(data, "keep_audio", False, "[download] keep_audio"),
        save_video=_bool(data, "save_video", False, "[download] save_video"),
        retries=_int(data, "retries", 3, "[download] retries"),
    )
    if cfg.retries < 0:
        raise ConfigError("[download] retries 不能为负数")
    return cfg


def _build_cookies(data: dict[str, Any], warnings: list[str]) -> CookiesConfig:
    _unknown("cookies", data, {f.name for f in fields(CookiesConfig)}, warnings)
    cfg = CookiesConfig(
        mode=_str(data, "mode", "auto", "[cookies] mode").lower(),
        browser=_str(data, "browser", "firefox", "[cookies] browser").lower(),
        profile=_str(data, "profile", "", "[cookies] profile"),
        file=_str(data, "file", "", "[cookies] file"),
    )
    if cfg.mode not in {"auto", "browser", "file", "none"}:
        raise ConfigError('[cookies] mode 只能是 "auto" / "browser" / "file" / "none"')
    if cfg.mode == "file" and not cfg.file:
        raise ConfigError('[cookies] mode = "file" 时必须设置 file')
    return cfg


def _build_models(data: dict[str, Any], warnings: list[str]) -> ModelsConfig:
    _unknown("models", data, {f.name for f in fields(ModelsConfig)}, warnings)
    cfg = ModelsConfig(
        base_urls=_str_list(data, "base_urls", ModelsConfig().base_urls, "[models] base_urls"),
    )
    if not cfg.base_urls:
        raise ConfigError("[models] base_urls 不能为空")
    return cfg


def _search_config(explicit: str | Path | None, cwd: Path) -> Path | None:
    if explicit:
        path = Path(explicit).expanduser()
        if not path.is_absolute():
            path = cwd / path
        if not path.is_file():
            raise ConfigError(f"配置文件不存在：{path}")
        return path.resolve()

    env_path = os.environ.get("BILI_TEXT_CONFIG")
    if env_path:
        path = Path(env_path).expanduser()
        if not path.is_file():
            raise ConfigError(f"环境变量 BILI_TEXT_CONFIG 指向的文件不存在：{path}")
        return path.resolve()

    for candidate in (
        cwd / "config.local.toml",
        cwd / "config.toml",
        Path.home() / ".config" / "bili-text" / "config.toml",
    ):
        if candidate.is_file():
            return candidate.resolve()
    return None


def load_config(
    path: str | Path | None = None,
    cwd: Path | None = None,
) -> Config:
    """加载配置。

    path 为空时按 BILI_TEXT_CONFIG → cwd/config.local.toml →
    cwd/config.toml → ~/.config/bili-text/config.toml 查找，只使用第一个
    找到的文件；显式 --config 优先级最高。
    """
    cwd = Path(cwd or Path.cwd())
    config_path = _search_config(path, cwd)

    raw: dict[str, Any] = {}
    base_dir = cwd
    if config_path is not None:
        try:
            with config_path.open("rb") as f:
                raw = tomllib.load(f)
        except tomllib.TOMLDecodeError as exc:
            raise ConfigError(f"TOML 语法错误（{config_path}）：{exc}") from exc
        base_dir = config_path.parent

    if not isinstance(raw, dict):
        raise ConfigError("配置文件顶层必须是表（table）")

    warnings: list[str] = []
    top_allowed = {"general", "subtitle", "whisper", "download", "cookies", "models"}
    for key in raw:
        if key not in top_allowed:
            warnings.append(f"配置节 [{key}] 不存在，已忽略")

    cfg = Config(
        general=_build_general(_section(raw, "general"), warnings),
        subtitle=_build_subtitle(_section(raw, "subtitle"), warnings),
        whisper=_build_whisper(_section(raw, "whisper"), warnings),
        download=_build_download(_section(raw, "download"), warnings),
        cookies=_build_cookies(_section(raw, "cookies"), warnings),
        models=_build_models(_section(raw, "models"), warnings),
        base_dir=base_dir,
        path=config_path,
        warnings=warnings,
    )
    return cfg


def format_config(cfg: Config) -> str:
    """把最终生效配置渲染成 TOML 文本（用于 `bili-text config`）。"""

    def scalar(value: Any) -> str:
        if isinstance(value, bool):
            return "true" if value else "false"
        if isinstance(value, str):
            return json.dumps(value, ensure_ascii=False)
        if isinstance(value, list):
            return "[" + ", ".join(scalar(v) for v in value) + "]"
        return str(value)

    lines: list[str] = []
    for section_name in ("general", "subtitle", "whisper", "download", "cookies", "models"):
        section = getattr(cfg, section_name)
        lines.append(f"[{section_name}]")
        for f in fields(section):
            lines.append(f"{f.name} = {scalar(getattr(section, f.name))}")
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def print_config_source(cfg: Config) -> None:
    if cfg.path:
        print(f"配置文件：{cfg.path}")
    else:
        print("配置文件：未找到，使用内置默认值（基准目录为当前目录）")
    print(f"基准目录：{cfg.base_dir}")
    for warning in cfg.warnings:
        print(f"⚠️  {warning}", file=sys.stderr)
