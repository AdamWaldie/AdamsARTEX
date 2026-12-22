# AdamsARTEX kit on ARTEX-Ultra: compatibility assessment and integration plan

Assessed 2026-12-22. Analysis only: no change was made to ARTEX-Ultra.

- **Ultra:** `markmini1234/ARTEX-Ultra` @ `e71b3b3` (2026-12-14). Module `github.com/Autumn-27/artex`, AGPL-3.0.
- **Kit:** this repository, v1.2.0 (`manifest.json`), built against `BaaRai/ARTEX` v0.7.2.
- **Skill runtime:** `Autumn-27/norma` v0.4.4, the version Ultra pins at `go.mod:6`.

Paths below are Ultra source unless prefixed `kit:` or `norma:`. Line numbers are for the commit above.

## Bottom line

Ultra exposes the same HTTP surface the installer talks to, so most of the kit **installs**. But Ultra is not a v0.7.2 descendant. It forked from upstream around v0.4.0 (2026-08-07) and has diverged by about 800 commits. Two of the kit's assumptions break silently:

1. **None of the kit's `ARTEX_*` env keys exist in Ultra.** `apply-env`, `strip-fingerprints` and `audit` write and check keys that Ultra never reads. The kit reports a hardened posture that is not in effect.
2. **Ultra runs tools on the host by default.** Its sandbox is opt-in through a different key (`ARTEX_TOOL_SANDBOX=sandbox`). Turning it on disables stdio MCPs, and 10 of the kit's 12 presets are stdio.

Everything else works as-is or with small installer changes.

## Compatibility matrix

