PYTHON := .venv/bin/python
RUFF := .venv/bin/ruff
MYPY := .venv/bin/mypy
PYTEST := .venv/bin/pytest
UV := .venv/bin/uv
# The installer that must be on PATH. Override to point at a private uv build:
#   make install UV_CMD=/opt/uv/bin/uv
UV_CMD ?= uv
IMAGE ?= reelme-companion
TLS_CERT ?= infra/tls/studio.crt
TLS_KEY ?= infra/tls/studio.key
TAG ?= 0.2.0
COV_PACKAGES := --cov=reliability_kit --cov=drone_contracts --cov=dynamic_config_loader --cov=drone_fc_bridge \
	--cov=drone_failsafe_monitor --cov=drone_control_arbiter --cov=drone_safety_guardrails \
	--cov=flight_skill_library --cov=agentic_flight_director --cov=drone_obstacle_avoid \
	--cov=scene_env_classifier --cov=video_360_stitcher --cov=mission_bundle_sdk \
	--cov=vision_subject_tracker --cov=media_beat_director --cov=privacy_compliance \
	--cov=ai_reframe_engine

.PHONY: help install lint format typecheck test coverage audit docker-build docker-run \
        docker-smoke check codegen-contracts check-codegen security-scan run sim-up \
        build-ui-if-missing lan-doctor serve halt

