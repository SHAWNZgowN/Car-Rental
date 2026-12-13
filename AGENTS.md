# Agent Guidelines

## Agent skills

### Issue tracker

Issues and specs live in GitHub Issues (`SHAWNZgowN/Car-Rental`) via the `gh` CLI. See `docs/agents/issue-tracker.md`.

### Triage labels

Canonical triage roles mapped 1:1 (`needs-triage`, `needs-info`, `ready-for-agent`, `ready-for-human`, `wontfix`). See `docs/agents/triage-labels.md`.

### Domain docs

Single-context repository (`CONTEXT.md` and `docs/adr/` at repo root). See `docs/agents/domain.md`.

### Render deployment guardrails

Before modifying `config/settings/*`, `build.sh`, `INSTALLED_APPS`, static/Tailwind assets, storage backends, dependencies, or migrations, read `docs/agents/render-deployment.md` and run its verification checks.
