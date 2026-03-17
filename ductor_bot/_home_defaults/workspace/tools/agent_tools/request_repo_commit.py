#!/usr/bin/env python3
"""Create a pending commit approval request for the shared ductor source repo."""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path


def _bootstrap_repo_imports() -> None:
    framework_root = os.environ.get("DUCTOR_FRAMEWORK_ROOT", "").strip() or os.environ.get(
        "DUCTOR_SOURCE_REPO", ""
    ).strip()
    if framework_root:
        sys.path.insert(0, framework_root)


def main() -> int:
    _bootstrap_repo_imports()

    from ductor_bot.commit_requests import (
        CommitRequestError,
        create_commit_request,
        render_commit_request_message,
    )
    from ductor_bot.workspace.paths import resolve_paths

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--summary", required=True, help="Short human summary for the commit")
    parser.add_argument(
        "--tests",
        required=True,
        help="Short test/check summary to show in the approval message",
    )
    parser.add_argument(
        "--repo",
        default=os.environ.get("DUCTOR_SOURCE_REPO", ""),
        help="Source repository path (defaults to $DUCTOR_SOURCE_REPO)",
    )
    args = parser.parse_args()

    repo = Path(args.repo).expanduser() if args.repo else None
    if repo is None or not str(repo):
        print("DUCTOR_SOURCE_REPO is not configured.", file=sys.stderr)
        return 1

    chat_id = int(os.environ.get("DUCTOR_CHAT_ID", "0") or "0")
    paths = resolve_paths(ductor_home=os.environ.get("DUCTOR_HOME"))
    try:
        request = create_commit_request(
            paths.commit_requests_path,
            chat_id=chat_id,
            repo_path=repo,
            summary=args.summary,
            tests_summary=args.tests,
        )
    except CommitRequestError as exc:
        print(str(exc), file=sys.stderr)
        return 1

    print(render_commit_request_message(request))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
