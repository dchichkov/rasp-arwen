#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")"
mkdir -p data runs

exec docker run --pull never --rm --gpus "device=${RASP_GPU_INDEX:-0}" \
  --user "$(id -u):$(id -g)" \
  --mount "type=bind,source=$PWD,target=/work" \
  -e HOME=/work/data -e GPUWM_CASE_DATA_ROOT=/work/data \
  -e GPUWM_WPS_GEOG=/work/data/WPS_GEOG -e RASP_HRRR_DIR \
  "${RASP_IMAGE:-rasp-arwen:3.0.6-source}" "$@"
