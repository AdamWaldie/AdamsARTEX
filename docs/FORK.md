# AdamsARTEX — the ARTEX-Ultra fork, documented

This repository is a **fork of ARTEX-Ultra** (Go backend + Next.js frontend, AGPL-3.0)
with the **AdamsARTEX arsenal folded in natively**. Where the original kit was a Python
installer that pushed assets into a separate ARTEX install over the HTTP API, this fork
vendors ARTEX-Ultra's full source and **seeds the arsenal at startup** so a fresh boot
already has the skills, tools, rules and MCP presets, correctly gated.

- **Base:** ARTEX-Ultra, vendored (Go module `github.com/Autumn-27/artex`).
- **Licence:** AGPL-3.0-or-later (the combined work). See [`NOTICE`](../NOTICE) and
  [`THIRD_PARTY_NOTICES.md`](../THIRD_PARTY_NOTICES.md).
- **Branch:** `ultra-fork-hcysqh`.
- **Scope:** authorized, in-scope security testing only.

> The companion document [`ULTRA_INTEGRATION.md`](ULTRA_INTEGRATION.md) is the original
> compatibility audit of the **external-overlay** path (installer against a stock ARTEX).
> Several gaps it describes (§4, §5) are **closed natively in this fork** — this document
> is the source of truth for the fork itself.

## What ships built-in

