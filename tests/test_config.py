from pathlib import Path

import pytest

from bili_text.config import ConfigError, load_config

REPO = Path(__file__).resolve().parents[1]


def test_repo_config_loads():
    cfg = load_config(REPO / "config.toml", REPO)
    assert cfg.general.mode == "auto"
    assert cfg.general.formats == ["txt", "srt"]
    assert cfg.general.filename == "{bvid}"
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


def test_config_local_preferred_over_config_toml(tmp_path: Path, monkeypatch):
    monkeypatch.delenv("BILI_TEXT_CONFIG", raising=False)
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    local = tmp_path / "config.local.toml"
    local.write_text('[general]\nmode = "whisper"\n', encoding="utf-8")
    (tmp_path / "config.toml").write_text('[general]\nmode = "subtitle"\n', encoding="utf-8")
    cfg = load_config(cwd=tmp_path)
    assert cfg.path == local.resolve()
    assert cfg.general.mode == "whisper"
    assert cfg.base_dir == tmp_path


def test_env_config_beats_config_local(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    (tmp_path / "config.local.toml").write_text('[general]\nmode = "whisper"\n', encoding="utf-8")
    env_file = tmp_path / "env.toml"
    env_file.write_text('[general]\nmode = "subtitle"\n', encoding="utf-8")
    monkeypatch.setenv("BILI_TEXT_CONFIG", str(env_file))
    cfg = load_config(cwd=tmp_path)
    assert cfg.path == env_file.resolve()
    assert cfg.general.mode == "subtitle"


def test_explicit_config_beats_config_local(tmp_path: Path, monkeypatch):
    monkeypatch.delenv("BILI_TEXT_CONFIG", raising=False)
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    (tmp_path / "config.local.toml").write_text('[general]\nmode = "whisper"\n', encoding="utf-8")
    explicit = tmp_path / "explicit.toml"
    explicit.write_text('[general]\nmode = "subtitle"\n', encoding="utf-8")
    cfg = load_config(explicit, tmp_path)
    assert cfg.path == explicit.resolve()
    assert cfg.general.mode == "subtitle"


def test_local_config_is_not_merged_with_config_toml(tmp_path: Path, monkeypatch):
    monkeypatch.delenv("BILI_TEXT_CONFIG", raising=False)
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    (tmp_path / "config.local.toml").write_text('[general]\nmode = "whisper"\n', encoding="utf-8")
    (tmp_path / "config.toml").write_text(
        '[general]\nmode = "subtitle"\nfilename = "{title}"\n', encoding="utf-8"
    )
    cfg = load_config(cwd=tmp_path)
    assert cfg.general.mode == "whisper"
    assert cfg.general.filename == "{bvid}"
