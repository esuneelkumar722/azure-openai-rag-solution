.PHONY: dev-backend dev-frontend test test-unit test-integration lint ingest build push deploy destroy

# ── Local development ──────────────────────────────────────────────────────────
dev-backend:
	cd app/backend && python main.py

dev-frontend:
	cd app/frontend && npm run dev

# ── Testing ────────────────────────────────────────────────────────────────────
test:
	pytest tests/ -v
	cd app/frontend && npx vitest run

test-unit:
	pytest tests/unit -v

test-integration:
	pytest tests/integration -v

test-frontend:
	cd app/frontend && npx vitest run

lint:
	ruff check app/backend tests
	cd app/frontend && npx tsc --noEmit

# ── Document ingestion ─────────────────────────────────────────────────────────
ingest:
	cd app/backend && python prepdocs.py --dir ../../data/

# ── Evaluation ─────────────────────────────────────────────────────────────────
eval:
	python evals/evaluate.py --endpoint http://localhost:8000

# ── Docker / ACR / Container Apps ─────────────────────────────────────────────
# Resource identifiers are resolved from Terraform outputs at recipe-evaluation
# time so they stay in sync with the deployed environment automatically.
# Requires: cd infra && terraform init (run once after checkout)

_tf-registry:
	$(eval REGISTRY := $(shell terraform -chdir=infra output -raw container_registry_server))
	$(eval ACR_NAME := $(shell echo "$(REGISTRY)" | cut -d. -f1))

_tf-app:
	$(eval APP_NAME := $(shell terraform -chdir=infra output -raw container_app_name))
	$(eval RG       := $(shell terraform -chdir=infra output -raw resource_group_name))

build: _tf-registry _tf-app
	az acr build \
		--registry $(ACR_NAME) \
		--resource-group $(RG) \
		--image backend:latest \
		--file app/backend/Dockerfile \
		.

deploy: _tf-registry _tf-app
	az containerapp update \
		--name $(APP_NAME) \
		--resource-group $(RG) \
		--image $(REGISTRY)/backend:latest

# ── Infrastructure ─────────────────────────────────────────────────────────────
tf-apply:
	cd infra && terraform apply

destroy:
	cd infra && terraform destroy