| # | Integration point | Verdict | Evidence in Ultra |
|---|---|---|---|
| 1 | `POST /api/tools/custom`, 409 → `PUT /api/tools/custom/{key}` | **Compatible** | Routes `server/server.go:971-974`. Request body `key, description, schema, agents, enabled, kind, exec, deferred` at `server/customtool.go:34-43` matches kit tool JSON field-for-field. Duplicate key returns 409, success 200 (`server/customtool.go:60-95`), as `kit:scripts/artex_kit.py:446-457` expects. `script` kind is Python only (`server/customtool.go:26-29`). |
| 2 | `GET`/`POST /api/mcp` (list `{"servers":[…]}`, upsert by `id`) | **Compatible** | Routes `server/server.go:978-982`. List shape `server/server_mgmt.go:914-928`. Upsert on `id==0` vs existing, 200 `{"id"}` at `server/server_mgmt.go:930-960`. Decoding is lenient (`server/server_mgmt.go:148`), so the kit's extra `timeout_seconds` is **silently dropped**: `db/config.go:809-820` has no such field. |
| 3 | `GET`/`POST`/`PUT`/`DELETE /api/intercept/rules[/{id}]` | **Compatible schema; needs a higher role** | Routes `server/server.go:1021-1025`. List shape `{"rules":[…]}` at `server/intercept.go:129-143`. Request fields at `server/intercept.go:498-511` are a superset of the kit's (adds optional `expires_at`). Writes need `permSecurityWrite` (`server/rbac.go:99-103`), which role `operator` lacks (`server/rbac.go:65-66`). An "operator JWT" gets **403** on every rule write. Use `security_operator` or above (`server/rbac.go:57-62`). |
| 4 | `GET`/`PUT /api/agents/{key}/visibility` (`{"mcp":[ids],"skill":[names]}`) | **Compatible** | Routes `server/server.go:966-967`. GET returns `{"mcp","skill"}` (`server/server_mgmt.go:771-782`). PUT replaces both MCP and skill sets, 200 `{"ok":true}` (`server/server_mgmt.go:784-806`, `db/config.go:984-1000`). The kit's read-merge-write keeps existing MCP IDs, which is correct because PUT is a full replace. |
| 5 | Auth: Bearer JWT, HS256 | **Compatible** | Bearer header, then `artex_token` cookie, then `?token=` (`server/auth.go:512-520`). Every route except `/api/auth/*` and `/api/health` requires it (`server/auth.go:524-543`). 7-day HS256 tokens (`server/auth.go:120-125`), keyed by HMAC(`jwt.key`, password hash), so **a password change revokes the installer's token** (`server/auth.go:161-175`). |
| 6 | `doctor` probes `/api/health` and `/api/me` | **Needs shim** | `/api/health` exists (`server/server.go:771`). **`/api/me` does not**; Ultra has `/api/auth/me` (`server/server.go:768`, `server/auth.go:547-555`). `doctor` will always warn the token failed. |
| 7 | Checkout detection (`cmd/artex/main.go`, `skills/`, `go.mod`) | **Compatible** | All present. Skills root resolves `ARTEX_SKILL_DIR` → `config.json:skill_dir` → `BaseDir()/skills` (`config/config.go:177-190`). The kit only copies to `<checkout>/skills`: on Ultra a custom `skill_dir` or `ARTEX_SKILL_DIR` sends skills to the wrong place. Docker images bake `skills/` into `/app/skills` at build time (`Dockerfile:40`), so a rebuild or bind mount is needed. |
| 8 | Skill format (agentskills.io `SKILL.md` + `references/`, `${SKILL_DIR}`, `mcps:`) | **Compatible** | Loader reads `<dir>/<name>/SKILL.md` with a real YAML parser (`norma:skill/skill.go:207-243`). Recognised keys: `name, description, license, compatibility, whenToUse, mcps|mcp` (`norma:skill/skill.go:245-256`). `${SKILL_DIR}` expanded at `norma:skill/skill.go:133`. `mcps:` gating at `server/assembly.go:55`. All 29 kit skills use only `name`/`description` plus a few optional keys, so they **load unmodified**. Unknown keys (`allowed-tools`, `metadata`) are ignored, not errors. |
| 9 | Skills that reference platform built-ins | **Needs shim (content)** | Ultra ships only `api-recon`, `playwright-cli`, `scopesentry` (`skills/`). v0.7.2 also shipped `codeaudit`, `third-party-code-review` and 10 more. `kit:skills/code-audit-playbooks/SKILL.md:8` and `kit:skills/end-to-end-pentest/SKILL.md:39` point agents at skills that do not exist on Ultra. |
| 10 | `mcps:` gating of C2/redirector MCPs | **Not used by kit** | No kit skill declares `mcps:`, so `c2-operations` / `redirector-operations` do not gate the `c2-adapters` / `redirector*` MCPs. Their tools are visible to any agent the MCP is visible to. |
| 11 | Agent keys `worker, pentest, mainagent, retester` (+ `auto` in tool `agents`) | **Compatible** | Seeded built-ins: `planner, mainagent, worker, auto, pentest` (`db/db.go:227-245`). `retester` is seeded separately (`db/finding_retests.go:13`, `server/server.go:328`). Default skill visibility seeding only covers `api-recon` (`db/db.go:355`), so kit skills are invisible until `sync-visibility` runs. |
| 12 | Env profile keys (`ARTEX_SANDBOX`, `ARTEX_LANDLOCK`, `ARTEX_UNTRUSTED_BOUNDARY`, `ARTEX_NOISE_PROFILE`, `ARTEX_TARGET_USER_AGENT`, `ARTEX_UPDATE_CHECK`, `ARTEX_SHARED_BROWSER`, `ARTEX_DNSLOG_POLL_INTERVAL`, `ARTEX_ANTIPOLL_REPEAT`, `ARTEX_FAILLOOP_REPEAT`, `ARTEX_SANDBOX_INTERACTIVE_SHELL`, `ARTEX_WORKER_EXTRA_BINDS`) | **Incompatible (all no-ops)** | Not referenced anywhere in Ultra (repo-wide grep; each appears in 4-38 upstream files). The env keys Ultra does read: `ARTEX_CONFIG, ARTEX_LANG, ARTEX_LLM_BASE_URL, ARTEX_LLM_MODEL, ARTEX_LLM_PROXY, ARTEX_LLM_STREAM, ARTEX_PG_DSN, ARTEX_REVIEW_LIVE_CONFIG, ARTEX_SKILL_DIR, ARTEX_BTW_MAX_OUTPUT_TOKENS`, plus `ARTEX_TOOL_SANDBOX` (`security/sandbox/sandbox.go:22`). |
| 13 | Sandbox posture | **Incompatible semantics** | `ARTEX_TOOL_SANDBOX` defaults to `host`. Only the literal `sandbox` enables bubblewrap isolation (`security/sandbox/sandbox.go:22-34`). No Landlock and no runner containers. Kit custom tools (nmap, sqlmap, nuclei…) therefore run **on the panel host** unless this is set. |
| 14 | `config.json` fields the kit strips (`task_user_agents`, `assessment_identification`) | **N/A on Ultra** | Ultra `config.json` has only `database, skill_dir, language` (`config/config.go:30-37`). `strip-fingerprints` config step is a harmless no-op. Its env step is a no-op too (row 12). |
| 15 | MCP transports `stdio` / `http` / `sse` | **Compatible (host mode only for stdio)** | `server/mcpdiscover.go:41-66`. **stdio is refused when `ARTEX_TOOL_SANDBOX=sandbox`** (`server/mcpdiscover.go:47-49`). For http/sse the row's `env` map is sent as HTTP headers (`mcphttp/client.go:7-8`, `server/mcpdiscover.go:56,61`), so the redirector presets' `Authorization` / `X-Redirector-Target` entries work as intended. |
| 16 | MCP runner profiles (`kit:mcps/mcp-profiles.example.json`, task-scoped stdio containers) | **Incompatible** | No runner-profile concept in Ultra (no match for `runner profile` in Go source). `kit:docs/MCP.md:3,22` describes v0.7.2 behaviour that does not exist on Ultra. |
| 17 | Intercept matching semantics | **Compatible** | Rules evaluated `priority DESC, id` (`db/intercept.go:59`). **First enabled match wins** (`intercept/intercept.go:524-566`). `match_type` is `string` (substring) or `regex` (RE2) only, with no argv mode (`server/intercept.go:522-526`, `intercept/intercept.go:568-583`). Timeout fields are carried into the decision. |
| 18 | Priority bands | **Compatible** | Ultra built-ins: destructive / DELETE denies at **80**, destructive system commands at **100**, exfil-pipe deny at 80 but **disabled** (`db/db.go:515-640`). Kit rules at 70-72 sit below every built-in deny, as intended. A built-in deny always beats a kit `ask`. |
| 19 | `[arsenal] Access to server keys or DSN` deny rule | **Needs shim (content)** | It matches `/app/keys/`, `/proc/*/environ`, `ARTEX_PG_DSN`, `ARTEX_SECRET_KEY`. Ultra's real secrets are `jwt.key` in the base dir (`server/auth.go:26,73-80`), `secret.key` in the secretbox dir (`security/secretbox/secretbox.go:23,44`), and the DSN in `config.json` (`config/config.go:19-27`). `ARTEX_SECRET_KEY` and `/app/keys` do not exist on Ultra, so the rule misses the files that matter. |

