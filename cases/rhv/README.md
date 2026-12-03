# Reid–Hillview Airport

This case centers the nested grids at 37.332833° N, 121.819833° W, the published airport reference point for KRHV in San Jose. The 100 m grid covers 22 × 17 km and the 10 m grid covers 3 × 3 km. The 1.5 km and 500 m parents provide the larger-scale flow. [FAA Chart Supplement](https://aeronav.faa.gov/afd/19MAR2026/SW_276_19MAR2026.pdf)

The case uses the same 20 UTC November 30, 2026 HRRR forcing, USGS 3DEP terrain, 49 vertical levels, and one-way nesting as the Ed Levin replay. The 10 m nest starts at 20:30 UTC. Native-step lift and sink are captured from 20:32 through 20:47 UTC at 20 Hz. The airport environment is represented by the model terrain and land-use grid. The run uses HRRR forcing without local airport observation assimilation.

The monthly MODIS background albedo has 0.05° source spacing (about 4.4 × 5.6 km here). The prepared 10 m grid assigns the urban/built-up category to all 90,000 cells, including the runway, nearby grass, and Lake Cunningham. Aerial photography is a display layer. Interpret runway-scale thermal contrasts with that surface representation in mind.

## Run and replay

Run these commands from the repository root after staging the HRRR cycle, geography, and Docker images described in the [main README](../../README.md). Use a fresh output directory for each invocation. The optional aerial and lidar export queries public imagery and elevation services.

```sh
root=$(mktemp -d runs/rhv-XXXXXXXX)
mkdir "$root/frames"
RASP_GPU_INDEX=0 RASP_IMAGE=rasp-arwen:3.0.6-spawn ./run-docker.sh env \
  RASP_SPAWN_MAX_SLOPE=0.75 RASP_PAGEABLE_HISTORY=1 RASP_REPLAY_FIELD=lift-sink \
  RASP_REPLAY_START_SECOND=1920 RASP_REPLAY_DURATION_SECONDS=900 \
  RASP_REPLAY_SCRATCH="/work/$root/frames" gpuwm go cases/rhv/forecast.toml \
  --devices 1 --outdir "$root/forecast" --products none --data-dir data/hrrr/2026-11-30T20
run="$root/forecast/$(cat "$root/forecast/latest-run.txt")"
RASP_IMAGE=rasp-arwen:3.0.6-plot ./run-docker.sh python export_viewer.py "$run" \
  --site rhv --from-utc 2026-11-30T20:32:00Z --through-utc 2026-11-30T20:47:00Z \
  --basemap-cache data/aerial --sectional 'data/sectional/San Francisco SEC.tif' --out "$root/viewer"
RASP_IMAGE=rasp-arwen:3.0.6-plot ./run-docker.sh python replay/pack.py \
  "$root/frames" "$run" "$root/viewer" --field lift-sink --start-second 1920 --duration 900
```

Serve the exported viewer with HTTP byte-range support. Open `?view=replay&field=lift-sink` to play the native frames. The static plots and history smoke checker also accept `--site rhv`.

## Airport surfaces and buildings

The experimental surface case uses the City of San José's 2012 one-foot categorical map. Its published legend distinguishes irrigated and non-irrigated grass, trees, shrubs, bare soil, water, buildings, roads/railroads, and other paving. Each 10 m model cell receives area fractions. This source describes the surface cover. The WPS soil-texture fields supply the substrate on land. The inner experiment uses MODIS bulk categories and area-weighted prescribed solar albedo. Roof and road reflectance assumptions come from the ArWen/WRF LCZ table; the other-pavement value (0.16) is a sensitivity assumption. Irrigated and dry grass share a bulk grass class. Roof and road share bulk urban aerodynamic physics. [City land-cover service](https://geo.sanjoseca.gov/server/rest/services/DOT/DOT_Basemap_TreeCanopyLandUseClass2012/MapServer) · [ArWen urban table](https://github.com/recastsystems/arwen/blob/v3.0.6/gpuwm/data/urban/URBPARM_LCZ.TBL)

The viewer reads ground elevations from the run's WRF HGT field. The sensitivity case averages the county's 1 m bare-earth DEM onto the inner grid before forecast preparation, including the model's normal boundary terrain treatment. The separate building inspection view anchors roof geometry to this same model ground. Simplified extruded roofs are based on local median height above the 1 m DEM for footprints derived from 2020 lidar class 6. The structures are a visual reference for this bulk surface simulation. [County lidar and classification](https://noaa-nos-coastal-lidar-pds.s3.amazonaws.com/laz/geoid18/9329/index.html)

To reproduce the layers, use a plotting environment with rasterio, NumPy, scipy, netCDF4, Pillow, requests, laspy with lazrs, shapely, and mapbox-earcut. Pass a d04 history from the baseline and the exported site directory.

```sh
python cases/rhv/prepare_lidar.py "$history" "$site/manifest.json" data/rhv-lidar "$assets"
python cases/rhv/prepare_cover.py "$history" "$assets/rhv-lidar.npz" data/rhv-lidar "$assets"
python cases/rhv/attach_layers.py "$history" "$assets" "$site"
```

The building inspector is available at `?view=buildings`, and `?basemap=cover` selects the city's categorical overlay. Before attaching the layers the exporter checks the source coordinates and verifies every d04 terrain sample against the model output.

To run the short material experiment, copy `cases/rhv/surface/{Dockerfile,model_surface.py}` and the generated `surface-input.npz` into a new Docker build context. Build it with `docker build --pull=false -t rasp-arwen:3.0.6-rhv-surface CONTEXT`. Run the commands above with that image, `cases/rhv/surface-test.toml`, a 60-second capture starting at 1920 s, and a fresh output directory. Export through 20:33 UTC. Run `attach_layers.py` with a d04 history from this same experiment. It checks the water mask and radiative background albedo against the material fractions before the viewer labels the map as a model input.

The preparation also emits `rhv-surface-fractions.nc` with nine material fractions on the actual 10 m, 100 m, 500 m, and 1.5 km grids inside their shared 3 km footprint. The exporter checks parent-cell alignment and conservation of class areas. The surface-test forecast applies municipal inputs to d04. The parents retain their baseline geography.

## Surface fractions across all four grids

The separate `nested-surface.toml` case uses San José's 2012 municipal classes within their coverage and ESA WorldCover 2021 v200 elsewhere. WorldCover's built-up class covers developed land collectively. Only the city source distinguishes roofs, streets and other pavement. Parent-grid preparation uses 32 × 32 equal-area samples per projected model cell from the staged mosaics. Within a child footprint the parent fractions are the arithmetic means of the aligned child cells. The 10 m airport cells use area-resampled one-foot city data. All grids retain WPS soil texture on existing land. Newly exposed land takes its soil from the nearest existing land cell. [ESA WorldCover data](https://esa-worldcover.org/en/data-access)

From a baseline d04 history and its prepared airport assets, run:

```sh
python cases/rhv/parent_cover.py "$history" data/rhv-lidar "$assets"
python cases/rhv/prepare_nested.py "$history" "$assets" data/rhv-lidar
ctx=$(mktemp -d)
cp cases/rhv/nested/{Dockerfile,install.py,model_nested.py} "$assets/nested-input.npz" "$ctx/"
docker build --pull=false -t rasp-arwen:3.0.6-rhv-nested-surface "$ctx"
```

Use the short material experiment's 60-second capture commands with this image and `cases/rhv/nested-surface.toml`. For the viewer run `attach_layers.py "$history" "$assets" "$site" --nested-input "$assets/nested-input.npz"` with a d04 history from the new run. The exporter checks land-use fractions against the prepared model statics, then checks the water mask, dominant class, background albedo and rendered terrain against model history. **Surface cover** displays each grid cell's area-weighted color. A click shows its individual material percentages. **Source land cover** displays the underlying categorical imagery. The download contains each domain's material fractions, model coordinates, dominant class, background albedo and land mask.

The land-surface scheme uses a single dominant bulk category per cell. The prescribed albedo uses all material fractions on land, with a value of 0.08 for cells classified as water. Roofs and roads share urban aerodynamic properties. Vertical walls, solid obstacles and individual building wakes are outside this case's physics. The **Lidar buildings (reference)** switch overlays observed building heights on the forecast ground in the airport patch.

## One-metre airport airflow

The airfield calculation takes one-way forcing from two consecutive 10 m ArWen histories. It uses a separate CUDA solver for isothermal airflow. The example domain covers 1,536 × 1,536 × 80 voxels at 1 m in all three axes. Bare ground comes from the 1 m DEM. Lidar class-6 footprints supply the obstacles. Each connected footprint of at least 20 m² receives its median measured roof height. Ground and roof elevations are rounded to the nearest voxel face. Roof pitches, individual trees, vehicles and heat-driven buoyancy are outside this experiment.

The D3Q19 lattice Boltzmann solver uses half-link bounce-back on solid surfaces, regularized second-order stress, Smagorinsky coefficient 0.16 and a prescribed viscosity floor of 0.04 m²/s. Initial velocity and lateral/top boundary velocities come from spatially interpolated parent U/V/W. Forcing varies linearly between the two parent histories. Below the first parent wind level a log profile with 0.1 m roughness length reduces velocity toward the ground. The outer eight cells relax toward the parent. This calculation sends no feedback to ArWen. It runs on a single GPU with CuPy and NVRTC.

```sh
RASP_IMAGE=rasp-arwen:3.0.6-plot ./run-docker.sh python cases/rhv/airport_flow/prepare.py \
  runs/rhv/lidar/rhv-lidar.npz runs/rhv-flow/airport.npz "$history_2030" "$history_2031"
RASP_IMAGE=rasp-arwen:3.0.6-rhv-nested-surface ./run-docker.sh python cases/rhv/airport_flow/run.py \
  runs/rhv-flow/airport.npz runs/rhv-flow/airport-minute --seconds 60
RASP_IMAGE=rasp-arwen:3.0.6-plot ./run-docker.sh python cases/rhv/airport_flow/publish.py \
  runs/rhv-flow/airport-minute "$parent_view" "$flow_view"
python cases/rhv/airport_flow/link_view.py "$parent_view" "$flow_view"
```

The WebGL map renders the solver's exposed voxel tops and sides. Arrows point downwind. The colors show wind sampled at 2.5, 5.5, 10.5 or 20.5 m above local ground. The 10 m geography provides context outside the patch. Field output is sampled every 5 s, with each velocity component packed in 0.01 m/s increments. The smoke comparison uses `--crop 790 805 256 --seconds 8` twice and adds `--bare` for the matched ground-only control.
