# AdamsARTEX kit on ARTEX-Ultra: full compatibility audit and integration roadmap

Audited 2026-12-22. Analysis only: ARTEX-Ultra was not modified. For authorized, in-scope engagements only.

> **Scope of this document:** it audits the **external-overlay** path — the installer
> (`scripts/artex_kit.py`) applying the arsenal to a *separate, stock* ARTEX over the HTTP API.
> This repository is now a **fork** that vendors ARTEX-Ultra and seeds the arsenal built-in;
> several gaps below (notably §4 and §5) are **closed natively in the fork**. For the fork
> itself, see [`FORK.md`](FORK.md). Inline "corrected" notes mark where the fork changes a
> finding.

- **Ultra (platform):** `markmini1234/ARTEX-Ultra` @ `e71b3b3` (2026-12-14). Module `github.com/Autumn-27/artex`. AGPL-3.0.
- **Kit (this repo):** v1.2.0 (`manifest.json`). Built against `BaaRai/ARTEX` v0.7.2. MIT.
- **Skill runtime:** `Autumn-27/norma` v0.4.4 (Ultra `go.mod:6`).

Paths are Ultra source unless prefixed `kit:`, `norma:` or `up:` (upstream). Line numbers are for the commit above.

Goal of this pass: everything either works, or has a named adapter, *and* each piece earns its place on Ultra. Items with no worth on Ultra are marked **Drop** rather than shimmed.

---

## 1. Executive summary

The installer's API surface matches Ultra, so skills, custom tools, MCP presets, intercept rules and visibility all **transmit** correctly. But four things stop it from working flawlessly as-is, in order of impact:

1. **The custom tools are invisible to Ultra's own safety and recording layers.** Ultra's intercept rules, risk/honeypot assessor and traffic recorder are wired to a fixed tool set — `Bash, WebFetch, web_search, shell_open, shell_send, Write, Edit, MultiEdit` (`intercept/intercept.go:165-169`). A kit tool like `nmap_scan` or `sqlmap_test` is a *separate* CoreTool, so it bypasses every arsenal intercept rule, the egress allowlist and the recording proxy (§4, §5). This is the single biggest "works but worthless / unsafe" gap.
2. **The env/hardening profiles are dead keys on Ultra** (§6). None of the kit's `ARTEX_*` keys are read. `audit`/`strip-fingerprints` report a posture that is not in force.
3. **Several tool binaries aren't in Ultra's image** (§3): `ffuf, httpx, nuclei, sqlmap, subfinder` are missing, and `/opt/wordlists` is absent. Those tools error at call time.
4. **The installer talks to three endpoints/semantics that differ** (§7): wrong role for rule writes (403), `/api/me` vs `/api/auth/me`, and a dropped `timeout_seconds`.

None of these needs a fork of Ultra. §9 is a sequenced plan that makes the two work together cleanly, mostly through kit-side installer changes plus a small optional Ultra patch to close the recording gap.

---

## 2. How Ultra actually runs the kit's pieces

| Kit piece | Lands as | Executed / consumed by |
|---|---|---|
| Skill `SKILL.md` + `references/` | files under skill root | `norma:skill/skill.go` loader; per-agent visibility in DB (`db/config.go:947-1000`) |
| Custom tool (`script`, Python) | `tools` row, `kind=script` | own temp `.py`, params on stdin + `TOOL_*` env, via `sandbox.Run` (`server/customtool.go:375-439`) |
| Custom tool (`command`) | `tools` row | rendered template through the shared Bash lower-half, inherits proxy env (`server/customtool.go:346-371`) |
| MCP preset | `mcp_servers` row | `connectMCP` by transport (`server/mcpdiscover.go:41-66`) |
| Intercept rule | `intercept_rules` row | `Interceptor.Match`, first-match by priority DESC (`intercept/intercept.go:524-566`) |
| Skill visibility | `agent_skill_visibility` rows | `wireAgentAugment` at agent build (`server/assembly.go:37-53`) |
| `.env` / `config.json` keys | files in checkout | **mostly nothing** — see §6 |

Key fact that drives §4: a kit **script tool runs its own Python under `sandbox.Run`**, not through Bash, so proxy env and the guard's Bash-centric egress checks do not apply to it.

---

## 3. Tool runtime & binaries (host-mode reality)

