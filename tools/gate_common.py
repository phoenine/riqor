#!/usr/bin/env python3
"""Helpers shared by the stage gate and its artifact checks."""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

if __package__ in {None, ""}:
    from paths import workspace_relative
else:
    from .paths import workspace_relative


def _managed_roots(profile: dict[str, Any] | None) -> tuple[str, str]:
    """Return the artifact and knowledge roots the profile declares."""

    artifacts = "outputs"
    knowledge = "knowledge"
    if profile:
        project_id = profile.get("project", {}).get("id")
        if project_id:
            artifacts = workspace_relative(project_id, profile).as_posix()
        else:
            artifacts = str(profile.get("artifacts", {}).get("root") or artifacts)
        knowledge = str(profile.get("knowledge", {}).get("root") or knowledge)
    return artifacts.strip("/"), knowledge.strip("/")


def has_note(state: dict[str, Any], prefix: str) -> bool:
    return any(str(note).startswith(prefix) for note in state.get("notes", []))


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()

