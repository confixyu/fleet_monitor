# Punto de entrada único. Claude Code y los humanos usan los mismos comandos.
COMPOSE = docker compose -f infra/docker-compose.yml
BACKEND = services/backend

.PHONY: keys device-token evals clean iac-check up down logs ps lint typecheck lint-imports test test-integration check dashboard-test mobile-test load verify-load

up: ; $(COMPOSE) up -d --build
down: ; $(COMPOSE) down
logs: ; $(COMPOSE) logs -f
ps: ; $(COMPOSE) ps
clean: ; @read -p "Esto borra los volúmenes (datos de Kafka y PostgreSQL). ¿Continuar? [s/N] " ans && [ "$$ans" = "s" ] && $(COMPOSE) down -v

lint: ; cd $(BACKEND) && uv run ruff check . && uv run ruff format --check .
typecheck: ; cd $(BACKEND) && uv run mypy src
lint-imports: ; cd $(BACKEND) && uv run lint-imports
test: ; cd $(BACKEND) && uv run pytest -m "not integration"
test-integration: ; cd $(BACKEND) && uv run pytest -m integration
check: lint typecheck lint-imports test
evals: ; cd $(BACKEND) && uv run pytest -m evals    # evals del agente con el modelo real configurado

dashboard-test: ; cd apps/dashboard && pnpm lint && pnpm typecheck && pnpm test
mobile-test: ; cd apps/mobile && dart format --set-exit-if-changed . && flutter analyze && flutter test

# Seguridad (ADR-017): par de claves Ed25519 para firmar tokens. La privada nunca sale de secrets/.
keys: ; mkdir -p secrets && chmod 700 secrets && for k in device session; do openssl genpkey -algorithm ed25519 -out secrets/$${k}_signing_private.pem && openssl pkey -in secrets/$${k}_signing_private.pem -pubout -out secrets/$${k}_signing_public.pem && chmod 600 secrets/$${k}_signing_private.pem; done
# Se implementa en el bloque 3 (script de aprovisionamiento en tools/)
device-token: ; cd $(BACKEND) && uv run python -m fleet.shared.provisioning --device $(DEVICE) --vehicle $(VEHICLE)

# IaC: valida sin desplegar (ADR-015)
iac-check: ; cd infra/terraform && terraform fmt -check -recursive && terraform init -backend=false -input=false && terraform validate && tflint --init && tflint && checkov -d . --framework terraform --compact --quiet --skip-download

# Bloque 6 (caos y carga): se completan al implementar tools/load
load: ; $(COMPOSE) --profile load run --rm k6
verify-load: ; $(COMPOSE) --profile load run --rm verify-load
