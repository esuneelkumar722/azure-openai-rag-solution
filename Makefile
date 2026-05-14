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
REGISTRY   := acraoairagdevimjsi0.azurecr.io
APP_NAME   := ca-aoairag-dev
RG         := rg-aoairag-dev

build:
	az acr build \
		--registry acraoairagdevimjsi0 \
		--resource-group $(RG) \
		--image backend:latest \
		--file app/backend/Dockerfile \
		.

deploy:
	az containerapp update \
		--name $(APP_NAME) \
		--resource-group $(RG) \
		--image $(REGISTRY)/backend:latest

# ── Infrastructure ─────────────────────────────────────────────────────────────
tf-apply:
	cd infra && terraform apply

destroy:
	cd infra && terraform destroy