Ultra default is `ARTEX_TOOL_SANDBOX=host` (`security/sandbox/sandbox.go:22-34`, `docker-compose.yml:44`). In host mode script tools run as the panel's OS user; in `sandbox` mode they run under bubblewrap, **but then every stdio MCP is refused** (`server/mcpdiscover.go:47-49`).

Ultra's image is `python:3.12-slim-bookworm` plus (`Dockerfile:17-22`): `ripgrep curl wget vim git jq unzip dnsutils iputils-ping netcat-openbsd inetutils-telnet whois nmap bubblewrap`, Node 20, Playwright/Chromium.

| Kit tool needs | In Ultra image? | Action |
|---|---|---|
| `nmap` | ✅ | works |
| `dig` / `nslookup` / `host` (dns_lookup, dns_axfr_check, subdomain_takeover_check, tls_inspect) | ✅ dnsutils + inetutils | works |
| `whois` | ✅ | works |
| `python3` + stdlib (hash_identify, jwt_*, payload_encode, secret_scan, wordlist_inventory, decoy_detect, cve_lookup, http/cors/ssti/xss/redirect/graphql/robots/s3/tech probes) | ✅ base image | works (pure-stdlib, verified: no third-party imports) |
| `ffuf` | ❌ | install in image or **Drop** tool |
| `httpx` | ❌ | install or Drop |
| `nuclei` | ❌ | install or Drop |
| `sqlmap` | ❌ | install or Drop |
| `subfinder` | ❌ | install or Drop |
| `/opt/wordlists` (ffuf_fuzz, jwt_crack, wordlist_inventory, + UA lists) | ❌ not present | mount a wordlist volume or the 7 tools degrade/empty |

**Worth:** the ~22 pure-Python tools add genuine value on Ultra immediately (Ultra ships none of them). The 5 binary tools are worthless until the image is extended; decide per tool whether to bake them in or drop them from the manifest.

---

## 4. Safety-layer integration (the important gap)

Ultra's guard runs the intercept rules, risk assessor and honeypot match **only for the tools in the enabled set**, default `Bash, WebFetch, web_search, shell_open, shell_send, Write, Edit, MultiEdit` (`intercept/intercept.go:165-169`; gate at `guard/guard.go:322-326` via `IsToolEnabled`). The arsenal rules also match on JSON keys `command|url|text|paste` (`kit:rules/arsenal-intercept-rules.json`), and the risk assessor's call-surface parser reads `command|text|content|new_string` + `url` (`guard/risk.go:294-322`).

Consequences on Ultra:

- A kit **custom tool** (e.g. `sqlmap_test`, params `url/level/risk`) is its own CoreTool, not Bash. It is **not in the enabled set**, so no arsenal intercept rule, no honeypot check and no egress enforcement sees it. The decoy/honeypot "ask" rule you rely on **never fires for `decoy_detect` or any kit tool** — only for Bash/WebFetch calls.
- Even if added to the enabled set, the arsenal rules match `command|url|text|paste`; kit tools use `url/target/domain/host/token/...`, so **most rules still wouldn't match** the real parameter.

**Worth / fix:** the arsenal intercept rules are worth keeping because agents still have Bash, and that's where remote-code/clone/pipe risks live. To extend their reach to the custom tools, two kit-side steps (no Ultra change):
1. After `sync-rules`, `PUT /api/intercept/tool-config` (`server/server.go:1042`) to add the kit tool keys to the enabled set.
2. Broaden the rule regexes to also match the kit params (`target`, `domain`, `host`, `authorization`, …), or add tool-name-targeted rules (`match_target: tool_name`) for the high-risk tools.

~~Closing the **recording/egress** gap for script tools needs a small Ultra patch~~ — **corrected:** no patch is needed. The inherited norma plumbing already routes `script`-tool HTTP egress through the recording/egress proxy via `tc.Env` (see §5). The fork's Phase 5 verified and locked this with a test rather than modifying Ultra.

---

## 5. Egress, proxy & traffic recording

