#!/usr/bin/env bash
#
# verify-runtime.sh — prove the AdamsARTEX arsenal seeds itself natively at
# startup in the ARTEX-Ultra fork, end to end, against a REAL PostgreSQL.
#
# WHY THIS EXISTS
#   `go build` + unit tests prove the code compiles and the seed SQL matches the
#   schema. They do NOT prove the thing that actually matters for this fork:
#   that the real `cmd/artex` binary, booting from an empty database through its
#   genuine startup path (server.go), populates the arsenal — and that doing so
#   again is idempotent and does not resurrect content an operator deleted.
#   This script reproduces exactly that, so anyone can re-prove it in minutes.
#
# WHAT IT CHECKS (each step fails the script on mismatch)
#   1. Content   — `go test ./server -run TestArsenalSeed` runs the real seed
#                  methods against a live schema and asserts every embedded tool,
#                  rule and MCP preset key lands (key-level, not just counts).
#   2. Wiring    — the real binary boots from an EMPTY db and logs the four
#                  [arsenal] seed lines with no panic/fatal; the HTTP API answers.
#   3. Persisted — the seeded rows are actually in the database (not just logged):
#                  custom tools == number of custom-tools/*.json shipped, every
#                  MCP preset disabled, all four one-time seed flags set, and
#                  per-agent skill visibility populated (strict curation: the
#                  pentest agent sees some skills but far fewer than exist).
#   4. Idempotent + operator-safe — delete one arsenal tool, boot again: the
#                  second boot logs NO [arsenal] seed lines (one-time flags short
#                  -circuit it) and the deleted tool is NOT resurrected.
#
# REQUIREMENTS
#   docker (a running daemon), go, and this repo checked out. The script manages
#   its own throwaway postgres:16-alpine container (same image CI uses) and
#   removes it on exit. Nothing touches your working tree.
#
# USAGE
#   make verify            # or: bash scripts/verify-runtime.sh
#   PGPORT=55999 make verify
#
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

PG_IMAGE="${PG_IMAGE:-postgres:16-alpine}"
PG_CONTAINER="${PG_CONTAINER:-artex-verify-pg}"
PGPORT="${PGPORT:-55432}"
WORK="$(mktemp -d)"
BIN="$WORK/artex"
APIADDR="127.0.0.1:${APIPORT:-8787}"

pass() { printf '  \033[32mPASS\033[0m %s\n' "$1"; }
info() { printf '\033[1m==> %s\033[0m\n' "$1"; }
die()  { printf '  \033[31mFAIL\033[0m %s\n' "$1" >&2; exit 1; }

cleanup() {
  set +e
  # Reap the backgrounded server quietly (wait absorbs bash's "Killed" notice).
  if [ -n "${BOOT_PID:-}" ]; then
    { kill -KILL "$BOOT_PID" && wait "$BOOT_PID"; } 2>/dev/null
  fi
  docker rm -f "$PG_CONTAINER" >/dev/null 2>&1
  rm -rf "$WORK"
}
trap cleanup EXIT

command -v docker >/dev/null || die "docker not found (needed for throwaway PostgreSQL)"
docker info >/dev/null 2>&1 || die "docker daemon not reachable — start it, then re-run"
command -v go >/dev/null || die "go not found"

psql() { docker exec "$PG_CONTAINER" psql -U artex -tAc "$1"; }
db()   { docker exec "$PG_CONTAINER" psql -U artex -d "$1" -tAc "$2"; }

# --- throwaway PostgreSQL (same image as CI) -------------------------------
info "Starting throwaway PostgreSQL ($PG_IMAGE) on 127.0.0.1:$PGPORT"
docker rm -f "$PG_CONTAINER" >/dev/null 2>&1 || true
docker run -d --name "$PG_CONTAINER" \
  -e POSTGRES_USER=artex -e POSTGRES_PASSWORD=artex -e POSTGRES_DB=artex \
  -p "$PGPORT:5432" "$PG_IMAGE" >/dev/null
for _ in $(seq 1 30); do
  docker exec "$PG_CONTAINER" pg_isready -U artex >/dev/null 2>&1 && break
  sleep 1
done
docker exec "$PG_CONTAINER" pg_isready -U artex >/dev/null 2>&1 || die "postgres did not become ready"
pass "postgres ready"

# --- step 1: content assertions via the live-DB integration test -----------
info "Step 1/4 — content: TestArsenalSeed against a live schema (key-level)"
ARTEX_PG_DSN="postgres://artex:artex@127.0.0.1:$PGPORT/artex?sslmode=disable" \
  go test ./server/ -run TestArsenalSeed -count=1 >/dev/null 2>"$WORK/gotest.log" \
  || { cat "$WORK/gotest.log"; die "integration test failed"; }
pass "every embedded tool/rule/MCP-preset key seeds correctly"

