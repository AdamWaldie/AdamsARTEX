# Fork maintenance — keeping AdamsARTEX current and shipping updates

This is the operational loop for **AdamWaldie/AdamsARTEX**: how to pull upstream
changes into the fork, re-verify the native arsenal, cut a release, and have
deployments self-update from *this* fork. It is the AdamsARTEX-specific companion to
[`../MAINTAINING.md`](../MAINTAINING.md), which covers the inherited Korean-localization
drift checks and the release-pipeline internals in detail — read that too when a sync
touches UI strings or agent prompts.

## Fork chain and where updates come from

```
AdamWaldie/AdamsARTEX             ← this fork (arsenal folded in natively)
  └─ markmini1234/ARTEX-Ultra     ← ARTEX Ultra — our UPSTREAM (the base we track)
       └─ jiwoochris/artex-global ← global / English edition
            └─ Autumn-27/ARTEX    ← original ARTEX (unreachable since 2026-10)
```

"Keep up to date" means merging **upstream** (`markmini1234/ARTEX-Ultra`, i.e. ARTEX Ultra)
into this fork, then re-applying nothing by hand — the arsenal ships from committed assets,
so a sync is an ordinary merge plus a re-verify.

## Three identity points that must stay in step

The fork publishes and self-updates from its own name. If you move one, move all three:

| Concern | File | Value |
| --- | --- | --- |
| Self-update release source | [`../selfupdate/github.go`](../selfupdate/github.go) (`const Repo`) | `AdamWaldie/AdamsARTEX` |
| Container image namespace | [`../.github/workflows/release.yml`](../.github/workflows/release.yml) (`IMAGE_NAMESPACE`) | `ghcr.io/adamwaldie/adamsartex` |
| Deploy image | [`../docker-compose.yml`](../docker-compose.yml) (`image:`) | `ghcr.io/adamwaldie/adamsartex` |

The self-update source is deliberately hardcoded, not configurable — a configurable
update URL is an RCE channel on a pentest platform.

## 1. One-time: add the upstream remote

```bash
git remote add upstream https://github.com/markmini1234/ARTEX-Ultra
git remote -v   # origin = AdamWaldie/AdamsARTEX, upstream = markmini1234/ARTEX-Ultra
```

## 2. Pull upstream changes into the fork

```bash
git fetch upstream
git log --oneline HEAD..upstream/main        # what's new upstream
git log --name-status HEAD..upstream/main     # which files it touches
```

Merge (or cherry-pick) upstream into your working branch. Then classify the changes with
[`../MAINTAINING.md`](../MAINTAINING.md) §4 — in particular, if the sync touches UI
strings or agent prompts, run the localization drift checks in §5 before committing.

**Arsenal watch-list.** The native fold-in depends on upstream startup and schema staying
shape-compatible. Re-check these if a sync touches them:

- `server/server.go` startup order (the `seedArsenal*` calls must still run on boot),
- `db/` schema for `tools`, `intercept_rules`, `mcp_servers`, `agent_skill_visibility`, `settings`,
- the `norma` skill-listing budget (per-agent curated sets must still fit).

## 3. Re-verify the arsenal — the gate for every sync

```bash
make verify
```

This boots the real binary against a throwaway PostgreSQL and proves the arsenal still
seeds natively, persists, curates per agent, and is idempotent. See
[`../scripts/verify-runtime.sh`](../scripts/verify-runtime.sh). Also run `make test` (and
`make test-db` with a database) and `make docs-links`. **A sync is not done until
`make verify` passes.**

## 4. Verify the runtime image builds (before a release)

The image is only built automatically on a release tag, so test it on demand first:

- `make verify` covers the binary + seeding.
- Run the **image** workflow (`Actions ▸ image ▸ Run workflow`, from
  [`../.github/workflows/image.yml`](../.github/workflows/image.yml)) to build the
  container with no push — this exercises the parts that break in a restricted sandbox:
  apt (incl. `sqlmap`), the ffuf/httpx/nuclei/subfinder release fetches, the wordlist
  pulls, Playwright, and the `COPY` of the binary, `skills/` and `c2/`.

## 5. Cut a fork release

Pushing a `v*` tag runs [`../.github/workflows/release.yml`](../.github/workflows/release.yml),
which builds five-platform binaries + `SHA256SUMS`, creates the GitHub Release, and pushes
the multi-arch image to `ghcr.io/adamwaldie/adamsartex`.

```bash
git tag v0.1.0
git push origin v0.1.0
```

Pushing a tag publishes a public Release, so do it only once the release decision is made.
**After the first release, confirm the GHCR package is public** (GHCR makes new packages
private by default) — otherwise `docker compose pull` fails with an auth error.

## 6. How deployments update

- **Operator-triggered, from the UI.** A running instance checks and applies updates via
  `/api/update/check` and `/api/update/apply`, pulling the latest Release from
  `AdamWaldie/AdamsARTEX`. There is no automatic/background update call.
- The updater downloads the per-platform `artex-<ver>-<os>-<arch>.zip`, verifies it against
  `SHA256SUMS`, stages it, and the start script swaps it in on restart (with rollback if the
  new build fails its smoke test).

So the full loop is: **sync upstream → `make verify` → tag → release.yml publishes →
operators self-update from this fork.**
