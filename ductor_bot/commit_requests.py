"""Pending ductor source commit requests and approval actions."""

from __future__ import annotations

import hashlib
import secrets
import subprocess
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path

from ductor_bot.infra.json_store import atomic_json_save, load_json

COMMIT_REQUEST_PREFIX = "cc:"
COMMIT_AUTHOR_NAME = "Codex Bot"
COMMIT_AUTHOR_EMAIL = "codex@local"


@dataclass(slots=True)
class CommitRequest:
    """Stored approval request for a ductor source repo commit."""

    id: str
    chat_id: int
    repo_path: str
    summary: str
    tests_summary: str
    restart_hint: str
    base_rev: str
    snapshot_hash: str
    diff_stat: str
    status: str = "pending"
    created_at: str = ""
    commit_sha: str = ""


class CommitRequestError(RuntimeError):
    """Raised when a commit request is missing or invalid."""


def parse_commit_callback(data: str) -> tuple[str, str] | None:
    """Parse ``cc:<request_id>:<action>`` callback data."""
    if not data.startswith(COMMIT_REQUEST_PREFIX):
        return None
    parts = data.split(":", 2)
    if len(parts) != 3 or not parts[1] or not parts[2]:
        return None
    return parts[1], parts[2].strip().lower()


def create_commit_request(
    store_path: Path,
    *,
    chat_id: int,
    repo_path: Path,
    summary: str,
    tests_summary: str,
) -> CommitRequest:
    """Create and persist a new pending request for the current repo diff."""
    repo = repo_path.resolve()
    _ensure_repo(repo)
    clean_summary = summary.strip()
    clean_tests = tests_summary.strip()
    if not clean_summary:
        msg = "Commit request summary is required."
        raise CommitRequestError(msg)
    if not clean_tests:
        msg = "Test summary is required."
        raise CommitRequestError(msg)

    status_output = _git(repo, "status", "--porcelain=v1", "--untracked-files=all")
    if not status_output.strip():
        msg = "No pending repository changes to request for commit."
        raise CommitRequestError(msg)

    request = CommitRequest(
        id=secrets.token_hex(4),
        chat_id=chat_id,
        repo_path=str(repo),
        summary=clean_summary,
        tests_summary=clean_tests,
        restart_hint=_restart_hint(repo),
        base_rev=_git(repo, "rev-parse", "HEAD").strip(),
        snapshot_hash=_snapshot_hash(repo),
        diff_stat=_git(repo, "diff", "--stat", "HEAD", "--"),
        created_at=datetime.now(UTC).isoformat(),
    )
    requests = _load_requests(store_path)
    requests[request.id] = request
    _save_requests(store_path, requests)
    return request


def cancel_commit_request(store_path: Path, request_id: str, *, chat_id: int) -> CommitRequest:
    """Mark a pending request as cancelled."""
    requests = _load_requests(store_path)
    req = requests.get(request_id)
    if req is None:
        msg = f"Commit request '{request_id}' not found."
        raise CommitRequestError(msg)
    if req.chat_id != chat_id:
        msg = "Commit request does not belong to this chat."
        raise CommitRequestError(msg)
    if req.status != "pending":
        msg = f"Commit request is already {req.status}."
        raise CommitRequestError(msg)
    req.status = "cancelled"
    requests[request_id] = req
    _save_requests(store_path, requests)
    return req


def confirm_commit_request(store_path: Path, request_id: str, *, chat_id: int) -> CommitRequest:
    """Commit the approved repo changes using the fixed Codex identity."""
    requests = _load_requests(store_path)
    req = requests.get(request_id)
    if req is None:
        msg = f"Commit request '{request_id}' not found."
        raise CommitRequestError(msg)
    if req.chat_id != chat_id:
        msg = "Commit request does not belong to this chat."
        raise CommitRequestError(msg)
    if req.status != "pending":
        msg = f"Commit request is already {req.status}."
        raise CommitRequestError(msg)

    repo = Path(req.repo_path)
    _ensure_repo(repo)
    current_hash = _snapshot_hash(repo)
    if current_hash != req.snapshot_hash:
        msg = "Working tree changed after approval request. Create a new commit request."
        raise CommitRequestError(msg)

    _git(repo, "add", "-A")
    has_staged = _git_result(repo, "diff", "--cached", "--quiet", check=False).returncode != 0
    if not has_staged:
        msg = "No staged changes to commit."
        raise CommitRequestError(msg)

    subject = _commit_subject(req.summary)
    body = (
        f"Approved via ductor commit request {req.id}.\n\n"
        f"Tests:\n{req.tests_summary}\n\n"
        f"Restart hint: {req.restart_hint}"
    )
    _git(
        repo,
        "-c",
        "commit.gpgsign=false",
        "-c",
        f"user.name={COMMIT_AUTHOR_NAME}",
        "-c",
        f"user.email={COMMIT_AUTHOR_EMAIL}",
        "commit",
        "-m",
        subject,
        "-m",
        body,
    )
    req.status = "committed"
    req.commit_sha = _git(repo, "rev-parse", "HEAD").strip()
    requests[request_id] = req
    _save_requests(store_path, requests)
    return req


