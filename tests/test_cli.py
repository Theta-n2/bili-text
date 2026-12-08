import pytest

from bili_text.cli import _normalize_argv, choose_language, normalize_url
from bili_text.downloader import with_part
from bili_text.errors import BiliTextError


def test_normalize_url_bv_and_av():
    assert normalize_url("BV1GJ411x7h7") == "https://www.bilibili.com/video/BV1GJ411x7h7"
    assert normalize_url("av170001") == "https://www.bilibili.com/video/av170001"
    assert normalize_url("170001") == "https://www.bilibili.com/video/av170001"
    url = "https://www.bilibili.com/video/BV1GJ411x7h7?spm_id_from=x"
    assert normalize_url(url) == url
    with pytest.raises(BiliTextError):
        normalize_url("not a url")


def test_with_part():
    assert with_part("https://www.bilibili.com/video/BV1?p=1", 3).endswith("p=3")


def test_choose_language_prefers_configured_order():
    info = {"subtitles": {"en-US": [], "zh-Hans": [], "danmaku": []}}
    assert choose_language(info, ["zh-CN", "zh-Hans"]) == "zh-Hans"
    assert choose_language(info, ["en"]) == "en-US"


def test_choose_language_none():
    assert choose_language({"subtitles": {"danmaku": []}}, ["zh"]) is None
    assert choose_language({}, ["zh"]) is None


def test_normalize_argv_inserts_run():
    assert _normalize_argv(["BV1GJ411x7h7"]) == ["run", "BV1GJ411x7h7"]
    assert _normalize_argv(["run", "BV1GJ411x7h7"]) == ["run", "BV1GJ411x7h7"]
    assert _normalize_argv(["models", "--list"]) == ["models", "--list"]
