"""Tests for pending commit approval requests."""

from __future__ import annotations

from pathlib import Path

import pytest

from ductor_bot.commit_requests import (
    COMMIT_AUTHOR_EMAIL,
    COMMIT_AUTHOR_NAME,
    CommitRequestError,
    cancel_commit_request,
    confirm_commit_request,
    create_commit_request,
    parse_commit_callback,
)


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()
    import subprocess

    subprocess.run(["git", "-C", str(repo), "init"], check=True, capture_output=True)
    subprocess.run(
        [
            "git",
            "-C",
            str(repo),
            "-c",
            "commit.gpgsign=false",
            "-c",
            "user.name=Tester",
            "-c",
            "user.email=tester@example.com",
            "commit",
            "--allow-empty",
            "-m",
            "init",
        ],
        check=True,
        capture_output=True,
    )
    return repo


def test_parse_commit_callback() -> None:
    assert parse_commit_callback("cc:abc123:Confirm Commit") == ("abc123", "confirm commit")
    assert parse_commit_callback("invalid") is None


def test_create_commit_request_requires_changes(tmp_path: Path, repo: Path) -> None:
    with pytest.raises(CommitRequestError, match="No pending repository changes"):
        create_commit_request(
            tmp_path / "commit_requests.json",
            chat_id=1,
            repo_path=repo,
            summary="Update",
            tests_summary="pytest ok",
        )


def test_create_and_cancel_commit_request(tmp_path: Path, repo: Path) -> None:
    (repo / "file.txt").write_text("hello", encoding="utf-8")
    store = tmp_path / "commit_requests.json"
    request = create_commit_request(
        store,
        chat_id=1,
        repo_path=repo,
        summary="Update text file",
        tests_summary="pytest tests/x.py -q (passed)",
    )
    assert request.status == "pending"

    cancelled = cancel_commit_request(store, request.id, chat_id=1)
    assert cancelled.status == "cancelled"


def test_confirm_commit_request_creates_git_commit(tmp_path: Path, repo: Path) -> None:
    (repo / "file.txt").write_text("hello", encoding="utf-8")
    store = tmp_path / "commit_requests.json"
    request = create_commit_request(
        store,
        chat_id=1,
        repo_path=repo,
        summary="Add greeting file",
        tests_summary="pytest tests/example.py -q (passed)",
    )

    confirmed = confirm_commit_request(store, request.id, chat_id=1)

    assert confirmed.status == "committed"
    assert confirmed.commit_sha

    import subprocess

    author_name = subprocess.run(
        ["git", "-C", str(repo), "log", "-1", "--pretty=%an"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    author_email = subprocess.run(
        ["git", "-C", str(repo), "log", "-1", "--pretty=%ae"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    assert author_name == COMMIT_AUTHOR_NAME
    assert author_email == COMMIT_AUTHOR_EMAIL


def test_confirm_rejects_if_worktree_changed_after_request(tmp_path: Path, repo: Path) -> None:
    file_path = repo / "file.txt"
    file_path.write_text("hello", encoding="utf-8")
    store = tmp_path / "commit_requests.json"
    request = create_commit_request(
        store,
        chat_id=1,
        repo_path=repo,
        summary="Add greeting file",
        tests_summary="pytest ok",
    )
    file_path.write_text("mutated", encoding="utf-8")

    with pytest.raises(CommitRequestError, match="Working tree changed"):
        confirm_commit_request(store, request.id, chat_id=1)
