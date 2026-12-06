# Punto de entrada único. Claude Code y los humanos usan los mismos comandos.
# `.env` lives at the repository root; Compose would look for it next to the compose file.
COMPOSE = docker compose $(if $(wildcard .env),--env-file .env) -f infra/docker-compose.yml
# Adds the unauthenticated Kafka listener on 127.0.0.1 (debug only; see docker-compose.debug.yml)
COMPOSE_DEBUG = $(COMPOSE) -f infra/docker-compose.debug.yml
BACKEND = services/backend
DB_SECRETS = db_admin_password processor_rw_password verify_ro_password fleet_api_password

.PHONY: up-debug keys db-secrets device-token load-tokens evals clean iac-check spec-check up down logs ps lint typecheck lint-imports test test-integration check dashboard-test mobile-test load verify-load

up: db-secrets ; $(COMPOSE) up -d --build --wait
# Like `up`, plus a Kafka listener for host tools on 127.0.0.1:$KAFKA_PUBLISH_PORT (29092 by default).
# RISK: it has no authentication, so any local process can publish to telemetry.raw.v1 with any
# vehicle_id, skipping the device token. Run `make up` again to close it.
up-debug: db-secrets ; $(COMPOSE_DEBUG) up -d --build --wait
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
# Contraseñas de la base de datos: un archivo por secreto, generado una sola vez (no se pisa uno existente).
# Los archivos son legibles (644) y no más restrictivos (600/640) porque cada uno lo leen contenedores con UIDs
# distintos al del anfitrión: db_admin_password lo leen `db` (usuario postgres, UID 1000) y `db-migrate`
# (UID 10001); Compose monta los secretos como bind mounts sin cambiar propietario ni modo (uid/gid/mode
# solo existen en Swarm). secrets/ (700) es la barrera: nadie más en el anfitrión llega al archivo.
db-secrets:
	@mkdir -p secrets && chmod 700 secrets
	@for f in $(DB_SECRETS); do \
		if [ ! -f secrets/$$f ]; then openssl rand -hex 24 > secrets/$$f && chmod 644 secrets/$$f && echo "creado secrets/$$f"; fi; \
	done

# Aprovisionamiento de dispositivos (ADR-017): la clave privada de dispositivos solo la lee este script, en el anfitrión
# Requiere el sistema levantado (consulta la base de datos con el rol verify_ro en 127.0.0.1:$DB_PORT, 5432 por defecto)
device-token:
	@test -n "$(DEVICE)" && test -n "$(VEHICLE)" || { echo "uso: make device-token DEVICE=<device_id> VEHICLE=<vehicle_id>" >&2; exit 2; }
	@cd $(BACKEND) && uv run python scripts/provision_devices.py device --device "$(DEVICE)" --vehicle "$(VEHICLE)"
# Un token por dispositivo semilla en secrets/k6-device-tokens.json (ignorado por git), válidos 1 día
load-tokens: ; cd $(BACKEND) && uv run python scripts/provision_devices.py bulk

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
# tflint local si está instalado; si no, su imagen oficial fijada (no está en Homebrew), con el código en solo lectura
TFLINT := $(shell command -v tflint >/dev/null 2>&1 && echo tflint || echo docker run --rm -v $(CURDIR)/infra/terraform:/data:ro -w /data ghcr.io/terraform-linters/tflint:v0.66.0)
iac-check: ; cd infra/terraform && terraform fmt -check -recursive && terraform init -backend=false -input=false && terraform validate && $(TFLINT) --init && $(TFLINT) && checkov -d . --framework terraform --compact --quiet --skip-download

# Carga y caos (ADR-016). `load` necesita `make up` y `make load-tokens`; el contenedor de k6 escribe en tools/load/results
load:
	mkdir -p tools/load/results && chmod a+w tools/load/results
	$(COMPOSE) --profile load run --rm -T k6
# Compara la última corrida (tools/load/results/summary.json) con la base de datos con el rol verify_ro
verify-load: ; python3 tools/load/verify.py
