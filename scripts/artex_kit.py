#!/usr/bin/env python3
import argparse
import ast
import datetime
import json
import os
import pathlib
import re
import shutil
import sys
import urllib.error
import urllib.parse
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parent.parent
MANIFEST_PATH = ROOT / "manifest.json"
STATE_NAME = ".artex-arsenal-kit.json"
PROFILES = ["balanced", "stealth", "lab", "opsec", "ultra"]
ENV_START = "# >>> artex-arsenal-kit >>>"
ENV_END = "# <<< artex-arsenal-kit <<<"

# Env profiles that only mean something on an upstream-style ARTEX (BaaRai v0.7.x).
# On an ARTEX-Ultra fork these keys are never read, so applying one is a silent
# no-op that reports a hardening posture that is not in force. detect_platform()
# steers Ultra checkouts to the "ultra" profile instead (see docs/ULTRA_INTEGRATION.md).
LEGACY_PROFILES = ("balanced", "stealth", "lab", "opsec")
# Ultra roles that may write intercept rules / tool-config (server/rbac.go).
SECURITY_WRITE_ROLES = ("admin", "security_admin", "security_operator")
# Keys the legacy profiles set that an ARTEX-Ultra fork never reads.
LEGACY_ULTRA_INERT_KEYS = (
    "ARTEX_SANDBOX", "ARTEX_LANDLOCK", "ARTEX_UNTRUSTED_BOUNDARY", "ARTEX_NOISE_PROFILE",
    "ARTEX_TARGET_USER_AGENT", "ARTEX_UPDATE_CHECK", "ARTEX_SHARED_BROWSER",
    "ARTEX_DNSLOG_POLL_INTERVAL", "ARTEX_ANTIPOLL_REPEAT", "ARTEX_FAILLOOP_REPEAT",
    "ARTEX_SANDBOX_INTERACTIVE_SHELL", "ARTEX_WORKER_EXTRA_BINDS",
)
FORBIDDEN_TERMS = (r"(?i)\bunico\b", r"(?i)@unico\.io", r"(?i)acesso-io", r"(?i)security-offsec")
PLACEHOLDER_SECRETS = ("AKIAIOSFODNN7EXAMPLE", "sk_test_", "your-api-key-here")
SECRET_PATTERNS = (
    r"ghp_[A-Za-z0-9]{20,}",
    r"gho_[A-Za-z0-9]{20,}",
    r"sk-[A-Za-z0-9]{20,}",
    r"AKIA[0-9A-Z]{16}",
    r"BEGIN (RSA |OPENSSH |EC )?PRIVATE KEY",
)

USE_COLOR = sys.stdout.isatty() and not os.environ.get("NO_COLOR")


def _c(code, text):
    return "\033[%sm%s\033[0m" % (code, text) if USE_COLOR else text


def info(msg):
    print(_c("36", "[*]") + " " + msg)


def ok(msg):
    print(_c("32", "[+]") + " " + msg)


def warn(msg):
    print(_c("33", "[!]") + " " + msg)


def fail(msg):
    print(_c("31", "[x]") + " " + msg, file=sys.stderr)


def load_manifest():
    with open(MANIFEST_PATH, encoding="utf-8") as f:
        return json.load(f)


def read_text(path):
    return pathlib.Path(path).read_text(encoding="utf-8", errors="replace")


def iter_text_files(base):
    base = pathlib.Path(base)
    for p in sorted(base.rglob("*")):
        if not p.is_file():
            continue
        if any(part in (".git", "__pycache__", "node_modules", ".next") for part in p.parts):
            continue
        if p.suffix.lower() in (".png", ".jpg", ".jpeg", ".gif", ".webp", ".pdf", ".zip", ".gz", ".sqlite", ".bin"):
            continue
        yield p


# The kit's own asset locations. The secret/forbidden-term scan is scoped to these
# rather than the whole repository, because in the ARTEX-Ultra fork the repo also
# contains the vendored platform tree (cmd/, server/, agent/, db/, security/, web/,
# …) — that is ARTEX-Ultra's source, not the arsenal kit's content, and it legitimately
# contains things like secret-detection regexes that would trip this kit validator.
KIT_ASSET_DIRS = ("custom-tools", "rules", "mcps", "presets", "c2", "redirector", "scripts")
KIT_TOP_FILES = ("manifest.json", "install.ps1", "uninstall.ps1", "uninstall.sh")


def _kit_text_files(manifest):
    """Yield the kit's own text files (asset dirs + manifest-listed skills + top-level
    kit files), de-duplicated. Excludes the vendored ARTEX-Ultra platform tree."""
    seen = set()
    roots = [ROOT / d for d in KIT_ASSET_DIRS]
    roots += [ROOT / "skills" / name for name in manifest.get("skills", [])]
    for base in roots:
        if base.is_dir():
            for p in iter_text_files(base):
                if p not in seen:
                    seen.add(p)
                    yield p
    for fname in KIT_TOP_FILES:
        p = ROOT / fname
        if p.is_file() and p not in seen:
            seen.add(p)
            yield p


def parse_frontmatter(text):
    if not text.startswith("---"):
        return None
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return None
    fm = {}
    key = None
    for line in lines[1:]:
        if line.strip() == "---":
            return fm
        if re.match(r"^[A-Za-z0-9_-]+:\s*", line):
            key, value = line.split(":", 1)
            key = key.strip()
            value = value.strip()
            if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
                value = value[1:-1]
            fm[key] = value
        elif key and line.startswith((" ", "\t")):
            fm[key] = (fm.get(key, "") + " " + line.strip()).strip()
    return None


