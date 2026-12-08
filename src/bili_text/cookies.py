"""Cookie 解析：自动探测浏览器配置、cookies.txt 或禁用。

B 站的 CC 字幕 / AI 字幕接口要求登录，因此“能拿到字幕”的关键是浏览器里
已登录 B 站（本工具不会上传 Cookie，只交给 yt-dlp 访问 B 站接口）。
"""

from __future__ import annotations

import shutil
import sqlite3
from dataclasses import dataclass, field
from pathlib import Path

from .config import Config
from .errors import BiliTextError

FIREFOX_BROWSERS = {"firefox"}
CHROMIUM_BROWSERS = {"chromium", "chrome", "chrome-beta", "edge", "brave", "opera", "vivaldi", "whale"}


@dataclass
class CookieSource:
    ydl_opts: dict = field(default_factory=dict)
    description: str = "不使用 Cookie"
    has_login: bool | None = None  # True / False / None=无法判断
    file_path: Path | None = None


def _firefox_roots() -> list[Path]:
    home = Path.home()
    return [
        home / ".mozilla" / "firefox",
        home / ".config" / "mozilla" / "firefox",
        home / "snap" / "firefox" / "common" / ".mozilla" / "firefox",
    ]


def _chromium_roots() -> list[Path]:
    home = Path.home()
    return [
        home / ".config" / "chromium",
        home / ".config" / "google-chrome",
        home / ".config" / "microsoft-edge",
        home / ".config" / "BraveSoftware" / "Brave-Browser",
    ]


def _firefox_profiles() -> list[Path]:
    profiles: list[Path] = []
    for root in _firefox_roots():
        if not root.is_dir():
            continue
        for p in root.iterdir():
            if p.is_dir() and (p / "cookies.sqlite").is_file():
                profiles.append(p)
    return profiles


def _firefox_has_sessdata(profile: Path) -> bool:
    db = profile / "cookies.sqlite"
    try:
        # immutable=1：Firefox 正在运行时也能读，且不会修改浏览器数据库
        con = sqlite3.connect(f"file:{db}?immutable=1", uri=True, timeout=2)
        try:
            row = con.execute(
                "SELECT COUNT(*) FROM moz_cookies "
                "WHERE name = 'SESSDATA' AND value != '' AND host LIKE '%bilibili%'"
            ).fetchone()
            return bool(row and row[0])
        finally:
            con.close()
    except sqlite3.Error:
        return False


def _profile_mtime(profile: Path) -> float:
    try:
        return (profile / "cookies.sqlite").stat().st_mtime
    except OSError:
        return 0.0


def find_firefox_profile() -> Path | None:
    """选择最可能已登录 B 站的 Firefox 配置：优先含 SESSDATA，其次最近使用。"""
    profiles = _firefox_profiles()
    if not profiles:
        return None
    with_login = [p for p in profiles if _firefox_has_sessdata(p)]
    pool = with_login or profiles
    return max(pool, key=_profile_mtime)


def find_chromium_profile() -> tuple[str, Path] | None:
    for root in _chromium_roots():
        cookies = root / "Default" / "Cookies"
        if cookies.is_file():
            return "Default", cookies
    return None


def _netscape_has_sessdata(path: Path) -> bool:
    try:
        text = path.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return False
    for line in text.splitlines():
        if not line or line.startswith("# ") or "\t" not in line:
            continue
        fields = line.split("\t")
        if len(fields) >= 7 and "bilibili" in fields[0] and fields[5] == "SESSDATA" and fields[6].strip():
            return True
    return False


def _split_browser_spec(spec: str) -> tuple[str, str]:
    """"firefox:/path/to/profile" → ("firefox", "/path/to/profile")"""
    spec = spec.strip()
    if not spec:
        return "firefox", ""
    if ":" in spec:
        name, _, profile = spec.partition(":")
        return name.strip().lower(), profile.strip()
    return spec.lower(), ""


def _browser_source(
    browser: str,
    profile: str,
) -> CookieSource:
    browser = browser.lower()
    if browser in FIREFOX_BROWSERS:
        profile_path: Path | None
        if profile:
            profile_path = Path(profile).expanduser()
            if not profile_path.is_dir():
                raise BiliTextError(f"Firefox 配置目录不存在：{profile_path}")
        else:
            profile_path = find_firefox_profile()

        if profile_path is None:
            return CookieSource(
                description="自动探测 Firefox 配置失败",
                has_login=False,
            )
        has_login = _firefox_has_sessdata(profile_path)
        return CookieSource(
            ydl_opts={"cookiesfrombrowser": ("firefox", str(profile_path), None, None)},
            description=f"Firefox 配置：{profile_path}",
            has_login=has_login,
            file_path=profile_path / "cookies.sqlite",
        )

    if browser in CHROMIUM_BROWSERS:
        ydl_opts = {"cookiesfrombrowser": (browser, profile or None, None, None)}
        label = f"{browser} 配置" + (f"：{profile}" if profile else "")
        return CookieSource(ydl_opts=ydl_opts, description=label, has_login=None)

    raise BiliTextError(
        f"不支持的浏览器：{browser}（可用：firefox、chromium、chrome、edge、brave 等）"
    )


def resolve_cookies(cfg: Config, work_dir: Path) -> CookieSource:
    """按配置解析 Cookie 来源；file 模式会复制一份到可写临时目录。"""
    mode = cfg.cookies.mode

    if mode == "none":
        return CookieSource(description="不使用 Cookie（B站字幕可能不可用）", has_login=False)

    if mode == "file":
        if not cfg.cookies.file.strip():
            raise BiliTextError(
                'cookies mode = "file" 但没有设置文件路径：请在配置 [cookies] file 填写，'
                "或使用 --cookies-file 指定 cookies.txt。"
            )
        src = cfg.resolve_path(cfg.cookies.file)
        if not src.is_file():
            raise BiliTextError(f"Cookie 文件不存在：{src}")
        # 复制到临时目录：yt-dlp 退出时可能回写 cookies.txt，源文件可能在只读位置
        dst = work_dir / "cookies.txt"
        shutil.copyfile(src, dst)
        return CookieSource(
            ydl_opts={"cookiefile": str(dst)},
            description=f"cookies.txt：{src}",
            has_login=_netscape_has_sessdata(dst),
            file_path=src,
        )

    if mode == "browser":
        browser, profile = _split_browser_spec(cfg.cookies.browser)
        if cfg.cookies.profile:
            profile = cfg.cookies.profile
        return _browser_source(browser, profile)

    # auto：优先 Firefox（Linux 上 B 站登录最常见的组合），其次 Chromium 系
    firefox = find_firefox_profile()
    if firefox is not None:
        return _browser_source("firefox", str(firefox))

    chromium = find_chromium_profile()
    if chromium is not None:
        name, _ = chromium
        return _browser_source("chromium", name)

    return CookieSource(
        description="未找到浏览器 Cookie，以未登录方式访问",
        has_login=False,
    )
