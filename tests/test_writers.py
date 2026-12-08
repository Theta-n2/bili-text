from pathlib import Path

from bili_text.config import Config
from bili_text.subtitles import Cue
from bili_text.writers import build_stem, sanitize, write_outputs

INFO = {
    "title": "测试视频: 第一集?",
    "uploader": "测试UP",
    "webpage_url": "https://www.bilibili.com/video/BV1xx411c7mD",
    "duration": 61,
    "id": "BV1xx411c7mD",
}


def _cfg(tmp_path: Path) -> Config:
    cfg = Config(base_dir=tmp_path)
    cfg.general.output_dir = "out"
    return cfg


def test_sanitize_replaces_forbidden_chars():
    assert sanitize('a/b:c*?"<>|') == "a_b_c"


def test_build_stem_template():
    cfg = Config()
    cfg.general.filename = "{title} [{bvid}]"
    assert build_stem(cfg, INFO) == "测试视频_ 第一集 [BV1xx411c7mD]"


def test_write_outputs(tmp_path: Path):
    cfg = _cfg(tmp_path)
    cues = [Cue(0, 1.5, "你好"), Cue(1.5, 3, "世界")]
    paths = write_outputs(cfg, INFO, cues, "B站字幕（zh-CN）")
    assert len(paths) == 2
    txt = next(p for p in paths if p.suffix == ".txt")
    srt = next(p for p in paths if p.suffix == ".srt")
    content = txt.read_text(encoding="utf-8")
    assert "# 测试视频" in content
    assert "B站字幕（zh-CN）" in content
    assert "00:00:00,000 --> 00:00:01,500" in srt.read_text(encoding="utf-8")


def test_write_outputs_does_not_overwrite_by_default(tmp_path: Path):
    cfg = _cfg(tmp_path)
    cues = [Cue(0, 1, "x")]
    first = write_outputs(cfg, INFO, cues, "s")
    second = write_outputs(cfg, INFO, cues, "s")
    assert first[0].stem != second[0].stem
    assert second[0].stem.endswith("(2)")

    cfg.general.overwrite = True
    third = write_outputs(cfg, INFO, cues, "s")
    assert third[0] == first[0]