def validate_repo():
    errors = []
    warnings = []
    manifest = load_manifest()
    for name in manifest.get("skills", []):
        p = ROOT / "skills" / name / "SKILL.md"
        if not p.is_file():
            errors.append("missing skill file: %s" % p)
            continue
        fm = parse_frontmatter(read_text(p))
        if not fm:
            errors.append("skill %s: invalid or missing YAML frontmatter" % name)
            continue
        if fm.get("name") != name:
            errors.append("skill %s: frontmatter name %r does not match directory" % (name, fm.get("name")))
        if not fm.get("description"):
            errors.append("skill %s: missing description" % name)
        elif len(fm.get("description", "")) > 500:
            warnings.append("skill %s: description longer than 500 chars (%d)" % (name, len(fm.get("description", ""))))
    for name in manifest.get("custom_tools", []):
        p = ROOT / "custom-tools" / (name + ".json")
        if not p.is_file():
            errors.append("missing custom tool: %s" % p)
            continue
        try:
            t = json.loads(read_text(p))
        except Exception as ex:
            errors.append("custom tool %s: invalid JSON: %s" % (name, ex))
            continue
        if t.get("key") != name:
            errors.append("custom tool %s: key field %r mismatch" % (name, t.get("key")))
        if not re.match(r"^[a-z][a-z0-9_]*$", name):
            errors.append("custom tool %s: invalid key" % name)
        if t.get("kind") not in ("command", "script", "http"):
            errors.append("custom tool %s: invalid kind" % name)
        schema = t.get("schema") or {}
        if not isinstance(schema, dict) or not schema.get("properties"):
            errors.append("custom tool %s: schema must have properties" % name)
        exec_spec = t.get("exec") or {}
        if t.get("kind") == "script":
            code = exec_spec.get("code", "")
            if not code.strip():
                errors.append("custom tool %s: empty script code" % name)
            else:
                try:
                    ast.parse(code)
                except SyntaxError as ex:
                    errors.append("custom tool %s: python syntax error: %s" % (name, ex))
        elif t.get("kind") == "command":
            if not exec_spec.get("command", "").strip():
                errors.append("custom tool %s: empty command" % name)
        elif t.get("kind") == "http":
            if not exec_spec.get("url", "").strip():
                errors.append("custom tool %s: empty url" % name)
    for p in sorted((ROOT / "custom-tools").glob("*.json")):
        if p.stem not in manifest.get("custom_tools", []):
            warnings.append("custom tool file not in manifest: %s" % p.name)
    try:
        mcps = json.loads(read_text(ROOT / "mcps" / "presets.json"))
        for m in mcps:
            if m.get("name") not in manifest.get("mcps", []):
                warnings.append("mcp preset not in manifest: %s" % m.get("name"))
            if m.get("transport") not in ("stdio", "http", "sse"):
                errors.append("mcp %s: invalid transport" % m.get("name"))
    except Exception as ex:
        errors.append("mcps/presets.json: %s" % ex)
    try:
        rules = json.loads(read_text(ROOT / "rules" / "arsenal-intercept-rules.json"))
        for r in rules:
            for k in ("name", "match_target", "match_type", "pattern", "action"):
                if not r.get(k):
                    errors.append("rule %s: missing %s" % (r.get("name"), k))
            if r.get("match_type") == "regex":
                try:
                    re.compile(r.get("pattern", ""))
                except re.error as ex:
                    warnings.append("rule %s: regex may not be RE2 compatible: %s" % (r.get("name"), ex))
    except Exception as ex:
        errors.append("rules/arsenal-intercept-rules.json: %s" % ex)
    for profile in manifest.get("env_profiles", []):
        p = ROOT / "presets" / "env" / (profile + ".env")
        if not p.is_file():
            errors.append("missing env profile: %s" % p)
        else:
            for line in read_text(p).splitlines():
                line = line.strip()
                if line and not line.startswith("#") and "=" not in line:
                    errors.append("env profile %s: bad line: %s" % (profile, line))
    self_path = pathlib.Path(__file__).resolve()
    for p in _kit_text_files(manifest):
        if p.resolve() == self_path:
            continue
        text = read_text(p)
        for term in FORBIDDEN_TERMS:
            if re.search(term, text):
                errors.append("forbidden term %r found in %s" % (term, p.relative_to(ROOT)))
        cleaned = text
        for ph in PLACEHOLDER_SECRETS:
            cleaned = cleaned.replace(ph, "")
        for pat in SECRET_PATTERNS:
            if re.search(pat, cleaned):
                errors.append("possible secret matching %s in %s" % (pat, p.relative_to(ROOT)))
    return errors, warnings


def looks_like_artex(path):
    path = pathlib.Path(path)
    return (path / "cmd" / "artex" / "main.go").is_file() and (path / "skills").is_dir() and (path / "go.mod").is_file()


def find_artex(explicit=None):
    candidates = []
    if explicit:
        candidates.append(pathlib.Path(explicit))
    if os.environ.get("ARTEX_DIR"):
        candidates.append(pathlib.Path(os.environ["ARTEX_DIR"]))
    cwd = pathlib.Path.cwd().resolve()
    candidates.append(cwd)
    candidates.extend(list(cwd.parents))
    candidates.extend([cwd / "ARTEX", cwd.parent / "ARTEX", pathlib.Path("/opt/ARTEX"), pathlib.Path.home() / "ARTEX"])
    seen = set()
    for c in candidates:
        try:
            r = pathlib.Path(c).resolve()
        except Exception:
            continue
        if r in seen:
            continue
        seen.add(r)
        if looks_like_artex(r):
            return r
    return None


def detect_platform(artex):
    """Return 'ultra' for an ARTEX-Ultra fork, 'upstream' for BaaRai-style ARTEX.

    Ultra keeps its isolation code under security/sandbox/ and drops the top-level
    landlock/ tree that upstream carries; that pair is a reliable discriminator
    without parsing go.mod. Unknown layouts fall back to 'upstream' so behaviour is
    unchanged for anything this installer was originally written against.
    """
    artex = pathlib.Path(artex)
    if (artex / "security" / "sandbox").is_dir() and not (artex / "landlock").is_dir():
        return "ultra"
    return "upstream"


