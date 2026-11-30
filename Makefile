# Local development and the production deploy. See README.md and docs/deploy-plan.md.
.PHONY: dev migrate-prod seed-prod e2e-prod precompute

dev: ## Postgres (Docker) + migrations + demo seed + API :8000 + dashboard :5174. Ctrl+C stops all.
	@./scripts/dev.sh

migrate-prod: ## Apply migrations to production (PROD_DATABASE_URL in .env). Asks first.
	@cd api && uv run --env-file ../.env python -m scripts.prod migrate

seed-prod: ## Add the 3 SIMULATED examples to production (skips existing). Asks first.
	@cd api && uv run --env-file ../.env python -m scripts.prod seed

e2e\:prod: ## Playwright against the deployed site: PROD_WEB_URL=... PROD_API_URL=... make e2e:prod
	@cd web && npm run e2e:prod

e2e-prod: e2e\:prod

precompute: ## Rebuild the Playground's precomputed results after changing the engine.
	@cd api && uv run python -m scripts.precompute_playground
