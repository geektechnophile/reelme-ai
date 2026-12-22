#!/usr/bin/env bash
set -euo pipefail

WORLD="park"
PROFILE="micro_under_2kg"
HEADLESS=""
DRY_RUN=0

while [[ $# -gt 0 ]]; do
  case "$1" in
    --world) WORLD="$2"; shift 2 ;;
    --profile) PROFILE="$2"; shift 2 ;;
    --headless) HEADLESS="-s --headless-rendering"; shift ;;
    --dry-run) DRY_RUN=1; shift ;;
    -h|--help)
      echo "Usage: $0 [--world park|alley|beach|obstacle_course] [--profile nano_lite|micro_under_2kg|small_over_2kg|sport_action] [--headless] [--dry-run]"
      exit 0
      ;;
    *)
      echo "ERROR: Unknown argument: $1" >&2
      exit 1
      ;;
  esac
done

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SIM_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
WORLD_FILE="${SIM_DIR}/worlds/${WORLD}.sdf"
PROFILE_FILE="${SIM_DIR}/models/x500_360cam/profiles/${PROFILE}.yaml"

[[ -f "${WORLD_FILE}" ]] || { echo "ERROR: Missing world file: ${WORLD_FILE}" >&2; exit 1; }
[[ -f "${PROFILE_FILE}" ]] || { echo "ERROR: Missing profile file: ${PROFILE_FILE}" >&2; exit 1; }

export DRM_WORLD="${WORLD}"
export DRM_AIRFRAME_PROFILE="${PROFILE}"
export DRM_GZ_HEADLESS="${HEADLESS}"

echo "[launch_sim] world=${WORLD} profile=${PROFILE} headless=${HEADLESS:-false}"
if [[ "${DRY_RUN}" -eq 1 ]]; then
  echo "[launch_sim] DRY_RUN OK — validated ${WORLD_FILE} and ${PROFILE_FILE}."
  exit 0
fi

command -v docker >/dev/null 2>&1 || { echo "ERROR: docker not found in PATH." >&2; exit 1; }
docker compose -f "${SIM_DIR}/docker-compose.yml" up -d
echo "[launch_sim] Stack starting. HTTPS dev endpoint: https://localhost:8443"
