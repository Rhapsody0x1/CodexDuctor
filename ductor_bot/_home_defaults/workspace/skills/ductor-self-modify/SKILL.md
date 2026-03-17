---
name: ductor-self-modify
description: Use when the user explicitly asks Codex to modify the ductor framework itself in the shared source repository, especially in compose deployment, and the workflow must include targeted tests plus a pending commit approval request.
---

# ductor-self-modify

Use this skill only when the user explicitly wants changes to ductor itself, not just files under `~/.ductor/workspace/`.

## Source repo

- The shared ductor repository is mounted at `$DUCTOR_SOURCE_REPO`.
- In compose deployment this is typically `/workspace/repo`.
- Edit files in that repository directly.

## Required workflow

1. Confirm the requested change belongs to ductor framework code.
2. Inspect the current implementation before editing.
3. Make the code changes in the shared repository.
4. Run targeted tests or checks relevant to the change.
5. If tests pass and the change is ready for review, create a pending commit request:

```bash
python3 tools/agent_tools/request_repo_commit.py \
  --summary "short human summary" \
  --tests "exact test/check summary"
```

6. Do not run `git commit` directly for ductor self-modification unless the framework's approval callback has already confirmed it.

## Restart vs rebuild

- If only source files changed, tell the user `/restart` is enough after commit.
- If `pyproject.toml`, `Dockerfile.app`, `Dockerfile.sandbox`, or `compose.yaml` changed, tell the user a rebuild is required:

```bash
docker compose up -d --build
```

## Safety rules

- Do not modify ductor unless the user asked for it explicitly.
- Do not push commits automatically.
- Keep commit summaries short and human-readable.
- The `--tests` summary should name the commands you actually ran and whether they passed.