def resolve_skill_dir(artex):
    """Resolve the skill root the way ARTEX does: ARTEX_SKILL_DIR, then config.json
    skill_dir, then <checkout>/skills. The kit only ever wrote to <checkout>/skills,
    which silently misses a relocated skill root."""
    artex = pathlib.Path(artex)
    env_dir = os.environ.get("ARTEX_SKILL_DIR", "").strip()
    if env_dir:
        return pathlib.Path(env_dir)
    cfg = artex / "config.json"
    if cfg.is_file():
        try:
            doc = json.loads(read_text(cfg))
            if isinstance(doc, dict) and str(doc.get("skill_dir", "")).strip():
                return pathlib.Path(str(doc["skill_dir"]).strip())
        except Exception:
            pass
    return artex / "skills"


def rule_prefix():
    """The bracketed prefix shared by the kit's intercept rule names, derived from
    the manifest so a rename stays consistent with the uninstall filter."""
    names = load_manifest().get("intercept_rules", [])
    for name in names:
        m = re.match(r"^(\[[^\]]+\]\s+)", name)
        if m:
            return m.group(1)
    return "[arsenal] "


def ok_status(code):
    """ARTEX returns 200 today, but any 2xx is success; treat it as such so a future
    201/204 does not read as a failure."""
    return 200 <= code < 300


def load_state(artex):
    p = pathlib.Path(artex) / STATE_NAME
    if p.is_file():
        try:
            return json.loads(read_text(p))
        except Exception:
            return {}
    return {}


