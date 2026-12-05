# Punto de entrada único. Claude Code y los humanos usan los mismos comandos.
COMPOSE = docker compose -f infra/docker-compose.yml
BACKEND = services/backend

.PHONY: keys device-token evals clean iac-check spec-check up down logs ps lint typecheck lint-imports test test-integration check dashboard-test mobile-test load verify-load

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
check: lint typecheck lint-imports test spec-check
evals: ; cd $(BACKEND) && uv run pytest -m evals    # evals del agente con el modelo real configurado

dashboard-test: ; cd apps/dashboard && pnpm lint && pnpm typecheck && pnpm test
mobile-test: ; cd apps/mobile && dart format --set-exit-if-changed . && flutter analyze && flutter test

# Seguridad (ADR-017): par de claves Ed25519 para firmar tokens. La privada nunca sale de secrets/.
keys: ; mkdir -p secrets && chmod 700 secrets && for k in device session; do openssl genpkey -algorithm ed25519 -out secrets/$${k}_signing_private.pem && openssl pkey -in secrets/$${k}_signing_private.pem -pubout -out secrets/$${k}_signing_public.pem && chmod 600 secrets/$${k}_signing_private.pem; done
# Aprovisionamiento de dispositivos (ADR-017): lo implementa el change walking-skeleton; la clave privada de dispositivos solo existe en ese script
device-token: ; @echo "Pendiente: lo implementa el change walking-skeleton (ADR-017)" && exit 1

# OpenSpec: valida specs y changes en modo estricto
# openspec doctor sale con código 0 aunque avise (p. ej. reglas ignoradas por YAML mal formado) y escribe
# los avisos en stderr: se falla si el código no es 0 o si stderr no está vacío (AUD-009)
spec-check:
	openspec validate --all --strict
	@err=$$(openspec doctor 2>&1 >/dev/null); status=$$?; \
		if [ $$status -ne 0 ] || [ -n "$$err" ]; then \
			echo "$$err" >&2; echo "openspec doctor reporta avisos: corrige openspec/config.yaml" >&2; exit 1; fi; \
		echo "openspec doctor: sin avisos"

# IaC: valida sin desplegar (ADR-015)
iac-check: ; cd infra/terraform && terraform fmt -check -recursive && terraform init -backend=false -input=false && terraform validate && tflint --init && tflint && checkov -d . --framework terraform --compact --quiet --skip-download

# Carga y caos (ADR-016): se completan con el change que implemente tools/load
load: ; $(COMPOSE) --profile load run --rm k6
verify-load: ; $(COMPOSE) --profile load run --rm verify-load
