# What AdamsARTEX adds

**AdamsARTEX** is a fork of [ARTEX Ultra](https://github.com/markmini1234/ARTEX-Ultra)
with the AdamsARTEX offensive arsenal folded in **natively**. Where the original kit
was a Python installer that pushed assets into a separate ARTEX install over the HTTP
API, this fork vendors ARTEX Ultra's full source and **seeds the arsenal at startup**,
so a fresh boot already has the skills, tools, rules and MCP presets, each correctly
gated.

This page is the overview of what the merged edition adds on top of the base platform.
For the base platform's own self-defending runtime (threat-intel hub, runtime guard,
audit timeline, RBAC, signed releases), see the main [README](../README.md#what-ultra-adds).

## The arsenal at a glance

| Arsenal | Count | Default | Details |
| --- | --- | --- | --- |
| Offensive skills | 59 | curated per agent; specialist skills ship off until enabled per engagement | [Skills](SKILLS.md) |
| Custom tools | 29 | bound to each tool's declared agents | [Custom Tools](CUSTOM_TOOLS.md) |
| MCP presets | 12 | **disabled** — the operator enables per engagement | [MCP Integrations](MCP.md) |
| Intercept hardening rules | 6 `[Adam]` | priorities 70–72, below Ultra's built-in denies | [arsenal-intercept-rules.json](../rules/arsenal-intercept-rules.json) |

Counts are authoritative in [`../manifest.json`](../manifest.json) and verified at build
time by `make verify`.

## Beyond the tables

- **C2 adapters** — Sliver, Adaptix, Cobalt Strike and a generic HTTP bridge, with a
  CLI, an MCP server and an audit ledger. See [c2/README.md](../c2/README.md) and the
  `c2-operations` skill.
- **Redirector / tunnel** — an execution hop in front of the target (direct MCP + HTTP,
  or a reverse long-poll tunnel via relay) with server-side output filtering to cut
  latency and tokens. See [redirector/README.md](../redirector/README.md) and
  [Redirector](REDIRECTOR.md).
- **Decoy / honeypot detection** — ArtexPot-style trap detection via the `decoy_detect`
  tool, a dedicated skill and an OPSEC profile. See
  [OPSEC & Decoy Detection](OPSEC-DECOYS.md).
- **Stealth / fingerprint control** — a low-fingerprint baseline and the limits of it.
  See [Stealth & Fingerprint Control](STEALTH.md).

## How the seeding works

The arsenal ships from committed assets and is seeded at startup in self-contained,
idempotent phases. Every seed is **insert-if-absent** and gated by a one-time settings
flag, so an operator's later edit, disable or delete is **not** resurrected on restart:

1. **Skills** — each skill is bound to its default agents through per-agent visibility;
   the files live in `skills/` and load from disk. Sets are curated so each agent's
   listing stays within the runtime's skill-listing budget.
2. **Custom tools** — embedded from `custom-tools/*.json` and inserted at boot.
3. **Intercept rules + guard** — the 6 `[Adam]` rules are seeded and the custom-tool
   keys are merged into the intercept/guard path.
4. **MCP presets** — the 12 presets are seeded **disabled**, so a missing binary or host
   causes no startup error.
5. **Image / deployment** — the Docker image bakes in the CLI tools and wordlists the
   arsenal's tools need.

The full phase-by-phase build, the verification steps (`make verify`) and the
operational-safety notes are in [The Fork](FORK.md). How the fork tracks upstream and
ships releases is in [Fork Maintenance](FORK-MAINTENANCE.md).

> **Authorized, in-scope security testing only.** Seeding the arsenal does not grant
> authorization and does not bypass ARTEX scope, target-gate or approval controls.
