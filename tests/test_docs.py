from __future__ import annotations

import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
README = (ROOT / "README.md").read_text()


def test_readme_has_run_commands_and_architecture_diagram():
    for token in (
        "docker compose up -d",
        "pip install -r requirements.txt",
        "uvicorn app.main:app --workers 3 --port 8001",
        "Redis pub/sub",
        "PostgreSQL",
        "```",
    ):
        assert token in README
    assert "Browser (React" in README
    assert "uvicorn workers" in README


def test_resume_attribution_says_50k_was_measured_on_go():
    assert "50K" in README
    assert "measured on the Go implementation" in README
    assert "not on this Python port" in README


def test_git_remote_is_expected_github_url():
    url = subprocess.check_output(
        ["git", "-C", str(ROOT), "remote", "get-url", "origin"], text=True
    ).strip()
    assert url == "https://github.com/SwavikPatra/Distributed-Real-Time-Chat-Platform-Python.git"
