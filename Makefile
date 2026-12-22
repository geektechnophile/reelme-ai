PYTHON := .venv/bin/python
RUFF := .venv/bin/ruff
MYPY := .venv/bin/mypy
PYTEST := .venv/bin/pytest

.PHONY: lint typecheck test codegen-contracts check-codegen security-scan sim-up

lint:
	$(RUFF) check packages apps/drone_reel_me services infra/ci infra/observability infra/ota tests sim
	$(PYTHON) infra/ci/check_import_boundaries.py
	$(PYTHON) infra/ci/check_zero_hardcoding.py
	npm --prefix apps/operator-pwa run lint

typecheck:
	$(MYPY) --explicit-package-bases packages/drone-contracts/src packages/dynamic-config-loader/src packages/drone-fc-bridge/src packages/drone-failsafe-monitor/src packages/drone-control-arbiter/src packages/drone-safety-guardrails/src packages/flight-skill-library/src packages/agentic-flight-director/src packages/drone-obstacle-avoid/src packages/scene-env-classifier/src packages/video-360-stitcher/src packages/mission-bundle-sdk/src packages/vision-subject-tracker/src packages/media-beat-director/src packages/privacy-compliance/src packages/ai-reframe-engine/src apps/drone_reel_me services infra/ci infra/observability infra/ota
	npm --prefix apps/operator-pwa run typecheck

test:
	$(PYTEST) --cov=drone_contracts --cov=dynamic_config_loader --cov=drone_fc_bridge --cov=drone_failsafe_monitor --cov=drone_control_arbiter --cov=drone_safety_guardrails --cov=flight_skill_library --cov=agentic_flight_director --cov=drone_obstacle_avoid --cov=scene_env_classifier --cov=video_360_stitcher --cov=mission_bundle_sdk --cov=vision_subject_tracker --cov=media_beat_director --cov=privacy_compliance --cov=ai_reframe_engine --cov-branch --cov-report=term-missing --cov-fail-under=90
	$(PYTHON) infra/ci/check_protocol_compat.py
	npm --prefix apps/operator-pwa run test

codegen-contracts:
	$(PYTHON) infra/ci/codegen_contracts.py

check-codegen:
	$(PYTHON) infra/ci/codegen_contracts.py --check

security-scan:
	@echo "[security-scan] Running SBOM/CVE stub (full Syft/Trivy/Cosign gates activate in S15-T4)."
	@command -v trivy >/dev/null 2>&1 && trivy fs --severity HIGH,CRITICAL . || echo "trivy not installed locally; enforced in GitHub Actions."
	@command -v syft >/dev/null 2>&1 && syft dir:. -o cyclonedx-json=sbom.cdx.json || echo "syft not installed locally; enforced in GitHub Actions."

sim-up:
	bash sim/scripts/launch_sim.sh --world $${WORLD:-park} --profile $${PROFILE:-micro_under_2kg} $${HEADLESS:+--headless}
