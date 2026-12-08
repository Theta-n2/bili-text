from pathlib import Path

import pytest

from bili_text.config import ConfigError, load_config

REPO = Path(__file__).resolve().parents[1]


def test_repo_config_loads():
    cfg = load_config(REPO / "config.toml", REPO)
    assert cfg.general.mode == "auto"
    assert cfg.general.formats == ["txt", "srt"]
    assert cfg.whisper.model == "large-v3-turbo"
    assert cfg.output_dir == REPO / "output"
    assert cfg.whisper_model_path == REPO / "models" / "ggml-large-v3-turbo.bin"
    assert cfg.path == (REPO / "config.toml").resolve()


def test_unknown_key_warns(tmp_path: Path):
    path = tmp_path / "config.toml"
    path.write_text('[general]\nmode = "whisper"\nfoo = 1\n', encoding="utf-8")
    cfg = load_config(path, tmp_path)
    assert cfg.general.mode == "whisper"
    assert any("foo" in w for w in cfg.warnings)


def test_invalid_mode_rejected(tmp_path: Path):
    path = tmp_path / "config.toml"
    path.write_text('[general]\nmode = "magic"\n', encoding="utf-8")
    with pytest.raises(ConfigError):
        load_config(path, tmp_path)


def test_missing_explicit_config_rejected(tmp_path: Path):
    with pytest.raises(ConfigError):
        load_config(tmp_path / "nope.toml", tmp_path)


def test_relative_paths_follow_config_dir(tmp_path: Path):
    sub = tmp_path / "sub"
    sub.mkdir()
    path = sub / "config.toml"
    path.write_text('[whisper]\nmodel = "models/ggml-small.bin"\n', encoding="utf-8")
    cfg = load_config(path, tmp_path)
    assert cfg.whisper_model_path == sub / "models" / "ggml-small.bin"
