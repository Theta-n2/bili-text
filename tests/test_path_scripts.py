import os
import subprocess
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
ADD = REPO / "scripts" / "add-to-path.sh"
REMOVE = REPO / "scripts" / "remove-from-path.sh"


def _run(script: Path, home: Path, *args: str) -> subprocess.CompletedProcess:
    env = os.environ.copy()
    env["HOME"] = str(home)
    env.pop("BILI_TEXT_RC_FILE", None)
    return subprocess.run(
        [str(script), *args], capture_output=True, text=True, env=env, check=False
    )


def _path_contains(bashrc: Path, directory: Path) -> bool:
    result = subprocess.run(
        [
            "bash",
            "--noprofile",
            "--norc",
            "-c",
            'source "$1"; case ":$PATH:" in *":$2:"*) exit 0 ;; *) exit 1 ;; esac',
            "_",
            str(bashrc),
            str(directory),
        ],
        env={**os.environ, "PATH": "/usr/bin:/bin"},
        check=False,
    )
    return result.returncode == 0


def test_add_and_remove_path_block(tmp_path: Path):
    home = tmp_path / "home"
    home.mkdir()
    bashrc = home / ".bashrc"
    original = "# keep\nexport FOO=1\n"
    bashrc.write_text(original, encoding="utf-8")
    project = tmp_path / "fake project"
    project.mkdir()
    exe = project / "bili-text"
    exe.write_text("#!/bin/sh\n", encoding="utf-8")
    exe.chmod(0o755)

    result = _run(ADD, home, str(project))
    assert result.returncode == 0, result.stderr
    content = bashrc.read_text(encoding="utf-8")
    assert content.count("# >>> bili-text PATH >>>") == 1
    assert "# keep" in content
    assert _path_contains(bashrc, project)

    result = _run(ADD, home, str(project))
    assert result.returncode == 0, result.stderr
    assert bashrc.read_text(encoding="utf-8").count("# >>> bili-text PATH >>>") == 1

    result = _run(REMOVE, home)
    assert result.returncode == 0, result.stderr
    content = bashrc.read_text(encoding="utf-8")
    assert "# >>> bili-text PATH >>>" not in content
    assert "# keep" in content
    assert "export FOO=1" in content

    result = _run(REMOVE, home)
    assert result.returncode == 0, result.stderr


def test_add_requires_executable(tmp_path: Path):
    home = tmp_path / "home"
    home.mkdir()
    result = _run(ADD, home, str(tmp_path))
    assert result.returncode != 0
