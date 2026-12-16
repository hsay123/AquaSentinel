# Security & Secrets

## Secrets that must never be committed

- `.env` files (root or app-level)
- GEE service account JSON keys (`*.json` key files)
- Any API keys/tokens (Groq, etc.)

The repo `.gitignore` ignores `.env`, `secrets/`, and common key filename patterns. Keep it that way.

## GEE service account key handling

- Store the key at the path referenced by `GEE_SERVICE_ACCOUNT_KEY_PATH` (default example: `./secrets/gee-key.json`).
- Restrict file permissions where possible:
  ```bash
  chmod 600 secrets/gee-key.json
  ```
- Do not paste keys into chat, issues, tickets, or screenshots.
- Rotate/revoke keys if exposed.

## Configuration

- Copy `.env.example` to `.env` and fill values locally.
- `GROQ_API_KEY` is optional; without it, explanations fall back to templates.
- Treat logs as potentially sensitive; avoid logging secrets.

## Safe operational posture

- Use cached demo mode for public demos when possible.
- Only enable live GEE ingest when credentials are configured and needed.
- Do not commit generated `data/` artifacts unless explicitly intended (most are derived/regenerable and ignored).
