# Local development. See README.md, "Run locally".
.PHONY: dev
dev: ## Postgres (Docker) + migrations + demo seed + API :8000 + dashboard :5174. Ctrl+C stops all.
	@./scripts/dev.sh