- Bash subprocesses for worker/chat/planner/mainagent get proxy + CA env so their HTTP is recorded and MITM-trusted (`agent/worker.go:195-225, 456`). **`command`-kind kit tools inherit this** (they reuse the Bash lower-half) — good.
- **`script`-kind kit tools also inherit this** — *correcting the earlier reading in this section.* norma sets `ToolContext.Env` to the worker's `BashEnv` for **every** tool call (`norma harness/tools.go:85-93`), and `BashEnv = proxyEnv(proxyAddr, caCert)` (`agent/worker.go:456`). `runScriptTool` forwards `tc.Env` into `execPython`, and `sandbox.Run` passes it to the Python subprocess (`security/sandbox/run_linux.go:130`). So when traffic capture is on, a `urllib`/`requests` tool routes through the recording MITM and trusts its CA (`SSL_CERT_FILE`/`REQUESTS_CA_BUNDLE`), and when capture is off but a global egress proxy is set, it honours that proxy's allowlist. Verified empirically and locked by `server/script_proxy_test.go` (`TestExecPythonHonorsProxyEnv`). The fork's **Phase 5** confirmed this hook rather than patching it — no Ultra change was needed.
- **Residual, by design:** raw-socket tools (e.g. `tls_inspect`, and any `socket.create_connection` use) are not HTTP clients, so `HTTP_PROXY` does not apply to them; a raw TLS/TCP probe cannot be captured by an HTTP MITM regardless of platform. Prefer `urllib`/`requests` for anything that should be recorded.
- In enforce mode the guard refuses `web_search` and non-proxy Bash egress (`nc/ssh/dig/...`) (`guard/guard.go:168-190`), but only for Bash — a script tool shelling out to `dig` via subprocess still isn't seen by the Bash-centric guard (a separate, narrower point from traffic recording).

**Worth:** traffic recording covers the HTTP-client script tools once capture is on. The remaining care points are raw-socket tools (inherently un-MITM-able) and subprocess shell-outs from inside a script tool (not seen by the Bash guard).

---

## 6. Env profiles & config (dead on Ultra)

Repo-wide grep: **none** of `ARTEX_SANDBOX, ARTEX_LANDLOCK, ARTEX_UNTRUSTED_BOUNDARY, ARTEX_NOISE_PROFILE, ARTEX_TARGET_USER_AGENT, ARTEX_UPDATE_CHECK, ARTEX_SHARED_BROWSER, ARTEX_DNSLOG_POLL_INTERVAL, ARTEX_ANTIPOLL_REPEAT, ARTEX_FAILLOOP_REPEAT, ARTEX_SANDBOX_INTERACTIVE_SHELL, ARTEX_WORKER_EXTRA_BINDS` is read by Ultra.

Ultra reads: `ARTEX_CONFIG, ARTEX_LANG, ARTEX_LLM_BASE_URL, ARTEX_LLM_MODEL, ARTEX_LLM_PROXY, ARTEX_LLM_STREAM, ARTEX_PG_DSN, ARTEX_REVIEW_LIVE_CONFIG, ARTEX_SKILL_DIR, ARTEX_BTW_MAX_OUTPUT_TOKENS`, plus `ARTEX_TOOL_SANDBOX` (`security/sandbox/sandbox.go:22`). `config.json` has only `database, skill_dir, language` (`config/config.go:30-37`), so the `task_user_agents`/`assessment_identification` strip targets don't exist either.

