# AdamsARTEX (ARTEX-Ultra fork) — developer targets.
#
# The headline target is `verify`: it proves, against a real PostgreSQL, that
# the AdamsARTEX arsenal seeds itself natively when the platform boots. See
# scripts/verify-runtime.sh for exactly what it checks and why.

.DEFAULT_GOAL := help
.PHONY: help build test test-db docs-links verify

help: ## Show this help
	@grep -hE '^[a-zA-Z0-9_-]+:.*?## ' $(MAKEFILE_LIST) \
		| awk 'BEGIN{FS=":.*?## "}{printf "  \033[36m%-12s\033[0m %s\n",$$1,$$2}'

build: ## Build the artex backend binary
	go build ./...

test: ## Unit tests (no database; DB integration tests skip themselves)
	go test ./... -count=1

test-db: ## DB integration tests against $ARTEX_PG_DSN (must be set)
	@test -n "$(ARTEX_PG_DSN)" || { echo "set ARTEX_PG_DSN first, or use 'make verify'"; exit 1; }
	go test ./server/ ./db/ -count=1

docs-links: ## Internal doc link/image/anchor merge gate
	python3 -I scripts/check-doc-links.py

verify: ## Runtime proof: boot the real binary, confirm the arsenal seeds natively (needs docker)
	bash scripts/verify-runtime.sh