def save_state(artex, state):
    p = pathlib.Path(artex) / STATE_NAME
    state["updated_at"] = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    p.write_text(json.dumps(state, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def parse_env_text(text):
    result = {}
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if "=" in line:
            k, v = line.split("=", 1)
            result[k.strip()] = v.strip()
    return result


def strip_managed_block(text):
    lines = text.splitlines()
    out = []
    skipping = False
    for line in lines:
        if line.strip() == ENV_START:
            skipping = True
            continue
        if line.strip() == ENV_END:
            skipping = False
            continue
        if not skipping:
            out.append(line)
    while out and out[-1].strip() == "":
        out.pop()
    return "\n".join(out)


def apply_env_profile(artex, profile, force=False, dry_run=False):
    p = pathlib.Path(artex) / "presets" / "env" / (profile + ".env")
    if not p.is_file():
        p = ROOT / "presets" / "env" / (profile + ".env")
    if not p.is_file():
        raise SystemExit("env profile not found: %s" % profile)
    desired = []
    for line in read_text(p).splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if "=" not in line:
            continue
        k, v = line.split("=", 1)
        desired.append((k.strip(), v.strip()))
    env_path = pathlib.Path(artex) / ".env"
    existing = read_text(env_path) if env_path.is_file() else ""
    base = strip_managed_block(existing)
    lines = base.splitlines() if base else []
    active = {}
    for i, line in enumerate(lines):
        m = re.match(r"^\s*([A-Z][A-Z0-9_]*)\s*=(.*)$", line)
        if m:
            active.setdefault(m.group(1), []).append((i, m.group(2).strip()))
    applied, skipped, block = [], [], []
    for k, v in desired:
        if k in active:
            cur = active[k][0][1]
            if force or cur == "":
                lines[active[k][0][0]] = "%s=%s" % (k, v)
                applied.append(k)
            else:
                skipped.append(k)
        else:
            block.append("%s=%s" % (k, v))
            applied.append(k)
    new_lines = list(lines)
    if block:
        if new_lines and new_lines[-1].strip() != "":
            new_lines.append("")
        new_lines.append(ENV_START)
        new_lines.extend(block)
        new_lines.append(ENV_END)
    new_text = "\n".join(new_lines).rstrip() + "\n"
    changed = new_text != (existing.rstrip() + "\n" if existing else "")
    if dry_run:
        return {"applied": applied, "skipped": skipped, "changed": changed, "path": str(env_path)}
    if changed:
        if env_path.is_file():
            ts = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
            shutil.copy2(env_path, str(env_path) + ".arsenal.bak-" + ts)
        env_path.write_text(new_text, encoding="utf-8")
    return {"applied": applied, "skipped": skipped, "changed": changed, "path": str(env_path)}


def install_skills(artex, force=False, dry_run=False):
    artex = pathlib.Path(artex)
    dest_root = resolve_skill_dir(artex)
    if not dest_root.is_dir():
        raise SystemExit("ARTEX skills directory not found: %s" % dest_root)
    state = load_state(artex)
    ours = set(state.get("installed_skills", []))
    manifest = load_manifest()
    installed, skipped, replaced = [], [], []
    backup_root = artex / ".arsenal-backups" / datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    for name in manifest.get("skills", []):
        src = ROOT / "skills" / name
        dst = dest_root / name
        if not (src / "SKILL.md").is_file():
            skipped.append(name + " (missing in kit)")
            continue
        if dst.exists():
            if name in ours:
                if not dry_run:
                    shutil.rmtree(dst)
                    shutil.copytree(src, dst)
                installed.append(name)
                replaced.append(name)
            elif force:
                if not dry_run:
                    backup_root.mkdir(parents=True, exist_ok=True)
                    shutil.copytree(dst, backup_root / "skills" / name)
                    shutil.rmtree(dst)
                    shutil.copytree(src, dst)
                installed.append(name)
                replaced.append(name)
            else:
                skipped.append(name + " (exists, use --force)")
                continue
        else:
            if not dry_run:
                shutil.copytree(src, dst)
            installed.append(name)
    if not dry_run:
        state["installed_skills"] = sorted(set(state.get("installed_skills", [])) | set(installed))
        state["kit_version"] = manifest.get("version")
        save_state(artex, state)
    return {"installed": installed, "replaced": replaced, "skipped": skipped}


def remove_skills(artex):
    artex = pathlib.Path(artex)
    dest_root = resolve_skill_dir(artex)
    state = load_state(artex)
    removed, missing = [], []
    for name in state.get("installed_skills", []):
        p = dest_root / name
        if p.is_dir():
            shutil.rmtree(p)
            removed.append(name)
        else:
            missing.append(name)
    return removed, missing


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def api_request(base_url, token, method, path, payload=None, timeout=45):
    base = base_url.rstrip("/")
    url = base + path
    data = None
    headers = {"Accept": "application/json", "User-Agent": "artex-arsenal-kit/1.0"}
    if token:
        headers["Authorization"] = "Bearer " + token
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, method=method, headers=headers)
    opener = urllib.request.build_opener(_NoRedirect())
    try:
        with opener.open(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", "replace")
            try:
                body = json.loads(raw) if raw.strip() else {}
            except Exception:
                body = raw
            return resp.status, body
    except urllib.error.HTTPError as ex:
        raw = ex.read().decode("utf-8", "replace")
        try:
            body = json.loads(raw) if raw.strip() else {}
        except Exception:
            body = raw
        return ex.code, body


def require_api(args):
    url = args.api_url or os.environ.get("ARTEX_URL") or "http://127.0.0.1:8787"
    token = args.token or os.environ.get("ARTEX_TOKEN") or ""
    if not token and getattr(args, "token_file", None):
        token = read_text(args.token_file).strip()
    if not token:
        raise SystemExit("API token required: pass --token / --token-file or set ARTEX_TOKEN (operator JWT)")
    return url, token


def sync_tools(args):
    url, token = require_api(args)
    manifest = load_manifest()
    state = load_state(args.artex_dir) if args.artex_dir else {}
    created, updated, failed = [], [], []
    for name in manifest.get("custom_tools", []):
        tool = json.loads(read_text(ROOT / "custom-tools" / (name + ".json")))
        if args.dry_run:
            info("would sync custom tool %s" % name)
            continue
        code, body = api_request(url, token, "POST", "/api/tools/custom", tool)
        if ok_status(code):
            created.append(name)
            continue
        if code == 409:
            code2, body2 = api_request(url, token, "PUT", "/api/tools/custom/" + name, tool)
            if ok_status(code2):
                updated.append(name)
                continue
            failed.append("%s (update HTTP %s: %s)" % (name, code2, body2))
            continue
        failed.append("%s (HTTP %s: %s)" % (name, code, body))
    return {"created": created, "updated": updated, "failed": failed}


def sync_mcp(args):
    url, token = require_api(args)
    presets = json.loads(read_text(ROOT / "mcps" / "presets.json"))
    code, body = api_request(url, token, "GET", "/api/mcp")
    if not ok_status(code):
        raise SystemExit("failed to list MCP servers: HTTP %s %s" % (code, body))
    existing = {m.get("name"): m for m in body.get("servers", []) if isinstance(m, dict)}
    created, updated, skipped, failed = [], [], [], []
    for preset in presets:
        name = preset.get("name")
        if args.dry_run:
            info("would sync MCP preset %s" % name)
            continue
        if name in existing:
            if not args.force:
                skipped.append(name)
                continue
            cur = existing[name]
            merged = dict(preset)
            merged["id"] = cur.get("id")
            env = cur.get("env") if isinstance(cur.get("env"), dict) else {}
            new_env = dict(env)
            for k, v in (preset.get("env") or {}).items():
                new_env[k] = v
            merged["env"] = new_env
            code, body = api_request(url, token, "POST", "/api/mcp", merged)
            if ok_status(code):
                updated.append(name)
            else:
                failed.append("%s (HTTP %s: %s)" % (name, code, body))
        else:
            code, body = api_request(url, token, "POST", "/api/mcp", preset)
            if ok_status(code):
                created.append(name)
            else:
                failed.append("%s (HTTP %s: %s)" % (name, code, body))
    return {"created": created, "updated": updated, "skipped": skipped, "failed": failed}


def sync_rules(args):
    url, token = require_api(args)
    rules = json.loads(read_text(ROOT / "rules" / "arsenal-intercept-rules.json"))
    code, body = api_request(url, token, "GET", "/api/intercept/rules")
    if not ok_status(code):
        raise SystemExit("failed to list intercept rules: HTTP %s %s" % (code, body))
    existing = {r.get("name"): r for r in body.get("rules", []) if isinstance(r, dict)}
    created, updated, failed = [], [], []
    for rule in rules:
        name = rule["name"]
        if args.dry_run:
            info("would sync intercept rule %s" % name)
            continue
        if name in existing:
            rid = existing[name].get("id")
            code, body = api_request(url, token, "PUT", "/api/intercept/rules/%s" % rid, rule)
            if ok_status(code):
                updated.append(name)
            else:
                failed.append("%s (HTTP %s: %s)" % (name, code, body))
        else:
            code, body = api_request(url, token, "POST", "/api/intercept/rules", rule)
            if ok_status(code):
                created.append(name)
            else:
                failed.append("%s (HTTP %s: %s)" % (name, code, body))
    return {"created": created, "updated": updated, "failed": failed}


def sync_visibility(args):
    url, token = require_api(args)
    manifest = load_manifest()
    agents = [a.strip() for a in (args.agents or ",".join(manifest.get("default_agents", []))).split(",") if a.strip()]
    skills = manifest.get("skills", [])
    state = load_state(args.artex_dir) if args.artex_dir else {}
    installed = state.get("installed_skills")
    if installed:
        skills = [s for s in skills if s in set(installed)]
    results = {}
    for agent in agents:
        if args.dry_run:
            info("would enable %d skill(s) for agent %s" % (len(skills), agent))
            continue
        code, body = api_request(url, token, "GET", "/api/agents/%s/visibility" % agent)
        if not ok_status(code):
            results[agent] = "skipped (HTTP %s)" % code
            continue
        cur_mcp = body.get("mcp", []) if isinstance(body, dict) else []
        cur_skill = body.get("skill", []) if isinstance(body, dict) else []
        merged = sorted(set(cur_skill) | set(skills))
        if merged == sorted(cur_skill):
            results[agent] = "unchanged"
            continue
        code, resp = api_request(url, token, "PUT", "/api/agents/%s/visibility" % agent, {"mcp": cur_mcp, "skill": merged})
        results[agent] = "updated" if ok_status(code) else "failed (HTTP %s: %s)" % (code, resp)
    return results


def whoami(url, token):
    """Return (username, role) for the token, or None. Tries Ultra's /api/auth/me
    first, then the older /api/me."""
    for path in ("/api/auth/me", "/api/me"):
        try:
            code, body = api_request(url, token, "GET", path, timeout=5)
        except Exception:
            continue
        if ok_status(code) and isinstance(body, dict):
            return body.get("username"), body.get("role")
    return None


def sync_tool_config(args):
    """Bring the kit's custom tools under the intercept/guard layer.

    ARTEX only runs intercept rules, the risk/honeypot assessor and egress checks
    for tools in the "enabled tools" set; a custom tool outside it is never gated.
    The set is replace-on-write, so merge the kit tool keys into whatever is there
    (which includes the built-in defaults when the setting was never saved) before
    writing it back."""
    url, token = require_api(args)
    manifest = load_manifest()
    keys = list(manifest.get("custom_tools", []))
    code, body = api_request(url, token, "GET", "/api/intercept/tool-config")
    if not ok_status(code):
        raise SystemExit("failed to read intercept tool-config: HTTP %s %s" % (code, body))
    current = body.get("enabled_tools", []) if isinstance(body, dict) else []
    merged = sorted(set(current) | set(keys))
    added = sorted(set(keys) - set(current))
    if args.dry_run:
        info("would add %d custom tool(s) to the intercept enabled set" % len(added))
        return {"added": added, "enabled": merged, "changed": bool(added)}
    if not added:
        return {"added": [], "enabled": merged, "changed": False}
    code, resp = api_request(url, token, "PUT", "/api/intercept/tool-config", {"enabled_tools": merged})
    if not ok_status(code):
        raise SystemExit("failed to update intercept tool-config: HTTP %s %s" % (code, resp))
    return {"added": added, "enabled": merged, "changed": True}


def audit_artex(artex):
    artex = pathlib.Path(artex)
    findings = []
    env_path = artex / ".env"
    env = parse_env_text(read_text(env_path)) if env_path.is_file() else {}
    if not env_path.is_file():
        findings.append(("warn", ".env not found"))
    platform = detect_platform(artex)
    if platform == "ultra":
        findings.extend(audit_ultra_env(env))
    else:
        checks = [
            ("ARTEX_SANDBOX", lambda v: v == "required", "ARTEX_SANDBOX should be required"),
            ("ARTEX_UNTRUSTED_BOUNDARY", lambda v: v.lower() not in ("0", "false", "off", "no"), "ARTEX_UNTRUSTED_BOUNDARY should stay enabled"),
            ("ARTEX_NOISE_PROFILE", lambda v: v.lower() in ("quiet", "balanced", "aggressive"), "ARTEX_NOISE_PROFILE should be quiet or balanced"),
            ("ARTEX_TARGET_USER_AGENT", lambda v: bool(v), "ARTEX_TARGET_USER_AGENT should be set for consistent client identity"),
            ("ARTEX_UPDATE_CHECK", lambda v: v in ("0", "false", "off", "no"), "ARTEX_UPDATE_CHECK should be 0 to avoid outbound update-check traffic"),
            ("ARTEX_SHARED_BROWSER", lambda v: v.lower() not in ("true", "1", "yes"), "ARTEX_SHARED_BROWSER is enabled (live browser integration)"),
            ("ARTEX_LANDLOCK", lambda v: v.lower() in ("enforce", "required"), "ARTEX_LANDLOCK should be enforce or required"),
            ("ARTEX_SANDBOX_INTERACTIVE_SHELL", lambda v: v.lower() in ("", "0", "false", "off", "no"), "ARTEX_SANDBOX_INTERACTIVE_SHELL should stay off for OPSEC"),
            ("ARTEX_WORKER_EXTRA_BINDS", lambda v: not v, "ARTEX_WORKER_EXTRA_BINDS is non-empty (review extra bind mounts)"),
        ]
        for key, pred, msg in checks:
            val = env.get(key, "")
            if not pred(val):
                findings.append(("warn", "%s: %s" % (key, msg)))
        cfg = artex / "config.json"
        if cfg.is_file():
            text = read_text(cfg)
            if "task_user_agents" in text or "assessment_identification" in text:
                findings.append(("warn", "config.json configures task_user_agents/assessment labels (ARTEX-Assessment fingerprint on the wire)"))
    for p in iter_text_files(resolve_skill_dir(artex)):
        text = read_text(p)
        for term in FORBIDDEN_TERMS:
            if re.search(term, text):
                findings.append(("error", "forbidden term %r in %s" % (term, p)))
    state = load_state(artex)
    return findings, state, env


def audit_ultra_env(env):
    """Ultra reads none of the legacy ARTEX_* hardening keys; its only isolation
    knob is ARTEX_TOOL_SANDBOX. Check that instead, and flag legacy keys as inert so
    nobody trusts a posture that is not in force."""
    findings = []
    sandbox = env.get("ARTEX_TOOL_SANDBOX", "").strip().lower()
    if sandbox == "":
        findings.append(("warn", "ARTEX_TOOL_SANDBOX unset: Ultra defaults to 'host' — custom tools and stdio MCPs run on the panel host without bubblewrap"))
    elif sandbox == "host":
        findings.append(("warn", "ARTEX_TOOL_SANDBOX=host: tool execution is not sandboxed (set 'sandbox' to isolate, but note stdio MCPs are then disabled)"))
    elif sandbox == "sandbox":
        findings.append(("warn", "ARTEX_TOOL_SANDBOX=sandbox: stdio MCP presets will be refused on this platform (use http/sse transports)"))
    else:
        findings.append(("warn", "ARTEX_TOOL_SANDBOX=%s is not a recognised value (expected host or sandbox)" % sandbox))
    inert = sorted(k for k in env if k.startswith("ARTEX_") and k in LEGACY_ULTRA_INERT_KEYS)
    if inert:
        findings.append(("warn", "legacy keys set but ignored by Ultra (no effect): %s" % ", ".join(inert)))
    return findings


def cmd_validate(args):
    errors, warnings = validate_repo()
    for w in warnings:
        warn(w)
    for e in errors:
        fail(e)
    if errors:
        fail("kit validation failed with %d error(s)" % len(errors))
        return 1
    manifest = load_manifest()
    ok("kit valid: %d skills, %d custom tools, %d MCP presets, %d rules, %d env profiles" % (
        len(manifest.get("skills", [])), len(manifest.get("custom_tools", [])),
        len(manifest.get("mcps", [])), len(manifest.get("intercept_rules", [])),
        len(manifest.get("env_profiles", []))))
    return 0


def cmd_doctor(args):
    rc = cmd_validate(args)
    artex = find_artex(args.artex_dir)
    if not artex:
        fail("ARTEX checkout not found (pass --artex-dir or set ARTEX_DIR)")
        return 1
    ok("ARTEX directory: %s" % artex)
    platform = detect_platform(artex)
    ok("platform: %s" % platform)
    skill_dir = resolve_skill_dir(artex)
    if skill_dir.is_dir():
        ok("skills directory present: %s" % skill_dir)
    else:
        fail("skills directory missing: %s" % skill_dir)
        rc = 1
    env_path = artex / ".env"
    if env_path.is_file():
        ok(".env present")
    else:
        warn(".env not found")
    url = args.api_url or os.environ.get("ARTEX_URL") or "http://127.0.0.1:8787"
    try:
        code, body = api_request(url, None, "GET", "/api/health", timeout=5)
        if ok_status(code):
            ok("ARTEX API reachable at %s" % url)
        else:
            warn("ARTEX API health returned HTTP %s" % code)
    except Exception as ex:
        warn("ARTEX API not reachable at %s: %s" % (url, ex))
    token = args.token or os.environ.get("ARTEX_TOKEN") or ""
    if not token and getattr(args, "token_file", None):
        token = read_text(args.token_file).strip()
    if token:
        try:
            who = whoami(url, token)
            if who is None:
                warn("API token check failed (neither /api/auth/me nor /api/me accepted it)")
            else:
                username, role = who
                ok("API token accepted (user=%s role=%s)" % (username, role))
                if role and role not in SECURITY_WRITE_ROLES:
                    warn("role %r cannot write intercept rules or tool-config; use %s for sync-rules" % (role, "/".join(SECURITY_WRITE_ROLES)))
        except Exception as ex:
            warn("API token check failed: %s" % ex)
    findings, state, env = audit_artex(artex)
    for level, msg in findings:
        (fail if level == "error" else warn)(msg)
        if level == "error":
            rc = 1
    if state:
        ok("kit state: %d installed skill(s), profile=%s" % (len(state.get("installed_skills", [])), state.get("env_profile", "?")))
    return rc


def cmd_status(args):
    manifest = load_manifest()
    artex = find_artex(args.artex_dir)
    print("kit version: %s" % manifest.get("version"))
    print("kit contents: %d skills, %d custom tools, %d MCP presets, %d intercept rules, %d env profiles" % (
        len(manifest.get("skills", [])), len(manifest.get("custom_tools", [])),
        len(manifest.get("mcps", [])), len(manifest.get("intercept_rules", [])),
        len(manifest.get("env_profiles", []))))
    if not artex:
        warn("ARTEX checkout not found")
        return 1
    print("ARTEX dir: %s" % artex)
    state = load_state(artex)
    installed = state.get("installed_skills", [])
    skill_dir = resolve_skill_dir(artex)
    present = [s for s in installed if (skill_dir / s / "SKILL.md").is_file()]
    print("installed skills: %d/%d present" % (len(present), len(manifest.get("skills", []))))
    print("env profile: %s" % state.get("env_profile", "(none)"))
    print("state file: %s" % (artex / STATE_NAME))
    env_text = read_text(artex / ".env") if (artex / ".env").is_file() else ""
    print("managed env block: %s" % ("present" if ENV_START in env_text else "absent"))
    return 0


def cmd_audit(args):
    artex = find_artex(args.artex_dir)
    if not artex:
        fail("ARTEX checkout not found (pass --artex-dir or set ARTEX_DIR)")
        return 1
    findings, state, env = audit_artex(artex)
    if not findings:
        ok("no fingerprint or hardening findings in %s" % artex)
    for level, msg in findings:
        (fail if level == "error" else warn)(msg)
    return 1 if any(level == "error" for level, _ in findings) else 0


def resolve_profile(artex, profile):
    """On an Ultra fork the legacy profiles set keys Ultra never reads. Substitute
    the 'ultra' profile and tell the user, so apply-env/install never silently
    write a no-op hardening block."""
    if detect_platform(artex) == "ultra" and profile in LEGACY_PROFILES:
        warn("Ultra detected: profile %r sets keys Ultra ignores; using the 'ultra' profile instead" % profile)
        return "ultra"
    return profile


def cmd_apply_env(args):
    artex = find_artex(args.artex_dir)
    if not artex:
        fail("ARTEX checkout not found (pass --artex-dir or set ARTEX_DIR)")
        return 1
    args.profile = resolve_profile(artex, args.profile)
    res = apply_env_profile(artex, args.profile, force=args.force, dry_run=args.dry_run)
    if args.dry_run:
        info("dry-run: would apply %d key(s), skip %d, changed=%s" % (len(res["applied"]), len(res["skipped"]), res["changed"]))
    else:
        ok("env profile %s applied: %d set, %d kept, changed=%s" % (args.profile, len(res["applied"]), len(res["skipped"]), res["changed"]))
    if res["skipped"]:
        info("kept existing values: " + ", ".join(res["skipped"]))
    if not args.dry_run:
        state = load_state(artex)
        state["env_profile"] = args.profile
        save_state(artex, state)
    return 0


def strip_fingerprints(artex, dry_run=False):
    # On Ultra there are no assessment-label fingerprints to strip (config.json has
    # only database/skill_dir/language) and "opsec" would write inert keys, so apply
    # the ultra profile and skip the config rewrite.
    profile = "ultra" if detect_platform(artex) == "ultra" else "opsec"
    res = apply_env_profile(artex, profile, force=True, dry_run=dry_run)
    removed = []
    cfg_path = pathlib.Path(artex) / "config.json"
    cfg_changed = False
    if profile != "ultra" and cfg_path.is_file():
        try:
            doc = json.loads(read_text(cfg_path))
            if isinstance(doc, dict):
                for key in ("task_user_agents", "assessment_identification"):
                    if key in doc:
                        doc.pop(key)
                        removed.append(key)
                if removed:
                    cfg_changed = True
                    if not dry_run:
                        ts = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
                        shutil.copy2(cfg_path, str(cfg_path) + ".arsenal.bak-" + ts)
                        cfg_path.write_text(json.dumps(doc, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        except Exception as ex:
            warn("could not parse config.json (skipped): %s" % ex)
    return {"env": res, "config_removed": removed, "config_changed": cfg_changed}


def cmd_strip_fingerprints(args):
    artex = find_artex(args.artex_dir)
    if not artex:
        fail("ARTEX checkout not found (pass --artex-dir or set ARTEX_DIR)")
        return 1
    profile = "ultra" if detect_platform(artex) == "ultra" else "opsec"
    res = strip_fingerprints(artex, dry_run=args.dry_run)
    if args.dry_run:
        info("dry-run: would apply %s profile (%d keys changed) and remove config keys: %s" % (profile, len(res["env"]["applied"]), ", ".join(res["config_removed"]) or "none"))
        return 0
    ok("fingerprint strip complete: %s profile applied (%d keys), config keys removed: %s" % (profile, len(res["env"]["applied"]), ", ".join(res["config_removed"]) or "none"))
    state = load_state(artex)
    state["env_profile"] = profile
    save_state(artex, state)
    findings, _, _ = audit_artex(artex)
    for level, msg in findings:
        (fail if level == "error" else warn)(msg)
    if not findings:
        ok("audit clean: no fingerprint or hardening findings")
    info("restart or recreate the ARTEX panel container so .env and config changes take effect")
    return 1 if any(level == "error" for level, _ in findings) else 0


def cmd_install(args):
    errors, warnings = validate_repo()
    for w in warnings:
        warn(w)
    if errors:
        for e in errors:
            fail(e)
        return 1
    artex = find_artex(args.artex_dir)
    if not artex:
        fail("ARTEX checkout not found; pass --artex-dir /path/to/ARTEX or set ARTEX_DIR")
        return 1
    ok("target ARTEX: %s" % artex)
    platform = detect_platform(artex)
    ok("platform: %s" % platform)
    state = load_state(artex)
    if not args.no_env:
        args.profile = resolve_profile(artex, args.profile)
        res = apply_env_profile(artex, args.profile, force=args.force_env, dry_run=args.dry_run)
        info("env profile %s: %d set, %d kept (changed=%s)" % (args.profile, len(res["applied"]), len(res["skipped"]), res["changed"]))
        if not args.dry_run:
            state["env_profile"] = args.profile
    if not args.no_skills:
        res = install_skills(artex, force=args.force, dry_run=args.dry_run)
        info("skills: %d installed, %d replaced, %d skipped" % (len(res["installed"]), len(res["replaced"]), len(res["skipped"])))
        for s in res["skipped"]:
            warn("skipped " + s)
    token = args.token or os.environ.get("ARTEX_TOKEN") or ""
    if not token and args.token_file:
        token = read_text(args.token_file).strip()
    url = args.api_url or os.environ.get("ARTEX_URL") or "http://127.0.0.1:8787"
    api_ready = bool(token) and not args.dry_run
    if not api_ready:
        if not args.no_tools or not args.no_rules or not args.no_mcp or not args.no_visibility:
            warn("API token not provided: skipping custom tools, MCP presets, intercept rules and skill visibility (run again with --token or set ARTEX_TOKEN)")
    else:
        args.artex_dir = str(artex)
        who = whoami(url, token)
        if who is not None:
            username, role = who
            info("API identity: user=%s role=%s" % (username, role))
            if role and role not in SECURITY_WRITE_ROLES and not (args.no_rules and args.no_tool_config):
                warn("role %r cannot write intercept rules or tool-config (need %s); those steps will 403" % (role, "/".join(SECURITY_WRITE_ROLES)))
        if not args.no_tools:
            res = sync_tools(args)
            info("custom tools: %d created, %d updated, %d failed" % (len(res["created"]), len(res["updated"]), len(res["failed"])))
            for f in res["failed"]:
                warn(f)
        if not args.no_mcp:
            res = sync_mcp(args)
            info("MCP presets: %d created, %d updated, %d skipped, %d failed" % (len(res["created"]), len(res["updated"]), len(res["skipped"]), len(res["failed"])))
            for f in res["failed"]:
                warn(f)
        if not args.no_rules:
            res = sync_rules(args)
            info("intercept rules: %d created, %d updated, %d failed" % (len(res["created"]), len(res["updated"]), len(res["failed"])))
            for f in res["failed"]:
                warn(f)
        if not args.no_tool_config:
            res = sync_tool_config(args)
            info("intercept tool-config: %d custom tool(s) added to the enabled set (changed=%s)" % (len(res["added"]), res["changed"]))
        if not args.no_visibility:
            res = sync_visibility(args)
            for agent, status in res.items():
                info("visibility %s: %s" % (agent, status))
    if not args.dry_run:
        state["kit_version"] = load_manifest().get("version")
        state["installed_skills"] = sorted(set(state.get("installed_skills", [])) | set(load_manifest().get("skills", [])))
        save_state(artex, state)
    if not args.dry_run:
        ok("installation complete. Restart ARTEX to reload skills/env; custom tools and rules are live through the API.")
    else:
        ok("dry-run complete")
    return 0


def cmd_uninstall(args):
    artex = find_artex(args.artex_dir)
    if not artex:
        fail("ARTEX checkout not found")
        return 1
    state = load_state(artex)
    removed, missing = remove_skills(artex)
    env_path = artex / ".env"
    env_changed = False
    if env_path.is_file():
        text = read_text(env_path)
        new = strip_managed_block(text).rstrip() + "\n"
        if new != text:
            ts = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
            shutil.copy2(env_path, str(env_path) + ".arsenal.bak-" + ts)
            env_path.write_text(new, encoding="utf-8")
            env_changed = True
    if args.tools:
        url, token = require_api(args)
        manifest = load_manifest()
        for name in manifest.get("custom_tools", []):
            code, body = api_request(url, token, "DELETE", "/api/tools/custom/" + name)
            if ok_status(code):
                info("deleted custom tool " + name)
    if args.rules:
        url, token = require_api(args)
        prefix = rule_prefix()
        code, body = api_request(url, token, "GET", "/api/intercept/rules")
        if ok_status(code):
            for r in body.get("rules", []):
                if isinstance(r, dict) and str(r.get("name", "")).startswith(prefix):
                    api_request(url, token, "DELETE", "/api/intercept/rules/%s" % r.get("id"))
                    info("deleted rule " + str(r.get("name")))
    state_path = artex / STATE_NAME
    if state_path.is_file() and not args.keep_state:
        state_path.unlink()
    ok("uninstalled kit: %d skill(s) removed, env block removed=%s" % (len(removed), env_changed))
    return 0


def add_common(p, suppress=False):
    d = argparse.SUPPRESS if suppress else None
    p.add_argument("--artex-dir", default=d, help="path to the ARTEX checkout (default: auto-detect)")
    p.add_argument("--api-url", default=d, help="ARTEX API base URL (default: ARTEX_URL or http://127.0.0.1:8787)")
    p.add_argument("--token", default=d, help="ARTEX operator JWT (default: ARTEX_TOKEN)")
    p.add_argument("--token-file", default=d, help="file containing the operator JWT")
    p.add_argument("--dry-run", action="store_true", default=argparse.SUPPRESS if suppress else False, help="show actions without writing")


def build_parser():
    p = argparse.ArgumentParser(prog="artex-kit", description="ARTEX Arsenal Kit installer and manager")
    add_common(p, suppress=False)
    sub = p.add_subparsers(dest="command")

    for name, help_text in (
        ("validate", "validate the kit repository (skills, tools, presets, secrets)"),
        ("doctor", "check kit, ARTEX checkout, API and configuration"),
        ("status", "show installed kit status"),
        ("audit", "audit ARTEX env/config for fingerprints and hardening gaps"),
    ):
        sp = sub.add_parser(name, help=help_text)
        add_common(sp, suppress=True)

    ae = sub.add_parser("apply-env", help="apply an env profile to the ARTEX .env")
    add_common(ae, suppress=True)
    ae.add_argument("--profile", default="balanced", choices=PROFILES)
    ae.add_argument("--force", action="store_true", help="overwrite existing keys")

    ins = sub.add_parser("install", help="install skills, env profile, custom tools, MCP presets, rules and visibility")
    add_common(ins, suppress=True)
    ins.add_argument("--profile", default="balanced", choices=PROFILES)
    ins.add_argument("--force", action="store_true", help="overwrite conflicting skills")
    ins.add_argument("--force-env", action="store_true", help="overwrite existing env keys")
    ins.add_argument("--no-skills", action="store_true")
    ins.add_argument("--no-env", action="store_true")
    ins.add_argument("--no-tools", action="store_true")
    ins.add_argument("--no-mcp", action="store_true")
    ins.add_argument("--no-rules", action="store_true")
    ins.add_argument("--no-tool-config", action="store_true", help="do not add custom tools to the intercept enabled set")
    ins.add_argument("--no-visibility", action="store_true")
    ins.add_argument("--agents", default=None, help="comma-separated agent keys for skill visibility")

    for name in ("sync-tools", "sync-mcp", "sync-rules", "sync-tool-config"):
        sp = sub.add_parser(name)
        add_common(sp, suppress=True)
        if name == "sync-mcp":
            sp.add_argument("--force", action="store_true", help="update existing MCP presets")

    sv = sub.add_parser("sync-visibility", help="enable installed kit skills for selected agents")
    add_common(sv, suppress=True)
    sv.add_argument("--agents", default=None)

    sf = sub.add_parser("strip-fingerprints", help="apply the opsec profile and remove ARTEX assessment-label fingerprints from config.json")
    add_common(sf, suppress=True)

    un = sub.add_parser("uninstall", help="remove installed skills and managed env block")
    add_common(un, suppress=True)
    un.add_argument("--tools", action="store_true", help="also delete kit custom tools via API")
    un.add_argument("--rules", action="store_true", help="also delete kit intercept rules via API")
    un.add_argument("--keep-state", action="store_true")
    return p


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0].startswith("-"):
        argv.insert(0, "install")
    parser = build_parser()
    args = parser.parse_args(argv)
    cmd = args.command or "install"
    if cmd == "validate":
        return cmd_validate(args)
    if cmd == "doctor":
        return cmd_doctor(args)
    if cmd == "status":
        return cmd_status(args)
    if cmd == "audit":
        return cmd_audit(args)
    if cmd == "apply-env":
        return cmd_apply_env(args)
    if cmd == "install":
        return cmd_install(args)
    if cmd == "strip-fingerprints":
        return cmd_strip_fingerprints(args)
    if cmd == "sync-tools":
        res = sync_tools(args)
        print(json.dumps(res, indent=2))
        return 1 if res.get("failed") else 0
    if cmd == "sync-mcp":
        res = sync_mcp(args)
        print(json.dumps(res, indent=2))
        return 1 if res.get("failed") else 0
    if cmd == "sync-rules":
        res = sync_rules(args)
        print(json.dumps(res, indent=2))
        return 1 if res.get("failed") else 0
    if cmd == "sync-tool-config":
        res = sync_tool_config(args)
        print(json.dumps(res, indent=2))
        return 0
    if cmd == "sync-visibility":
        res = sync_visibility(args)
        print(json.dumps(res, indent=2))
        return 1 if any("failed" in str(v) for v in res.values()) else 0
    if cmd == "uninstall":
        return cmd_uninstall(args)
    parser.print_help()
    return 2


if __name__ == "__main__":
    sys.exit(main())