def render_commit_request_message(request: CommitRequest) -> str:
    """Render the request message shown to the user in Telegram."""
    stat = request.diff_stat.strip() or "_No diff stat available._"
    return (
        f"**Commit Request `{request.id}`**\n\n"
        f"Summary: {request.summary}\n\n"
        f"Tests:\n{request.tests_summary}\n\n"
        f"Restart: {request.restart_hint}\n\n"
        f"{stat}\n\n"
        f"<commit-request:{request.id}>\n"
        "[button:Confirm Commit] [button:Cancel]"
    )


def _load_requests(path: Path) -> dict[str, CommitRequest]:
    raw = load_json(path) or {}
    entries = raw.get("requests", []) if isinstance(raw, dict) else []
    out: dict[str, CommitRequest] = {}
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        req = CommitRequest(**entry)
        out[req.id] = req
    return out


def _save_requests(path: Path, requests: dict[str, CommitRequest]) -> None:
    atomic_json_save(path, {"requests": [asdict(req) for req in requests.values()]})


def _ensure_repo(repo: Path) -> None:
    if not repo.is_dir():
        msg = f"Repository path does not exist: {repo}"
        raise CommitRequestError(msg)
    if _git_result(repo, "rev-parse", "--git-dir", check=False).returncode != 0:
        msg = f"Not a Git repository: {repo}"
        raise CommitRequestError(msg)


def _git(repo: Path, *args: str) -> str:
    return _git_result(repo, *args, check=True).stdout


def _git_result(repo: Path, *args: str, check: bool) -> subprocess.CompletedProcess[str]:
    result = subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True,
        text=True,
        check=False,
    )
    if check and result.returncode != 0:
        stderr = result.stderr.strip() or result.stdout.strip() or "git command failed"
        raise CommitRequestError(stderr)
    return result


def _snapshot_hash(repo: Path) -> str:
    status = _git(repo, "status", "--porcelain=v1", "--untracked-files=all")
    digest = hashlib.sha256(status.encode())
    changed_files = sorted(_parse_changed_files(status))
    for rel_path in changed_files:
        digest.update(rel_path.encode())
        file_path = repo / rel_path
        if file_path.exists() and file_path.is_file():
            digest.update(file_path.read_bytes())
        else:
            digest.update(b"<missing>")
    return digest.hexdigest()


def _parse_changed_files(status: str) -> set[str]:
    files: set[str] = set()
    for line in status.splitlines():
        if len(line) < 4:
            continue
        payload = line[3:]
        if " -> " in payload:
            old_path, new_path = payload.split(" -> ", 1)
            files.add(old_path.strip())
            files.add(new_path.strip())
        else:
            files.add(payload.strip())
    return {path for path in files if path}


def _restart_hint(repo: Path) -> str:
    changed = _parse_changed_files(_git(repo, "status", "--porcelain=v1", "--untracked-files=all"))
    heavyweight = {
        "pyproject.toml",
        "Dockerfile.app",
        "Dockerfile.sandbox",
        "compose.yaml",
        "compose.yml",
        "docker-compose.yml",
    }
    if any(path in heavyweight or path.startswith(".github/") for path in changed):
        return "Rebuild may be required (`docker compose up --build -d`)."
    return "A normal `/restart` is enough after commit."


def _commit_subject(summary: str) -> str:
    subject = summary.strip().splitlines()[0]
    if len(subject) <= 72:
        return subject
    return f"{subject[:69]}..."
