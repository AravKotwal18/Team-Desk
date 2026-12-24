"""Validate GitHub Actions CI workflow configuration."""

from __future__ import annotations

from pathlib import Path

import yaml


def test_ci_workflow_valid_and_least_privilege() -> None:
    workflow_path = Path(__file__).resolve().parent.parent / ".github" / "workflows" / "ci.yml"
    assert workflow_path.is_file()
    data = yaml.safe_load(workflow_path.read_text(encoding="utf-8"))
    assert isinstance(data, dict)

    # PyYAML 1.1 parses bare `on` key as boolean True.
    triggers = data.get("on", data.get(True))
    assert "push" in triggers
    assert "pull_request" in triggers

    assert data.get("permissions") == {"contents": "read"}

    versions = data["jobs"]["test"]["strategy"]["matrix"]["python-version"]
    assert versions == ["3.11", "3.12", "3.13"]