**Worth: none as written.** The four profiles and `audit`/`strip-fingerprints` give false assurance on Ultra. Fix = replace the Ultra env model with the one real knob: `ARTEX_TOOL_SANDBOX`. Sandbox hardening (bubblewrap) is controlled by that single value; Landlock/noise/user-agent have no Ultra equivalent (don't fake them).

---

## 7. API & installer contract

| Call | Verdict | Evidence |
|---|---|---|
| `POST /api/tools/custom` (+409→`PUT /{key}`) | ✅ | `server/customtool.go:34-95`; fields match kit tool JSON; `script`=Python (`:26-29`). |
| `GET/POST /api/mcp` | ✅ fields match; **`timeout_seconds` dropped** | `server/server_mgmt.go:914-960`; struct lacks it (`db/config.go:809-820`); lenient decode (`:148`). |
| `intercept/rules` CRUD | ⚠️ **needs `security_operator`+** | routes `server/server.go:1021-1025`; writes need `permSecurityWrite` (`server/rbac.go:99-103`); `operator` lacks it (`:65-66`) → **403**. |
| `agents/{key}/visibility` GET/PUT | ✅ replaces mcp+skill | `server/server_mgmt.go:771-806`, `db/config.go:984-1000`. |
| Auth Bearer HS256 | ✅ token dies on password change | `server/auth.go:120-125, 161-175, 512-520`. |
| `doctor` `/api/me`, `/api/health` | ⚠️ `/api/me` **404** (Ultra = `/api/auth/me`) | `server/server.go:768,771`. |
| checkout detect (`cmd/artex/main.go`, `skills/`, `go.mod`) | ✅ | present; but skill root may be `ARTEX_SKILL_DIR`/`config.json:skill_dir`, not `<co>/skills` (`config/config.go:177-190`). |

Installer-internal: success is only `200`/`409` (`kit:scripts/artex_kit.py:446-457`); any other 2xx counts as failure. The env block marker is still `# >>> artex-arsenal-kit >>>` and `STATE_NAME=.artex-arsenal-kit.json` while the rule prefix was renamed to `[Adam] ` — uninstall filters `[Adam] ` (consistent), but keep the prefix in the manifest, the rules file and the uninstall filter in lockstep or uninstall silently leaves rules behind.

---

## 8. Skills, agents, MCP (mostly compatible)

- **Format:** loader accepts `name, description, license, compatibility, whenToUse, mcps|mcp`; unknown keys ignored (`norma:skill/skill.go:245-256`). All 59 kit skills parse. `${SKILL_DIR}` expands (`norma:skill/skill.go:133`).
- **Listing budget:** 59 skills ≈ 18 KB of name+description vs norma's `maxSkillListingChars = 8000` (`norma:skill/skill.go:94-96`). Once exceeded, remaining skills **degrade to name-only** every turn — they still invoke, but the model loses the descriptions. 36 descriptions exceed 250 chars. **Worth action:** trim descriptions, or (better) don't make all 59 visible to every agent — visibility is per-agent, so scope skills to the agents that use them.
- **Agent keys:** `worker, pentest, mainagent, retester` exist (`db/db.go:227-245`, `db/finding_retests.go:13`), plus `auto, planner`. Default skill visibility seeds only `api-recon` (`db/db.go:355`), so `sync-visibility` is required or kit skills stay invisible.
- **Built-in skill references:** kit skills point at `codeaudit, third-party-code-review, android-device, android-surface, api-security, bbot-recon, finding-evidence, ghidra, patch-diff, rea, ai-app-security, homoglyph` — all present upstream, **absent on Ultra** (Ultra ships only `api-recon, playwright-cli, scopesentry`). ~15 kit skills cross-reference at least one missing skill (notably `end-to-end-pentest`, `reverse-engineering-playbook`, `mobile-security-playbooks`). Agents will be told to use skills that don't exist. **Worth action:** gate those references on presence, or ship the referenced built-ins.
- **MCP transports:** stdio/http/sse supported; stdio refused in sandbox mode (§3). http/sse send the row `env` as headers (`server/mcpdiscover.go:56,61`, `mcphttp/client.go:7-8`), so redirector/burp bearer tokens work. **No runner-profile model** in Ultra — `kit:mcps/mcp-profiles.example.json` and the sandbox-container story in `kit:docs/MCP.md` don't apply.
- **`mcps:` gating unused:** no kit skill declares `mcps:`, so `c2-adapters`/`redirector*` are not skill-gated — their tools show to any agent the MCP is visible to (`server/assembly.go:55-64`). Add `mcps:` to `c2-operations`/`redirector-operations` to gate them.
- **Container networking:** presets use `host.docker.internal:*` (burp 9876, redirector 8790/8791). Ultra compose has **no `extra_hosts`** (`docker-compose.yml`), so on Linux add `extra_hosts: ["host.docker.internal:host-gateway"]` or those MCPs won't resolve.

---

## 9. Roadmap to make them work together (sequenced, least-risk first)

**Stage A — decisions (no code)**
1. Sandbox posture: `host` (tools run on panel host, stdio MCPs work) **or** `sandbox` (bubblewrap, stdio MCPs disabled). You can't have bubblewrapped stdio MCPs. Pick per deployment.
2. Create a `security_operator` service account; use its JWT via `--token-file`. Re-issue after any password change.

**Stage B — installs cleanly today**
3. Skills: `install --no-env --no-tools --no-mcp --no-rules --no-visibility`; confirm skill root (step uses Ultra's resolution order); on Docker mount/rebuild `/app/skills`.
4. Visibility: `sync-visibility --agents worker,pentest,mainagent,retester` — but **scope**, don't blanket-enable all 59 (listing budget, §8).
5. Pure-Python custom tools: `sync-tools` installs ~22 that work immediately.
6. Intercept rules: `sync-rules` with the security_operator token.

**Stage C — kit installer changes (no Ultra fork) — ✅ DONE, see §13**
7. Platform detect (`security/sandbox/` present, no top-level `landlock/`). On Ultra: substitute the new `ultra` env profile for the legacy ones, and run an Ultra-specific audit. ✅
8. `doctor`: probe `/api/auth/me` (fallback `/api/me`); warn when the role lacks security-write before `sync-rules`. ✅
9. Resolve skill root as Ultra does (`ARTEX_SKILL_DIR` → `config.json:skill_dir` → `<co>/skills`). ✅
10. Accept any 2xx; keep `409`→`PUT`. ✅
11. Extend safety reach (§4): new `sync-tool-config` step (run in `install`) merges kit tool keys into `/api/intercept/tool-config`'s enabled set without dropping Ultra's defaults. Broadening rule regexes to kit params remains optional. ✅ (tool-config)
12. `mcps:` frontmatter added to `c2-operations`/`redirector-operations`. Gating skill text on built-in presence (§8) remains a content TODO. ◻ partial
13. Uninstall rule filter now derives the prefix from the manifest (`rule_prefix()`), so a rename can't orphan rules. ✅

**Stage D — image & deployment**
14. If keeping the 5 binary tools, extend the image (`ffuf httpx nuclei sqlmap subfinder`) and mount a wordlist volume at `/opt/wordlists`; else drop them from the manifest.
15. Add `extra_hosts: host.docker.internal:host-gateway` for the http/sse MCPs on Linux.

**Stage E — ~~optional Ultra patch~~ NOT NEEDED (corrected)**
16. ~~Route `script`-kind tool egress through `proxyEnv`.~~ The fork's Phase 5 found the inherited norma plumbing already does this: `ToolContext.Env` = the worker's `BashEnv` (= `proxyEnv(proxyAddr, caCert)`) for every tool, and `runScriptTool` forwards it into `execPython` (§5). No Ultra change was made; verified by `server/script_proxy_test.go`.

**Do not port:** runner profiles, Landlock/untrusted-boundary/noise settings — no Ultra equivalent; faking them is worse than omitting them.

---

## 10. Risk register

| Risk | Where | Severity |
|---|---|---|
| ~~Custom tools bypass intercept rules + honeypot + egress~~ — **corrected (Phase 3): the fork seeds the custom-tool keys into `intercept_enabled_tools`, so they enter the intercept/guard/honeypot path** | §4 | Resolved in the fork; broadening rule regexes to kit params remains optional |
| ~~Script tools make unrecorded, un-allowlisted network calls~~ — **corrected (Phase 5): HTTP-client script tools ARE recorded via inherited proxy env** | §5 | Resolved for `urllib`/`requests` tools; residual only for raw-socket tools (inherently un-MITM-able) |
| Hardening profiles enforce nothing; false assurance | §6 | High (operational trust) |
| Host execution as panel OS user (default mode) | §3 | High — kit tools + stdio MCPs run on host |
| 5 tools error (missing binaries); 7 degrade (no wordlists) | §3 | Medium |
| Rule writes 403 without security_operator; token dies on pw change | §7 | Medium |
| Skill listing truncation at 59 skills | §8 | Medium (quality) |
| Agents told to use absent built-in skills | §8 | Medium |
| `host.docker.internal` unresolved on Linux | §8 | Medium |
| Fork drift: Ultra ⟂ v0.7.2 (common ancestor ~v0.4.0, 2026-08-07; 818 Ultra commits, 2,921 upstream to v0.7.2); Ultra pins norma v0.4.4 vs upstream Norma v0.4.14 | — | Medium — re-run this audit per Ultra bump |
| `LICENSE` absent at HEAD while manifest says MIT | repo | Low — restore before distributing |

---

## 11. Licensing (MIT kit + AGPL-3.0 Ultra)

Not legal advice; route anything customer-facing to legal.

- **Internal use, unmodified Ultra:** kit adds data via the API; no Ultra source change; kit stays MIT; no §13 source-offer duty.
- **Modified Ultra offered over a network (AGPL §13):** any Ultra code change (e.g. roadmap step 16) hosted for users — colleagues on a shared panel count — obliges you to offer those users the Corresponding Source of the modified Ultra.
- **Distributing a bundle:** Ultra ships AGPL-3.0 with source/offer and notices intact; kit may ride as an MIT aggregate if not compiled in; include both licence texts.
- **Copying kit code into Ultra's Go source:** permitted (MIT→AGPL compatible), but the combined work is AGPL.

---

## 12. Kit fixes already applied in this repo

- Decoy intercept rule priority 73 → 71 (inside the 70-72 band, below the keys/DSN deny at 72).
- The three rule messages that pointed at `third-party-code-review` are now self-contained and name that skill only "where the platform ships it" (it's a v0.7.2 built-in, absent on Ultra).

## 13. Stage C installer changes (applied)

`scripts/artex_kit.py` is now Ultra-aware. New/changed behaviour:

- `detect_platform(artex)` → `ultra` when `security/sandbox/` exists and no top-level `landlock/`; else `upstream`. Shown by `doctor`/`install`.
- `resolve_skill_dir(artex)` resolves `ARTEX_SKILL_DIR` → `config.json:skill_dir` → `<co>/skills`; `install_skills`/`remove_skills`/`doctor`/`status` all use it.
- New `ultra` env profile (`presets/env/ultra.env`, `ARTEX_TOOL_SANDBOX`, `ARTEX_LANG`). `resolve_profile()` substitutes it for the legacy profiles on Ultra (with a warning) in `apply-env`, `install`, `strip-fingerprints`.
- `audit`/`doctor` run an Ultra-specific check (`audit_ultra_env`): flags `ARTEX_TOOL_SANDBOX` posture and reports any legacy `ARTEX_*` keys as inert, instead of the upstream hardening checks.
- `doctor`/`install` identity via `whoami()` → `/api/auth/me` then `/api/me`; warns when the role is not one of admin/security_admin/security_operator before rule/tool-config writes.
- New `sync-tool-config` command, and an `install` step (skip with `--no-tool-config`): GET-merge-PUT `/api/intercept/tool-config` so the kit's custom tools enter Ultra's intercept/guard layer without dropping the built-in defaults (closes the §4 gap for the tools).
- All sync calls accept any 2xx (`ok_status`), keeping the `409`→`PUT` upsert.
- `uninstall` derives the rule-name prefix from the manifest (`rule_prefix()`), so a rename stays consistent.
- `mcps:` frontmatter added to `c2-operations` (`c2-adapters`) and `redirector-operations` (`redirector, redirector-relay`) to skill-gate those MCPs.

Tests: `validate` passes (59 skills, 5 env profiles). Two stale skill-count tests were updated to derive from the manifest, and 10 Stage C tests added. `pytest` → **36 passed, 2 failed**; the two failures (`test_decoy_detect`, `test_sliver_adapter_resource_script`) are pre-existing and Windows-environment-specific (the sliver test execs a shell fake-binary → `WinError 193`), unrelated to these changes.

**Still open (not Stage C):** broaden rule regexes to kit params (optional, §4); gate skill text on absent built-ins (§8 content); image/wordlist/`extra_hosts` work (Stage D / fork Phase 6). ~~optional Ultra patch for script-tool traffic recording (Stage E)~~ — closed: Phase 5 verified the inherited plumbing already records it, no patch needed.

> **Fork note (Phases 0–5):** this document audits the *external-overlay* installer path, where §4/§5 were real gaps. In the **ARTEX-Ultra fork** (branch `ultra-fork-hcysqh`) the arsenal ships built-in and those gaps are closed natively: custom-tool keys are seeded into `intercept_enabled_tools` (§4, Phase 3) and `script`-tool HTTP egress is recorded via the inherited proxy env (§5, Phase 5, verified by a test). The fork itself is documented in `docs/FORK.md`.

> Note: the rule name prefix is `[Adam] ` in the working tree, aligned across the rules file, the `manifest.json` `intercept_rules` list and the (now manifest-derived) uninstall filter. The managed env-block marker and state file name still say `arsenal-kit`; harmless, but align them if you want full consistency.