## Integration plan (least risky first)

**0. Preconditions (no code)**
- Decide the sandbox posture first. It drives step 4. `ARTEX_TOOL_SANDBOX=sandbox` breaks stdio MCPs. `host` (the default) runs every kit tool on the panel host.
- Create a dedicated `security_operator` account for the installer and use its JWT. Expect to re-issue the token after any password change (row 5).
- Run the installer with `--dry-run` first.

**1. Skills: installs as-is.** `install --no-env --no-tools --no-mcp --no-rules --no-visibility`. Confirm skills land in Ultra's actual skill root (row 7), then restart. On Docker, mount or rebuild `/app/skills`.

**2. Skill visibility: installs as-is.** `sync-visibility --agents worker,pentest,mainagent,retester` (add `auto` if wanted). Read-merge-write preserves existing MCP and skill bindings (row 4).

**3. Custom tools: installs as-is, with a host caveat.** `sync-tools`. The schema matches (row 1). The binaries the scripts shell out to must exist where Ultra runs tools: on the host, or inside bubblewrap in sandbox mode.

**4. MCP presets: install, then curate.**
- `sync-mcp` creates all 12 disabled.
- http/sse presets (`burp-mcp`, `redirector`, `redirector-relay`) work in either mode once their `REPLACE_ME` tokens are set.
- stdio presets only work in host mode, and run directly on the panel host with no runner container.
- `timeout_seconds` is ignored.

**5. Intercept rules: installs with the right role.** `sync-rules` with the `security_operator` token from step 0. Then apply the content shim to the keys/DSN rule (row 19). Do it as a local edit to `rules/arsenal-intercept-rules.json`, or add a separate Ultra rule.