| Asset | Count | Seeded by | Gating / default |
|---|---|---|---|
| Offensive skills | 59 (+3 Ultra) | per-agent visibility seed | **strict per-agent curation**, each agent's listing under norma's 8000-char budget |
| Custom tools | 29 | `//go:embed` + startup seed | `system=false`, bound to the agents each tool declares |
| Intercept rules | 6 `[Adam]` | startup seed | priorities 70–72 (below Ultra's built-in denies at 80/100) |
| Guard tool-config | 29 keys | startup seed | arsenal tool keys merged into `intercept_enabled_tools` alongside Ultra's defaults |
| MCP presets | 12 | startup seed | **disabled** by default; operator configures/enables |

## How the seeding works (phases)

Each phase is a self-contained, buildable commit. All seeds are **insert-if-absent** and
gated by a one-time settings flag, so an operator's later edit, disable or delete is **not
resurrected** on restart.

- **Phase 0 — vendor.** ARTEX-Ultra merged in with unrelated history preserved, so a future
  `git merge ultra/main` can still pull upstream fixes. `LICENSE` became AGPL-3.0.
- **Phase 1 — skills built-in.** `db.builtinSkillVisibility` (`db/db.go`) binds each skill to
  its default agents; the files already live in `skills/` and load from disk. Curated per
  agent so descriptions stay intact under the 8 KB budget (`pentest` 7460, `worker` 3335,
  `planner` 2501, `retester` 2347, `mainagent` 1359, `goals` 586, `auto` 55). Specialist
  skills (reverse-eng, mobile, firmware, hardware, radio, forensics, malware, red-team/C2
  infra, deep AD) ship **off** by default — enable per engagement. The seed re-runs after the
  finding-retester agent is created so its bindings land on first boot.
- **Phase 2 — custom tools.** Root package `artex` (`embed.go`) embeds `custom-tools/*.json`;
  `server.seedArsenalTools` parses each into `db.Tool` and inserts it
  (`db.SeedCustomToolIfAbsent`), gated by `arsenal_custom_tools_v1`.
- **Phase 3 — intercept rules + guard.** `server.seedArsenalInterceptRules` seeds the 6 rules
  (`db.SeedInterceptRuleIfAbsent`, gated by `arsenal_intercept_rules_v1`);
  `server.seedArsenalToolConfig` merges the 29 tool keys into `intercept_enabled_tools`
  (gated by `arsenal_tool_config_v1`) so custom tools enter the intercept/guard/honeypot path.
- **Phase 4 — MCP presets.** `server.seedArsenalMCP` seeds the 12 presets disabled
  (`db.SeedMCPIfAbsent`, gated by `arsenal_mcp_presets_v1`). Disabled presets are not
  connected at boot, so a missing binary/host causes no startup error.
- **Phase 5 — script-tool traffic recording.** *No Ultra patch was needed.* norma already sets
  `ToolContext.Env` to the worker's `BashEnv` (= `proxyEnv(proxyAddr, caCert)`) for **every**
  tool, and `runScriptTool` forwards it into `execPython`, so when traffic capture is on a
  `urllib`/`requests` script tool routes through the recording MITM and trusts its CA. Verified
  and locked by `server/script_proxy_test.go`.
- **Phase 6 — image/deployment.** `Dockerfile` installs `sqlmap` (apt) and fetches
  `ffuf`/`httpx`/`nuclei`/`subfinder` release binaries; bakes a minimal `/opt/wordlists`;
  copies `c2/` to `/opt/artex-c2` for the (disabled) c2-adapters preset. `docker-compose.yml`
  adds `extra_hosts: host.docker.internal:host-gateway` for the http/sse presets on Linux.

## Verification status

### `make verify` — end-to-end runtime proof (recommended)

```sh
make verify          # needs docker + go; manages its own throwaway Postgres
```

This is the one command that proves the fork's core claim. It spins up a throwaway
`postgres:16-alpine`, then (see `scripts/verify-runtime.sh` for the full rationale):

1. **Content** — runs `TestArsenalSeedIntegration` (key-level: every embedded tool, rule
   and MCP preset lands).
2. **Wiring** — boots the real `cmd/artex` binary from an *empty* database and confirms the
   four `[arsenal]` seed lines appear, with no panic, and the HTTP API answers.
3. **Persisted** — queries the database: custom tools == `custom-tools/*.json` shipped,
   every MCP preset disabled, all four one-time seed flags set, and strict curation applied
   (the `pentest` agent sees far fewer skills than exist on disk).
4. **Idempotent + operator-safe** — deletes one arsenal tool, reboots, and confirms the
   second boot does *not* re-seed and does *not* resurrect the deleted tool.

It cleans up the container and temp files on exit and never touches your working tree.

### Lower-level checks (run against Go 1.27)

- `make build` / `make test` — `go build ./...`, `go vet ./...`, and unit tests (embed
  counts, per-agent skill budget, the Phase 5 `TestExecPythonHonorsProxyEnv` proxy invariant);
  DB-backed tests skip themselves without `ARTEX_PG_DSN`.
- `make test-db` — DB integration tests against an `ARTEX_PG_DSN` you provide (what CI's
  `go-db` matrix runs); `make verify` runs the arsenal one for you.
- `make docs-links` — the internal doc link/image/anchor merge gate.
- **Image build is CI-verified, not buildable in a restricted-network sandbox** (it needs
  Debian apt, the GitHub API and raw.githubusercontent.com). Locally confirmed:
  `docker build --check` (no warnings) and `docker compose config`.

## Build & run

The image is **runtime-only** (it embeds a pre-compiled binary — it does not compile Go
inside the image). To build locally:

```sh
cd web && npm run build:static && cd ..
mkdir -p server/webui && cp -r web/out server/webui/dist
CGO_ENABLED=0 GOARCH=amd64 go build -tags embedui -o dist/amd64/artex ./cmd/artex
docker build -t artex:local .
```

Then `docker compose up` (set `POSTGRES_PASSWORD` in `.env`; complete `/setup`). Toggle
traffic capture on if you want script/command-tool egress recorded.

## Operational safety — read before an engagement

- **No false hardening.** In the default `ARTEX_TOOL_SANDBOX=host` mode, tools run as the
  panel's OS user and are **not** sandboxed. Ultra reads none of the kit's `ARTEX_*` hardening
  keys (Landlock/noise/opsec profiles), so those profiles are inert here — do not rely on them
  for isolation. The one real knob is `ARTEX_TOOL_SANDBOX=sandbox` (bubblewrap), which also
  **disables stdio MCPs** (10 of the 12 presets). Document the trade-off; don't fake it.
- **Traffic recording** covers HTTP-client script tools (`urllib`/`requests`) once capture is
  on (Phase 5). Raw-socket tools (e.g. `tls_inspect`) are not HTTP clients, so an HTTP MITM
  cannot capture them — by design.
- **AGPL §13.** Modifying this combined work and hosting it for others triggers the source-offer
  obligation. Get your own legal review before hosting it for colleagues or customers.

## Keeping the fork current

This fork pulls upstream changes from `markmini1234/ARTEX-Ultra` (ARTEX Ultra), re-verifies the
arsenal with `make verify`, and publishes its own releases — and deployments self-update from
**this** fork (`AdamWaldie/AdamsARTEX`), not upstream. The full loop (remotes, sync, release,
self-update, and the image dry-run) is in [FORK-MAINTENANCE.md](FORK-MAINTENANCE.md).

## The installer is now secondary

`scripts/artex_kit.py` remains as an **optional** way to apply the MIT-origin arsenal assets to
a **separate, unmodified ARTEX checkout** over the HTTP API (it was made Ultra-aware in the
Stage C work). Its `sync-*`/seed paths are redundant for this fork — the fork seeds natively —
but still valid against an external install. For this repository, prefer the built-in seeding.
