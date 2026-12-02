#!/usr/bin/env bash
set -euo pipefail

action=${1:-}
case "$action" in
  stage)
    gpuwm fetch-geog --datasets wrf --source "${2:-ncar}"
    gpuwm fetch-tables
    exit
    ;;
  plan|run) ;;
  *) echo 'Usage: bash ed-levin.sh stage | {plan|run} {500m|100m|10m} [HRRR cycle] [10m run minutes]' >&2; exit 2 ;;
esac

resolution=${2:-}
case "$resolution" in
  500m) chain=3 ;;
  100m|10m) chain=3,5 ;;
  *) echo 'Specify 500m, 100m, or 10m.' >&2; exit 2 ;;
esac

cycle=${3:-2026-11-30T20}
if [[ ! $cycle =~ ^([0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}|latest)$ ]]; then
  echo 'Use YYYY-MM-DDTHH (UTC) or latest for the HRRR cycle.' >&2
  exit 2
fi

if [[ $resolution == 10m ]]; then
  minutes=${4:-2}
  if [[ ! $minutes =~ ^([1-9]|[1-5][0-9]|60)$ ]]; then
    echo 'The staged forcing covers 1–60 whole minutes.' >&2; exit 2
  fi
elif [[ $# -gt 3 ]]; then
  echo 'The optional run duration applies to the 10 m test.' >&2; exit 2
fi

work="runs/ed-levin/$cycle/$resolution"
mkdir -p "$work" data
config="$work/forecast.toml"
forcing_args=()
if [[ $cycle != latest ]]; then
  forcing_args=(--data-dir "${RASP_HRRR_DIR:-data/hrrr/$cycle}")
fi
interval=600
if [[ $resolution == 10m ]]; then interval=60; fi
gpuwm domain --point=37.4754,-121.8613 --point-extent-km 120 \
  --source hrrr --cycle "$cycle" --hours 1 \
  --root-dx 1.5 --chain "$chain" --vram-gib 16 \
  --history-interval "$interval" --nest-history-interval "$interval" --out "$config"

cat >> "$config" <<'TOML'

[static.highres]
enabled = true
cache_root = "../../../../data/highres"
terrain_source = "usgs-3dep-13as"
fields = "terrain"
max_dx_m = 500.0
TOML

if [[ $resolution == 10m ]]; then
  # Keep the verified outer grid geometry; restrict the fourth nest to 3 × 3 km.
  sed -i -e "s/^run_seconds = 3600.0$/run_seconds = $((60 * minutes)).0/" \
    -e 's/^time_step_sound = 4$/time_step_sound = 8/' "$config"
  cat >> "$config" <<'TOML'

[[domain]]
grid_id = 4
parent_id = 3
i_parent_start = 96
j_parent_start = 71
parent_grid_ratio = 10
parent_time_step_ratio = 10
nx = 300
ny = 300
nested = true
specified = false
history_interval_s = 60.0
km_opt = 3
mix_isotropic = 1
mix_upper_bound = 0.1
c_s = 0.25
bl_pbl_physics = 0
isfflx = 1
cu_physics = 0
epssm = 0.5
radt = 12.0
diff_6th_factor = 0.08
TOML
fi

if [[ $action == plan ]]; then
  gpuwm go "$config" --devices 1 --outdir "$work/forecast" --products none "${forcing_args[@]}" --dry-run
else
  python -c 'import cupy; n = cupy.cuda.runtime.getDeviceCount(); assert n == 1, f"Expose exactly one GPU to Docker, found {n}"'
  gpuwm go "$config" --devices 1 --outdir "$work/forecast" --products none "${forcing_args[@]}"
fi
