from pathlib import Path

from bili_text.subtitles import (
    Cue,
    clean_text,
    parse_srt,
    parse_srt_file,
    text_body,
    to_paragraphs,
    to_srt,
)

SAMPLE = """\ufeff1
00:00:01,000 --> 00:00:02,500
<i>你好&amp;世界</i>

2
00:00:02,600 --> 00:00:04,000
第二句

3
00:00:02,600 --> 00:00:04,000
第二句
"""


def test_parse_cleans_tags_and_entities():
    cues = parse_srt(SAMPLE)
    assert [c.text for c in cues] == ["你好&世界", "第二句"]
    assert cues[0].start == 1.0
    assert cues[0].end == 2.5


def test_to_srt_roundtrip(tmp_path: Path):
    cues = [Cue(0.0, 1.25, "第一行"), Cue(2.0, 3.0, "第二行")]
    text = to_srt(cues)
    assert text.startswith("1\n00:00:00,000 --> 00:00:01,250\n第一行")
    path = tmp_path / "a.srt"
    path.write_text(text, encoding="utf-8")
    assert [c.text for c in parse_srt_file(path)] == ["第一行", "第二行"]


def test_text_body_has_timestamps_and_paragraphs():
    cues = [Cue(1.0, 2.0, "你好。"), Cue(2.0, 3.0, "世界。")]
    body = text_body(cues)
    assert body.startswith("[0:01] 你好。")
    assert "世界。" in body


def test_clean_text_removes_zero_width():
    assert clean_text("a\u200bb\ufeff") == "ab"


def test_to_paragraphs_splits_on_gap():
    cues = [Cue(0, 1, "第一段"), Cue(20, 21, "第二段")]
    paras = to_paragraphs(cues)
    assert len(paras) == 2