**6. Installer changes (kit code, not yet made):**
- a. Detect the platform flavour, for example norma version in `go.mod` or presence of `security/sandbox/`. On Ultra, skip or replace `apply-env`, the env half of `strip-fingerprints`, and `audit`. They currently report a posture that does not exist.
- b. Add an Ultra env profile: `ARTEX_TOOL_SANDBOX=sandbox|host`, `ARTEX_LANG`. Add an Ultra audit that checks `ARTEX_TOOL_SANDBOX` and warns when stdio MCPs are enabled in sandbox mode.
- c. `doctor`: probe `/api/auth/me` and fall back to `/api/me`. Check the returned `role` has security-write before attempting `sync-rules`.
- d. Resolve the skills root the way Ultra does: `ARTEX_SKILL_DIR` → `config.json:skill_dir` → `<checkout>/skills`.
- e. Treat any 2xx as success, not just 200. Ultra returns 200 today, but this hardens against drift.
- f. Add `mcps:` frontmatter to `c2-operations` (`mcps: c2-adapters`) and `redirector-operations` (`mcps: redirector, redirector-relay`), so those MCPs are skill-gated (row 10).
- g. Make skill text conditional on built-ins that Ultra lacks (row 9).

**7. Do not port:** runner profiles (row 16) or Landlock / untrusted-boundary settings (row 12). Ultra has no equivalent. Getting them would mean changing Ultra itself, which triggers the AGPL points below.

## Risks and gotchas

- **False sense of hardening.** The `opsec` / `stealth` profiles and `audit` succeed on Ultra while enforcing nothing (rows 12-14). This is the most important finding.
- **Host execution.** With Ultra's default `host` mode, agent shell commands, custom tools and stdio MCPs run as the panel's OS user. The kit's intercept rules are the only kit-side control left, and they are regex filters, not a boundary.
- **Fork drift.** Ultra's common ancestor with upstream is `ad9f14f` (2026-08-07), first contained in upstream tag v0.4.0. Since then Ultra has 818 commits of its own and upstream has 2,921 more up to v0.7.2 (diff vs fork point: 776 vs 1,858 files). Ultra pins original `norma` v0.4.4; upstream replaces it with `BaaRai/Norma` v0.4.14. Pin a tested Ultra commit and re-run this check on every Ultra update.
- **API drift.** The routes match today. The installer only fails loudly on 200/409 mismatches, and unknown fields are silently dropped (row 2), so schema changes may not surface.
- **Role and token.** Rule writes need `security_operator`+, and tokens die on password change. Store the token in a file with restricted permissions (`--token-file`), not on the command line.
- **Rule priority collisions.** Kit rules are 70-72 and Ultra built-ins 80/100, so there is no overlap. Within the kit, first match wins. The decoy rule was moved from 73 to 71 so it can no longer pre-empt the 72 deny on keys and DSN.
- **Unverified:** whether Ultra's `selfupdate/` makes outbound update checks and how to turn them off. The kit's `ARTEX_UPDATE_CHECK=0` does nothing on Ultra. Not checked.
- **Kit licence file.** `LICENSE` is absent from the repository at HEAD (`ae20912`), but `manifest.json` declares MIT. MIT requires the notice to ship with copies, so restore it before distributing the kit.

## Licensing (MIT kit + AGPL-3.0 Ultra)

This is not legal advice; take anything customer-facing to legal.

- **Internal install, unmodified Ultra.** The kit adds skill files and data through Ultra's API. It does not modify Ultra's source, so the kit stays MIT. Running unmodified Ultra creates no source-offer obligation.
- **Modified Ultra offered over a network (AGPL §13).** If you change Ultra's code (for example rows 12/16) and let users interact with it remotely, you must offer those users the Corresponding Source of your modified version. Colleagues using a shared hosted panel count as users. Kit skills, tools and rules installed as data are best treated as separate works, but keep them clearly separate.
- **Distributing a bundle** (image or archive with Ultra + kit). Ultra must ship under AGPL-3.0 with source or a source offer, and its licence and notices intact. The kit can ride along under MIT as an aggregate if it is not compiled into Ultra. Include both licence texts.
- **Copying kit code into Ultra's Go source** makes that combined work AGPL. MIT is compatible, so this is allowed, but the result is AGPL.

## Kit fixes made during this assessment

- `kit:rules/arsenal-intercept-rules.json`: decoy rule priority 73 → 71. It is now inside the documented 70-72 band and below the keys/DSN deny.
- The three rule messages that pointed at `third-party-code-review` are now self-contained, and name that skill only "where the platform ships it". It is a v0.7.2 built-in, absent on Ultra.
- `validate` passes. 2 of 28 tests fail (`test_decoy_detect`, `test_sliver_adapter_resource_script`) both with and without these edits, so the failures predate them.
