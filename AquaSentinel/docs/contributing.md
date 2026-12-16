# Contributing

## Scope

Keep changes small, evidence-based, and consistent with the project's data-honesty constraints.

## Before changing code

- Read [../README.md](../README.md), [../architecture.md](../architecture.md), and relevant pipeline modules.
- Do not introduce synthetic/mock satellite data into runtime/demo paths.
- Do not make alert/explanation wording claim contaminants or health risk without evidence.

## Local workflow

```bash
cd /path/to/AquaSentinell/AquaSentinel
source venv/bin/activate
venv/bin/python -m pytest backend/tests/ -q
```

## Pull requests / commits

- Use focused commits with clear messages.
- Include tests for behavior changes when practical.
- Update docs when commands, API behavior, or data semantics change.
- Call out any data-affecting change (schema, cache format, baseline logic, thresholds).

## Documentation changes

- Keep docs factual and tied to real commands/paths.
- If a claim depends on cached data coverage, label it as cache-specific.
- See [documentation-maintenance.md](documentation-maintenance.md).
