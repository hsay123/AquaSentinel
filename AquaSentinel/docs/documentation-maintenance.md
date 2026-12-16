# Documentation Maintenance

## When to update docs

Update docs in the same change when you:
- add/rename an API endpoint or query parameter
- change setup commands, ports, or env vars
- change data schema, cache layout, or key fields
- change anomaly/prediction semantics or thresholds
- change demo steps or referenced dates/zones

## Source of truth

- Commands/paths: verify against the working tree.
- API behavior: verify against routers and running `/docs` when possible.
- Metrics: only quote measured values from the current artifact/run; do not carry stale numbers forward.
- Data claims: distinguish "real observed cache" from "derived" and "not available".

## Style

- Prefer short, task-oriented sections.
- Use exact command lines.
- State caveats next to claims (especially prediction/event-detection claims).
- Avoid marketing language that implies certainty the data does not support.

## Doc map

Keep [docs/README.md](README.md) in sync when adding/removing doc files.
