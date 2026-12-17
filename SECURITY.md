# Security Policy

## Supported versions

Only the latest commit on `main` is supported. Older commits are not patched.

## Reporting a vulnerability

Please open a private advisory or contact the repository owner directly. Do
not post credentials, API keys, or chat-archive contents in public issues.

## Secure-by-default commitments for this public repo

- No secrets, API keys, tokens, or passwords are committed to source.
- No machine-specific paths, usernames, or hostnames are hardcoded; every path
  resolves from the `UCR_ROOT` environment variable (default `$HOME/...`) or an
  explicit tool argument.
- Local services (Qdrant `localhost:6333`, Ollama `localhost:11434`) are used
  only; no remote endpoints are baked in.
- `.env`, `venv/`, `__pycache__/`, `*.egg-info`, and OS metadata are gitignored.

## Before you contribute

Run a secrets scan over your diff (e.g. `gitleaks`, `truffleHog`, or
`git secrets`) and confirm no absolute paths containing your home directory or
username appear in any file you touch.