help:
	@grep -E '^[a-zA-Z_-]+:.*?## .*$$' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[36m%-18s\033[0m %s\n", $$1, $$2}'

install: ## Resolve the locked dependency set into .venv (reproducible)
	@command -v $(UV_CMD) >/dev/null 2>&1 || { \
		echo "install: '$(UV_CMD)' not found (uv resolves the locked dependency set)"; \
		echo "  curl -LsSf https://astral.sh/uv/install.sh | sh"; \
		echo "  . \"$$HOME/.local/bin/env\"   # or: export PATH=\"$$HOME/.local/bin:\$$PATH\""; \
		echo "  then re-run make install (or: make install UV_CMD=$$HOME/.local/bin/uv)"; \
		exit 127; }
	$(UV_CMD) sync --frozen --all-packages --dev --extra capture

lint: ## Ruff + import/kit boundaries + kit packaging + zero-hardcoding + RLS + IaC + compose + PWA eslint
	$(RUFF) check packages apps/drone_reel_me services infra/ci infra/observability infra/ota tests sim
	$(PYTHON) infra/ci/check_import_boundaries.py
	$(PYTHON) infra/ci/check_kit_boundaries.py
	$(PYTHON) infra/ci/check_kit_packaging.py
	$(PYTHON) infra/ci/check_workflows.py
	$(PYTHON) infra/ci/check_ci_parity.py
	$(PYTHON) infra/ci/check_package_manifests.py
	$(PYTHON) infra/ci/check_zero_hardcoding.py
	$(PYTHON) infra/ci/check_rls_coverage.py
	$(PYTHON) infra/ci/check_iac.py
	$(PYTHON) infra/ci/verify_compose_digests.py
	bash -n infra/docker/netem_apply.sh
	bash -n infra/reel_studio/dev_cert.sh infra/reel_studio/lan_doctor.sh
	bash -n start.sh stop.sh scripts/studio-lib.sh
	npm --prefix apps/operator-pwa run lint
	npm --prefix apps/reel-studio-ui run lint

format: ## Apply ruff formatting/fixes
	$(RUFF) check --fix packages apps/drone_reel_me services infra/ci infra/observability infra/ota tests sim
	$(RUFF) format packages apps/drone_reel_me services infra/ci infra/observability infra/ota tests sim

typecheck: ## MyPy strict over every package + service, then the PWA
	$(MYPY) --explicit-package-bases packages/reliability-kit/src packages/drone-contracts/src packages/dynamic-config-loader/src packages/drone-fc-bridge/src packages/drone-failsafe-monitor/src packages/drone-control-arbiter/src packages/drone-safety-guardrails/src packages/flight-skill-library/src packages/agentic-flight-director/src packages/drone-obstacle-avoid/src packages/scene-env-classifier/src packages/video-360-stitcher/src packages/mission-bundle-sdk/src packages/vision-subject-tracker/src packages/media-beat-director/src packages/privacy-compliance/src packages/ai-reframe-engine/src apps/drone_reel_me services infra/ci infra/observability infra/ota sim/physics_engine.py sim/netem.py sim/scripts/render_bridge_config.py
	npm --prefix apps/operator-pwa run typecheck
	npm --prefix apps/operator-pwa run build
	npm --prefix apps/reel-studio-ui run typecheck
	npm --prefix apps/reel-studio-ui run build

test: ## Unit + integration + scenario tests, contract gates, gateway soak, PWA tests
	$(PYTEST) $(COV_PACKAGES) --cov-branch --cov-report=term-missing --cov-fail-under=90
	$(PYTHON) infra/ci/codegen_contracts.py --check
	$(PYTHON) infra/ci/check_protocol_compat.py
	$(PYTHON) infra/ci/run_soak_check.py --mode gateway --duration-s 0.4
	npm --prefix apps/operator-pwa run test
	npm --prefix apps/reel-studio-ui run test

coverage: ## HTML coverage report for the Python packages
	$(PYTEST) $(COV_PACKAGES) --cov-branch --cov-report=term-missing --cov-report=html

audit: ## Supply-chain audit of the locked dependency set (pip-audit)
	@$(PYTHON) -c "import pip_audit" 2>/dev/null || (echo "pip-audit not installed: .venv/bin/pip install pip-audit" && exit 1)
	$(UV) export --frozen --no-emit-project --format requirements-txt > .audit-requirements.txt
	$(PYTHON) -m pip_audit -r .audit-requirements.txt --strict --progress-spinner off
	@rm -f .audit-requirements.txt

docker-build: ## Multi-stage production image
	docker build --build-arg UV_VERSION=$${UV_VERSION:-0.14.0} -t $(IMAGE):$(TAG) -f Dockerfile .

docker-smoke: docker-build ## Assert the image runs as non-root and serves /readyz
	@test "$$(docker run --rm --entrypoint id -u $(IMAGE):$(TAG))" = "10001" || \
		(echo "runtime image must run as UID 10001" && exit 1)
	docker run --rm -d --name reelme-smoke -p 18080:8080 \
		-e REELME_JWT_SECRET=$$$$(openssl rand -hex 32) $(IMAGE):$(TAG)
	@sleep 6; curl -fsS http://127.0.0.1:18080/readyz | head -c 200; echo
	docker rm -f reelme-smoke

docker-run: ## Run the gateway image locally on :8080
	docker run --rm -p 8080:8080 --env-file .env $(IMAGE):$(TAG)

ui: ## Build the React studio UI (apps/reel-studio-ui → dist, served by the studio)
	npm --prefix apps/reel-studio-ui ci
	npm --prefix apps/reel-studio-ui run build

build-ui-if-missing:
	@test -f apps/reel-studio-ui/dist/index.html || $(MAKE) --no-print-directory ui

studio: build-ui-if-missing ## Run the reel studio slice (phone capture → vertical reel) on :8099
	$(PYTHON) -m services.reel_studio.main

serve: ## Start the studio in the background (builds .venv, UI and cert if missing)
	./start.sh

halt: ## Stop the studio started by make serve / ./start.sh
	./stop.sh

cert: ## Issue a self-signed TLS cert for phone/LAN access (infra/tls/studio.{crt,key})
	bash infra/reel_studio/dev_cert.sh

lan-doctor: ## Print the URL a phone should open (detects WSL/NAT, checks cert + port)
	bash infra/reel_studio/lan_doctor.sh $(or $(STUDIO_PORT),8099)

studio-lan: build-ui-if-missing ## Run the studio over HTTPS so a phone on the LAN can use its camera
	REEL_STUDIO_TLS_CERT=$(TLS_CERT) REEL_STUDIO_TLS_KEY=$(TLS_KEY) $(PYTHON) -m services.reel_studio.main

run: ## Run the gateway from source (config is validated before the socket opens)
	$(PYTHON) -m services.gateway.main

check: lint typecheck test ## Everything CI runs, in order

codegen-contracts: ## Regenerate TS/Zod contracts from JSON Schemas
	$(PYTHON) infra/ci/codegen_contracts.py

check-codegen: ## Verify generated contracts are up to date
	$(PYTHON) infra/ci/codegen_contracts.py --check

security-scan: ## Advisory scan (Trivy/Syft are enforced in GitHub Actions)
	@echo "[security-scan] Advisory only; CI enforces the container + dependency gates."
	@command -v trivy >/dev/null 2>&1 && trivy fs --severity HIGH,CRITICAL . || echo "trivy not installed locally."
	@command -v syft >/dev/null 2>&1 && syft dir:. -o cyclonedx-json=sbom.cdx.json || echo "syft not installed locally."

sim-up: ## Launch the Gazebo/PX4 digital twin
	bash sim/scripts/launch_sim.sh --world $${WORLD:-park} --profile $${PROFILE:-micro_under_2kg} $${HEADLESS:+--headless}
