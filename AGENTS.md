# 3BP Agent Guide

3BP is a three-body multi-agent orchestration cockpit and 3D orbital telemetry visualizer.

## Desktop-only scope

Develop and review 3BP for desktop computers only. Use desktop viewports and mouse and keyboard workflows for visual acceptance. Leave existing phone-specific behavior alone unless the user explicitly requests a change.

## Three-step onboarding

For a one-line setup request, follow [the guide](docs/AGENT_START.md) and
[short interview](docs/WORKFLOW_INTERVIEW.md). Never request a longer prompt.

1. Run `python3 -m tribody probe --json` before writing. Never infer a plan from file presence.
2. Ask once for Gemini and Codex tiers (Plus/Pro). Keep approval defaults.
   Codex Pro automatically gets Astra 6.3. Only Plus chooses Sol (6.2, quota saver)
   or Astra 6.3 (contract and visual/media checks).
3. Run `python3 -m tribody configure` with the answers, generate workspace rules,
   run `python3 scripts/verify_setup.py`, launch and check the live Cockpit.
   Enable Antigravity sync only on opt-in. Close with four lines covering automatic
   routing, explicit 3BP requests, Opus by stage or `--priority critical`, and verified URLs.

Gemini 4 Neon in Antigravity always handles user dialogue and verifies execution.
Reserve Claude Opus for `visual_or_tone`, `major_plan_fork`, `rework_arbitration`
via <=3KB text briefs. Never assign routine coding, debugging or raw repo reads.

## Repository Boundaries

- Runtime state lives in `data/` (or `$TRIBODY_HOME`) and is gitignored. Never commit personal logs, credentials, or local workspace paths.
- Keep synthetic demo data (`--demo`) clearly separated from live telemetry. Never present demo numbers as live measurements.
- Run `python3 -m unittest discover -s tests`, `python3 scripts/verify_setup.py`, and `python3 scripts/privacy_audit.py` before pushing changes.
