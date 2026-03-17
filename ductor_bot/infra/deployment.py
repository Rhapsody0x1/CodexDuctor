"""Deployment mode and compose runtime helpers."""

from __future__ import annotations

import os
from pathlib import Path

DUCTOR_DEPLOYMENT_ENV = "DUCTOR_DEPLOYMENT"
DUCTOR_SANDBOX_CONTAINER_ENV = "DUCTOR_SANDBOX_CONTAINER"
DUCTOR_SOURCE_REPO_ENV = "DUCTOR_SOURCE_REPO"

DEPLOYMENT_HOST = "host"
DEPLOYMENT_COMPOSE = "compose"


def deployment_mode() -> str:
    """Return the current deployment mode."""
    mode = os.environ.get(DUCTOR_DEPLOYMENT_ENV, "").strip().lower()
    return DEPLOYMENT_COMPOSE if mode == DEPLOYMENT_COMPOSE else DEPLOYMENT_HOST


def is_compose_deployment() -> bool:
    """Return True when running under the compose deployment."""
    return deployment_mode() == DEPLOYMENT_COMPOSE


def sandbox_container_name(*, fallback: str = "") -> str:
    """Return the compose sandbox container name when configured."""
    name = os.environ.get(DUCTOR_SANDBOX_CONTAINER_ENV, "").strip()
    return name or fallback


def source_repo_path() -> Path | None:
    """Return the configured shared source repo path, if present."""
    raw = os.environ.get(DUCTOR_SOURCE_REPO_ENV, "").strip()
    if not raw:
        return None
    return Path(raw).expanduser()


def source_repo_status() -> tuple[str, bool, bool]:
    """Return ``(path, exists, writable)`` for the shared source repo."""
    repo = source_repo_path()
    if repo is None:
        return "", False, False
    exists = repo.exists()
    writable = os.access(repo, os.W_OK) if exists else False
    return str(repo), exists, writable