# --- step 2: real binary boots from an EMPTY database -----------------------
info "Step 2/4 — wiring: boot cmd/artex from an empty database"
go build -o "$BIN" ./cmd/artex
db artex "select 1" >/dev/null  # ensure server is live
docker exec "$PG_CONTAINER" createdb -U artex artex_boot
DSN="postgres://artex:artex@127.0.0.1:$PGPORT/artex_boot?sslmode=disable"
ARTEX_PG_DSN="$DSN" "$BIN" -addr "$APIADDR" -proxy '' -data "$WORK/data1" \
  >"$WORK/boot1.log" 2>&1 &
BOOT_PID=$!
for _ in $(seq 1 30); do
  grep -q 'backend listening' "$WORK/boot1.log" 2>/dev/null && break
  kill -0 "$BOOT_PID" 2>/dev/null || { cat "$WORK/boot1.log"; die "binary exited during boot"; }
  sleep 1
done
grep -q 'backend listening' "$WORK/boot1.log" || { cat "$WORK/boot1.log"; die "binary never listened"; }
grep -qiE 'panic|fatal' "$WORK/boot1.log" && { cat "$WORK/boot1.log"; die "panic/fatal during boot"; }
for line in \
  'seeded .* custom tools' \
  'seeded .* intercept rules' \
  'registered .* custom tools into the intercept-enabled set' \
  'seeded .* MCP presets'; do
  grep -qE "\[arsenal\] $line" "$WORK/boot1.log" || die "missing arsenal seed log: $line"
done
curl -s --noproxy 127.0.0.1 "http://$APIADDR/api/health" | grep -q '"ok":true' \
  || die "health endpoint did not report ok"
pass "clean boot, four [arsenal] seed lines, API healthy"

# --- step 3: seeded rows are actually persisted ----------------------------
info "Step 3/4 — persisted: verify the arsenal landed in the database"
EXPECT_TOOLS=$(git ls-files 'custom-tools/*.json' | wc -l | tr -d ' ')
GOT_TOOLS=$(db artex_boot "select count(*) from tools where system=false")
[ "$GOT_TOOLS" = "$EXPECT_TOOLS" ] || die "custom tools: got $GOT_TOOLS, shipped $EXPECT_TOOLS JSON files"
pass "custom tools persisted: $GOT_TOOLS (== custom-tools/*.json shipped)"

MCP_TOTAL=$(db artex_boot "select count(*) from mcp_servers")
MCP_ENABLED=$(db artex_boot "select count(*) from mcp_servers where enabled=true")
[ "$MCP_TOTAL" -gt 0 ] || die "no MCP presets seeded"
[ "$MCP_ENABLED" = "0" ] || die "$MCP_ENABLED MCP presets enabled — arsenal presets must ship disabled"
pass "MCP presets persisted: $MCP_TOTAL, all disabled"

FLAGS=$(db artex_boot "select count(*) from settings where key like 'arsenal%'")
[ "$FLAGS" = "4" ] || die "expected 4 one-time arsenal seed flags, found $FLAGS"
pass "one-time seed flags set: $FLAGS/4"

TOTAL_SKILLS=$(ls -d skills/*/ | wc -l | tr -d ' ')
PENTEST_SKILLS=$(db artex_boot \
  "select count(*) from agent_skill_visibility v join agents a on a.id=v.agent_id where a.key='pentest'")
[ "$PENTEST_SKILLS" -gt 0 ] || die "pentest agent has no curated skills"
[ "$PENTEST_SKILLS" -lt "$TOTAL_SKILLS" ] \
  || die "pentest sees $PENTEST_SKILLS of $TOTAL_SKILLS — strict curation not applied"
pass "strict curation applied: pentest sees $PENTEST_SKILLS of $TOTAL_SKILLS skills"

# --- step 4: idempotency + operator deletions survive restart --------------
info "Step 4/4 — idempotent + operator-safe: delete a tool, reboot"
kill -TERM "$BOOT_PID" 2>/dev/null || true
for _ in $(seq 1 10); do kill -0 "$BOOT_PID" 2>/dev/null || break; sleep 1; done
kill -KILL "$BOOT_PID" 2>/dev/null || true
VICTIM=$(db artex_boot "select key from tools where system=false order by key limit 1")
db artex_boot "delete from tools where key='$VICTIM'" >/dev/null
ARTEX_PG_DSN="$DSN" "$BIN" -addr "$APIADDR" -proxy '' -data "$WORK/data2" \
  >"$WORK/boot2.log" 2>&1 &
BOOT_PID=$!
for _ in $(seq 1 30); do
  grep -q 'backend listening' "$WORK/boot2.log" 2>/dev/null && break
  kill -0 "$BOOT_PID" 2>/dev/null || { cat "$WORK/boot2.log"; die "binary exited on restart"; }
  sleep 1
done
grep -qE '\[arsenal\] seeded' "$WORK/boot2.log" \
  && die "re-seeded on restart — one-time flags not honored"
RESURRECTED=$(db artex_boot "select count(*) from tools where key='$VICTIM'")
[ "$RESURRECTED" = "0" ] || die "deleted arsenal tool '$VICTIM' was resurrected on restart"
pass "no re-seed on restart; operator-deleted tool '$VICTIM' stayed deleted"

printf '\n\033[32m✔ runtime verification passed\033[0m — arsenal seeds natively, persists, curates, and is idempotent.\n'
