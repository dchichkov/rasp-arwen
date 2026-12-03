# RASP-ArWen

A single-GPU soaring-weather experiment for Ed Levin County Park in California. It runs nested ArWen forecasts in Docker, plots RASP-style diagnostics, and replays near-surface lift and sink in WebGL.

The [Ed Levin 300 ft launch case](cases/ed_levin/README.md) uses measured terrain, San José and ESA surface classes on all four ArWen grids, and a 1 m local airflow calculation. [Open the surface fractions and club sites](http://127.0.0.1:8766/launch-300/?extent=sites&basemap=cover).

The project takes its plotting conventions from Dr. John W. (Jack) Glendening’s Regional Atmospheric Soaring Prediction (RASP) system. The atmospheric solver comes from [ArWen v3.0.6](https://github.com/recastsystems/arwen/tree/v3.0.6). The project code uses the [Apache License 2.0](LICENSE). See [NOTICE](NOTICE) for attribution. Forecast output, aerial imagery, and sectional charts are generated or obtained separately.

The two Docker smoke cases use ArWen 3.0.6, the same one-hour HRRR window and 10-minute history. The 500 m case has an 80 × 64 parent at 1.5 km and a 120 × 96 child. The 100 m case adds a 220 × 170 child with three-dimensional Smagorinsky mixing and the PBL scheme disabled. Both fine grids use USGS 3DEP elevation with ArWen's baseline land use and soil. The 500 m nest uses the HRRR recipe's MYNN boundary layer.

A second [Reid–Hillview Airport case](cases/rhv/README.md) uses the same four grid spacings and replay window over KRHV in San Jose.

## Build and run

```sh
docker build --target source -t rasp-arwen:3.0.6-source .
docker build --target plot -t rasp-arwen:3.0.6-plot .
./run-docker.sh bash ed-levin.sh stage
./run-docker.sh bash ed-levin.sh plan 500m
./run-docker.sh bash ed-levin.sh run 500m
./run-docker.sh bash ed-levin.sh run 100m
```

`run-docker.sh` exposes one GPU, host device 0 by default. Set `RASP_GPU_INDEX=1` to select the other card. The source image installs the pinned ArWen checkout and builds its `rw_wps` workspace offline. It uses release binaries for the other native bridges. CUDA kernels missing from the release packs compile on the card through NVRTC. Set `RASP_IMAGE=rasp-arwen:3.0.6-release` to test the release wheel after building the `release` target with that tag.

The stage command stages about 26 GiB of WRF geography on disk and the Thompson tables once. Downloads, terrain, and CUDA caches live in `data/`. Plans, history, and smoke-test logs live in `runs/`. The default case is `2026-11-30T20` UTC. Pass a different UTC cycle as the third argument to `ed-levin.sh`, or use `latest` for a live test. Use the same explicit cycle for a paired comparison.

## Render a history frame

Pass the timestamped forecast run directory printed by `gpuwm go`. For the 500 m case use `--domain d02 --dx 500`, and for the 100 m child use `--domain d03 --dx 100`. `--lead 30` selects the 30-minute frame. Omit it for the final output.

```sh
./run-docker.sh python smoke_check.py RUN_DIRECTORY --domain d02 --dx 500
RASP_IMAGE=rasp-arwen:3.0.6-plot ./run-docker.sh \
  python rasp_plot.py RUN_DIRECTORY --domain d02 --dx 500 --min-lead 60 \
  --sectional 'data/sectional/San Francisco SEC.tif' --out runs/ed-levin/500m.png
```

`--sectional` takes the San Francisco Sectional GeoTIFF from the [FAA chart download page](https://www.faa.gov/air_traffic/flight_info/aeronav/digital_products/vfr/). Omit it to show modeled terrain contours. The PNGs use feet, feet per minute, and knots with fixed color steps for time comparisons.

The 500 m panel includes W*, an empirical Hcrit estimate using the classic 225 ft/min threshold, boundary-layer depth and top, wind and shear, resolved up/down motion, and LCL-based cloud diagnostics. These are first-pass RASP-style diagnostics. Numeric parity with legacy RASP is pending. The 100 m LES grid has no scheme-produced PBL height, so its panel uses 10, 50, 100, and 200 m AGL winds, vertical air motion at 100 m AGL, and terrain. Local station ingestion and forecast skill checks are outside this first smoke run.

## Explore the forecast in 3D

Open the [local Ridge Explorer](http://127.0.0.1:8765/) while the container is running. The current Ed Levin export is in `runs/ed-levin/viewer`. To restart the local server after stopping it, run this from the project root.

```sh
docker run --rm -d --name rasp-ed-levin-viewer \
  --user 65534:65534 --read-only --cap-drop ALL --security-opt no-new-privileges \
  -p 127.0.0.1:8765:8000 \
  --mount "type=bind,src=$PWD/runs/ed-levin/viewer,dst=/site,readonly" \
  python:3.12-slim python -m http.server 8000 --directory /site
```

Use the time slider or Play for the seven saved 10-minute frames. Drag to orbit, shift-drag or right-drag to pan, and scroll or pinch to zoom. Ridge, Foothills, and Region recenter the camera. The viewer selects the 100 m, 500 m, or 1.5 km grid according to view width and location. All three come from the **same nested forecast**. Auto height narrows the 3D layer to 50–300 ft AGL on close zoom. Click terrain for 10 m wind speed and true direction plus a six-height profile through the lowest 300 ft. The slice selector includes 14 heights from 50 to 6,000 ft AGL. Vertical exaggeration defaults to 2.5× and can be set to true scale.

| Field | What the viewer draws |
| --- | --- |
| Lift & sink | Resolved W, vertically interpolated from native W interfaces to AGL heights and expressed in ft/min. Both buoyancy and terrain can drive ascent. |
| Thermal candidates | Positive W where approximate virtual potential temperature, θ(1 + 0.61 qᵥ), exceeds the surrounding 5 × 5 grid-cell mean at the same elevation by at least 0.15 K. The reference is sampled on 25 m MSL levels, excluding below-ground and unsupported columns. This exploratory screen can include terrain-forced ascent. |
| Turbulence proxy | Spatial population standard deviation of W in a 5 × 5 cell neighborhood at the same AGL height. The footprint changes with the grid (500 m, 2.5 km, or 7.5 km). Smooth ridge-driven gradients can also give a strong signal. This run supplies neither observed turbulence nor eddy dissipation rate. |

3D volumes use the minimum strength as a lower bound throughout the displayed height range. At each pixel the color shows the strongest visible magnitude along the sightline, with its sign. Deeper orange indicates stronger lift and deeper blue indicates stronger sink. Colors use a continuous scale with no upper speed cutoff. The slice colors show field magnitude continuously up to the legend endpoints. Values use 1 ft/min precision. The animation steps through saved frames and does not resolve the lifetime of individual eddies. The optional FAA sectional is cropped from the supplied chart and draped on model terrain.

To export a different nested run, pass the directory containing the three domains and a new output directory. The export includes the browser code and works offline over a local HTTP server. The sectional and the aerial/survey package are optional. Stop the local server with `docker stop rasp-ed-levin-viewer`.

```sh
RASP_IMAGE=rasp-arwen:3.0.6-plot ./run-docker.sh \
  python export_viewer.py RUN_DIRECTORY --out runs/ed-levin/viewer-new \
  --sectional 'data/sectional/San Francisco SEC.tif' --basemap-cache data/aerial
```

### Terrain resolution and aerial photography

The inner forecast has one terrain height per **100 m** atmospheric grid cell. ArWen area-averaged the USGS 1/3 arc-second elevations (about 10 m) and applied its WPS terrain smoothing pass. The 500 m nest uses the same source. Wind, lift, and heights AGL in the forecast viewer all refer to this modeled ground.

Choose **Basemap → Aerial photo** for the [aerial forecast](http://127.0.0.1:8765/?basemap=aerial) at any zoom. The optional export crops USDA NAIP 2022 natural-color imagery from CDFW to the geographic bounds of each grid, checks the returned extent, and saves the photos with the site. The source has 60 cm pixels. Each exported texture has 3,072 pixels on its longer axis, or about 7 m/pixel on the inner forecast grid. [California imagery catalog](https://data.ca.gov/@california-department-of-fish-and-wildlife/naip-2022-60cm-california)

Choose **Inspect lidar terrain** for the [3 km × 3 km survey view](http://127.0.0.1:8765/?view=lidar). It uses USGS 1 m bare-earth tiles from Santa Clara County's 2020 survey, averaged onto a 5 m mesh, plus an aerial image at approximately 1 m/pixel. True vertical scale is the default. Click the hillside to read surveyed elevation in feet and meters relative to NAVD88. The export checks coverage across the entire patch and records the source tile URLs in the manifest. The county's original survey DEM is also available at 1 US survey foot spacing. [NOAA survey catalog](https://www.fisheries.noaa.gov/inport/item/64806) · [County source resolution](https://files.santaclaracounty.gov/exjcpb1436/migrated/FY22_SantaClaraCountyGIS_DeepDive_Q_A.pdf#page=21)

### 10 m atmospheric test

The [10 m forecast viewer](http://127.0.0.1:8765/10m/) opens with a 7 km view of the ridge. A pale border follows the terrain around the 3 × 3 km Ed Levin patch. Zoom or pan across it to see 10 m forecast data inside and 100 m data outside, both at the selected time. Click either side to see the grid spacing and near-surface profile. The separate one-hour viewer outlines the test footprint and links to the short run. The patch has 300 × 300 horizontal cells and the same 49 vertical layers as the parent. Its terrain comes from the USGS 1/3 arc-second DEM, averaged onto the 10 m model grid with one WPS terrain smoothing pass. AGL heights use the ground from the forecast file. The lidar inspection view uses its own 5 m mesh.

The short benchmark uses the existing 1,500 → 500 → 100 m parent chain, a one-way 10:1 refinement from 100 m to 10 m, a 0.05 s fine-domain timestep, eight acoustic substeps, and 3-D Smagorinsky mixing on the two finest grids. By default it integrates 120 simulated seconds with output at 0, 60, and 120 s. An optional fourth argument selects 1–60 simulated minutes within the staged HRRR hour (for example, `ed-levin.sh run 10m 2026-11-30T20 10`). Use it to examine actual fine-grid terrain and benchmark the solver. Cold-start boundary-layer flow over two minutes provides little evidence about mature thermal structure.

```sh
./run-docker.sh bash ed-levin.sh plan 10m
./run-docker.sh bash ed-levin.sh run 10m
./run-docker.sh python smoke_check.py RUN_DIRECTORY --domain d04 --dx 10 --duration-min 2 --interval-min 1
RASP_IMAGE=rasp-arwen:3.0.6-plot ./run-docker.sh python export_viewer.py RUN_DIRECTORY \
  --out runs/ed-levin/viewer/10m --basemap-cache data/aerial --sectional 'data/sectional/San Francisco SEC.tif'
```

On GPU 0 (NVIDIA RTX A6000), the four-domain executor finished 2,400 fine-grid steps in 486.45 s, excluding forcing preparation and rendering. The second simulated minute took 237.86 s wall time, giving a short-run projection of 3.96 GPU-hours per simulated hour. The main forecast process reached 8.45 GiB in host-side samples approximately every two seconds. ArWen recorded 10.29 GiB peak across the shared device. The 22 × 17 km alternative at 10 m (2,200 × 1,700 horizontal cells) has a forecast memory envelope of 184.99 GiB according to `gpuwm check`; that configuration was sized only. Comparing both forecast terrains at the same 58,081 sample locations across the central 2.4 km square gives mean absolute differences from the 5 m lidar mesh of 9.11 m for the 100 m parent and 2.03 m for the 10 m child.

A separate 4.5 × 4.5 km test used a 450 × 450 innermost grid at 10 m with the same three parents. On GPU 0, the Docker forecast completed 15 model seconds (300 fine steps), with signed lift and sink recorded at all 14 heights for the final second. ArWen estimated a 14.41 GiB forecast envelope. Total board usage peaked at 15.43 GiB during the test and the lowest free memory sampled at one-second intervals was 31.95 GiB. The [smoke configuration](runs/ed-levin/2026-11-30T20/10m-450-smoke/forecast.toml) and [GPU samples](runs/ed-levin/2026-11-30T20/10m-450-smoke/device.csv) are in the local run directory.

### Native 20 Hz lift, sink and turbulence replay

The Ed Levin viewer replays the second simulated minute on the 3 × 3 km patch. Open [lift and sink](http://127.0.0.1:8765/10m/?view=replay&field=lift-sink) or the [turbulence proxy](http://127.0.0.1:8765/10m/?view=replay&field=turbulence). Switching fields keeps the selected time. Orange shows rising air and blue shows sinking air. Press Play or scrub in 0.05 s increments. The volume ceiling, minimum strength, height slice, point profiles and basemaps use the existing ridge controls. The 100 m parent supplies terrain context outside the outlined patch.

The recorder uses the committed d04 step and its exact clock. On the GPU it interpolates vertical wind to the viewer’s 14 AGL heights. Lift and sink use the signed wind directly. The turbulence proxy uses its spatial standard deviation across a 5 × 5 cell neighborhood. Both use the same whole-ft/min rounding as the forecast exporter before packing to the nearest 5 ft/min. It writes 1,201 frames including both endpoints. The NetCDF-4 variables `w_agl` (signed) and `sigma_w` (unsigned) each have dimensions `(time, height, y, x)` in their respective files. Both use standard `scale_factor = 5` packing and zlib level 4. The packer selects one or two bytes per value from the range across the recording. The file also contains terrain, latitude, longitude, height and simulation time. Conventional NetCDF readers with automatic scaling return ft/min directly.

The browser reads the compressed frames from this same NetCDF file using a small generated chunk index and a Web Worker. On a range-capable server the worker requests only the compressed frames selected for display. Python’s simple static server delivers the full compressed file on first use. The viewer keeps a small cache of decoded frames and uploads the selected frame to WebGL. Use the speed selector under **Display → Replay speed** for 1×, 2×, 5×, 10×, 15× or 20× playback. The display targets 30 FPS at every speed. It repeats native samples as needed at 1× and skips ahead through the 20 Hz recording at higher speeds. The status bar shows the measured display rate.

To reproduce on a Docker host with the pinned source image and the staged Ed Levin case, use a fresh scratch directory and a fresh 10 m viewer export as the destination. Specify the physical GPU with `RASP_GPU_INDEX` if needed.

```sh
docker build --pull=false -t rasp-arwen:3.0.6-replay replay
field=lift-sink  # or turbulence
scratch=$(mktemp -d runs/ed-levin/replay-XXXXXXXX)
mkdir "$scratch/frames"
RASP_IMAGE=rasp-arwen:3.0.6-replay ./run-docker.sh env \
  RASP_REPLAY_FIELD="$field" RASP_REPLAY_SCRATCH="/work/$scratch/frames" gpuwm go \
  runs/ed-levin/2026-11-30T20/10m/forecast.toml --devices 1 \
  --outdir "$scratch/forecast" --products none --data-dir data/hrrr/2026-11-30T20
run="$scratch/forecast/$(cat "$scratch/forecast/latest-run.txt")"
RASP_IMAGE=rasp-arwen:3.0.6-plot ./run-docker.sh python replay/pack.py \
  "$scratch/frames" "$run" runs/ed-levin/viewer/10m --field "$field"
```

The packer requires a complete sequence and checks every indexed compressed frame against the capture. It also reconstructs both endpoints from ordinary same-run d04 NetCDF histories as an independent check before publishing the replay link.

The November 30, 2026 turbulence replay occupies 164,438,584 bytes for 20:01:00.000–20:02:00.000 UTC. The recorded minute took 224.8 wall seconds on one RTX A6000. A hardware-backed Chromium WebGL test displayed all 1,201 frames of the 300 ft volume in 60.03 seconds with no skipped frame indices.

The signed lift-and-sink archive for the same minute occupies 382,445,271 bytes. All values fit in a signed byte at 5 ft/min per count. Chromium on an RTX A6000 displayed all 1,201 frames of the 300 ft volume in 60.02 seconds, and the browser-decoded values matched the capture byte for byte at four sampled times.

### Starting the 10 m patch from a warm 100 m parent

The Ed Levin parent-first configuration runs the 1,500 m, 500 m and 100 m domains from 20:00 UTC on November 30. At 20:30 UTC a scheduled spawn places the 300 × 300 child over the ridge. ArWen interpolates the live 100 m atmosphere onto the child and applies its fine terrain, then advances all four domains through 20:32 UTC. The signed replay covers 20:31–20:32 UTC. The 30-minute lead develops the parent flow. Features below the effective resolution of the parent begin developing when the child starts.

The local spawn image makes the prepared HRRR route seal and load the terrain for a scheduled fixed-position child. The 10 m preparation uses a slope target of 0.75 to allow for the terrain blend at the nest edge. The forecast still checks the blended terrain against ArWen's stability limit.

To repeat the forecast with the staged data, build the replay image above, then use a fresh output directory.

```sh
docker build --pull=false -t rasp-arwen:3.0.6-spawn replay/spawn
case_dir=runs/ed-levin/2026-11-30T20/10m-parent30
scratch=$(mktemp -d runs/ed-levin/parent30-XXXXXXXX)
mkdir "$scratch/frames"
RASP_GPU_INDEX=0 RASP_IMAGE=rasp-arwen:3.0.6-spawn ./run-docker.sh env \
  RASP_SPAWN_MAX_SLOPE=0.75 RASP_PAGEABLE_HISTORY=1 RASP_REPLAY_FIELD=lift-sink RASP_REPLAY_START_SECOND=1860 \
  RASP_REPLAY_SCRATCH="/work/$scratch/frames" gpuwm go "$case_dir/forecast.toml" \
  --devices 1 --outdir "$scratch/forecast" --products none --data-dir data/hrrr/2026-11-30T20
```

For the 15 additional simulated minutes, the `10m-parent30-plus15/forecast.toml` case ends at 20:47 UTC. Set `RASP_REPLAY_DURATION_SECONDS=960` with the same 1,860-second capture start to keep every native step from 20:31 to 20:47. Use `export_viewer.py --from-utc 2026-11-30T20:32:00Z --through-utc 2026-11-30T20:47:00Z` when exporting the longer window, then use `replay/pack.py --field lift-sink --start-second 1920 --duration 900` to pack its 18,001 frames. Serve multi-gigabyte NetCDF files with HTTP byte-range support so the browser can fetch individual frames.

[Play the 15-minute native replay](http://127.0.0.1:8766/parent30-plus15/?view=replay&field=lift-sink) or [scan the one-minute forecast snapshots](http://127.0.0.1:8766/parent30-plus15/). On GPU 0 the successful continuous forecast took 70 min 48 s in the executor, including 57 min 19 s from 20:32 to 20:47 UTC. The signed NetCDF contains 18,001 frames and occupies 9,777,685,484 bytes. All 16 minute boundaries matched independent reconstruction from the model histories. Chromium displayed 100 frames in 5.02 s without a skipped index and reproduced the GPU capture byte for byte at the start, midpoint and end.

For the 3 × 3 km extended run, the executor recorded a 9.73 GiB peak across the whole RTX A6000. The forecast process’s CuPy pool peaked at 5.84 GiB reserved. These measurements cover different allocations. The 15-minute replay interval averaged 3.82 wall minutes per simulated minute.
