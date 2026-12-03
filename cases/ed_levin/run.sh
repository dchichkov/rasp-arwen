#!/usr/bin/env bash
# Run from the checkout with staged HRRR, WPS geography, sectional and base Docker images.
set -euo pipefail
cd "$(dirname "$0")/../.."
root=${ED_RUN_DIR:-runs/ed-launch}
viewer=${ED_VIEWER_DIR:-runs/ed-levin/viewer}
site="$viewer/launch-300"
assets="$root/assets"
cache=data/ed-launch-highres
plot=rasp-arwen:3.0.6-plot
model=rasp-arwen:3.0.6-ed-300
case_dir=cases/ed_levin
flow=cases/rhv/airport_flow
hrrr=data/hrrr/2026-11-30T20
export RASP_GPU_INDEX=${RASP_GPU_INDEX:-0}
mkdir -p "$assets" "$cache"

in_docker() {
    local tag="$1"
    shift
    RASP_IMAGE="$tag" ./run-docker.sh "$@"
}
forecast() {
    local tag="$1" config="$2" dest="$3"
    shift 3
    in_docker "$tag" env RASP_PAGEABLE_HISTORY=1 RASP_SPAWN_MAX_SLOPE=.75 "$@" \
        gpuwm go "$case_dir/$config.toml" --devices 1 --outdir "$dest" --products none --data-dir "$hrrr"
}
history_dir() {
    local run_dir="$1"
    echo "$run_dir/$(cat "$run_dir/latest-run.txt")/chain/run/wrfout"
}
stage=${1:-help}
case "$stage" in
    geometry)
        forecast rasp-arwen:3.0.6-spawn geometry "$root/geo" ;;
    materials|lidar)
        flags=()
        if [[ $stage == lidar ]]; then flags+=(--roofs); fi
        in_docker "$plot" env PYTHONPATH=/work/data/rhv-lidar/python:/work python "$case_dir/prepare.py" \
            "$(history_dir "$root/geo")/wrfout_d04_2026-11-30_20_01_00" "$cache" "$assets" "${flags[@]}" ;;
    forecast)
        if [[ -e "$root/frames/capture.json" || -n $(ls -A "$root/frames" 2>/dev/null) ]]; then
            echo "Set ED_RUN_DIR to a new run directory to preserve the existing native replay." >&2; exit 1
        fi
        mkdir -p "$root/frames"
        ctx=$(mktemp -d)
        cp cases/rhv/nested/{Dockerfile,model_nested.py,install.py} "$assets/nested-input.npz" "$ctx/"
        docker build --pull=false --build-arg TERRAIN_SMOOTH_MAX_PASSES=128 -t "$model" "$ctx"
        forecast "$model" launch "$root/forecast" RASP_REPLAY_FIELD=lift-sink RASP_REPLAY_START_SECOND=1920 \
            RASP_REPLAY_DURATION_SECONDS=60 RASP_REPLAY_SCRATCH="/work/$root/frames" ;;
    maps|input)
        history=$(history_dir "$root/forecast")
        first="$history/wrfout_d04_2026-11-30_20_32_00"
        if [[ $stage == input ]]; then
            in_docker "$plot" python "$case_dir/flow_input.py" "$assets/lidar.npz" "$root/flow-input.npz" \
                "$first" "$history/wrfout_d04_2026-11-30_20_33_00"
        else
            run=$(dirname "$(dirname "$(dirname "$history")")")
            in_docker "$plot" python smoke_check.py "$run" --domain d04 --dx 10 --site ed-levin-300 --duration-min 3 --interval-min 1
            in_docker "$plot" python export_viewer.py "$run" --site ed-levin-300 --sectional 'data/sectional/San Francisco SEC.tif' \
                --basemap-cache data/aerial --out "$site" --from-utc 2026-11-30T20:30:00Z --through-utc 2026-11-30T20:33:00Z
            in_docker "$plot" python "$case_dir/attach.py" "$first" "$assets" "$site"
            in_docker "$plot" python replay/pack.py "$root/frames" "$run" "$site" --field lift-sink --start-second 1920 --duration 60
        fi ;;
    airflow)
        in_docker "$model" python "$flow/run.py" "$root/flow-input.npz" "$root/flow" --seconds 60 ;;
    publish)
        in_docker "$plot" python "$flow/publish.py" "$root/flow" "$site" "$site/flow"
        in_docker "$plot" python "$flow/link_view.py" "$site" "$site/flow"
        python3 "$case_dir/promote.py" "$viewer" "$site" ;;
    *) echo "Stages in order: geometry, materials, lidar, forecast, maps, input, airflow, publish"; exit 2 ;;
esac
