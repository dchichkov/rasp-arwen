# Ed Levin 300 ft launch

The four ArWen grids have 1,500 m, 500 m, 100 m and 10 m spacing. Their land-use fractions, dominant land class, land/water mask and prescribed background albedo use San José's 2012 municipal land-cover survey where available and ESA WorldCover 2021 v200 elsewhere. The San José survey ends south of the 300 ft launch. WorldCover supplies all of the 3 km inner grid, including grassland, tree cover, water and generic built-up land. Subsurface soil texture over existing land comes from WPS. The renderer blends the same per-cell fractions used to prepare the forecast. Its source-mosaic view shows the underlying mapped classes separately.

The short case uses the November 30, 2026 20 UTC HRRR cycle. The 10 m child starts at 20:30. Its terrain comes from the 2020 Santa Clara County USGS 3DEP 1 m DEM, averaged to 10 m and slope-limited by ArWen. The signed 20 Hz lift-and-sink recording covers 20:32–20:33 UTC.

Inside the 10 m domain, a separate single-GPU isothermal D3Q19 solver advances wind over the 1 m survey with classified lidar buildings. Parent winds at 20:32 and 20:33 supply one-way forcing, with heights matched above the local ground. The inner viewer renders the same voxel heights used by that solver and stores winds at 2.5, 5.5, 10.5 and 20.5 m above bare ground every five seconds. Its lift and sink include mechanical flow and motion inherited from ArWen. Locally generated buoyant thermals require the parent forecast. Trees contribute to ArWen land cover; the 1 m calculation represents ground and buildings as solid obstacles.

For this case the 1 m domain is 928 × 928 × 330 cells in model coordinates. Its registered footprint on the county UTM grid measures about 944 × 940 m. The 300 ft launch, 600 ft launch and Ed Levin LZ fall inside that footprint. The 10 m parent assigns each of those three marker cells 100% grassland. The 1750 ft launch and the two Mission sites are visible at the regional extent.

The six markers are from the managing club’s map pins. [Ed Levin, Wings of Rogallo](https://www.wingsofrogallo.org/ed-levin/) · [Mission Peak, Wings of Rogallo](https://www.wingsofrogallo.org/mission-peak/) · [ESA WorldCover](https://esa-worldcover.org/en/data-access)

## Reproduce the local case

Use the staged HRRR and sectional listed in the project README, the `3.0.6-plot` and `3.0.6-spawn` images, and the lidar Python dependencies from the RHV case. Run the following from the checkout. A new run should use a fresh checkout-relative `ED_RUN_DIR`. `ED_VIEWER_DIR` selects the local static viewer root. Both simulations use GPU 0 by default.

```bash
export ED_RUN_DIR=runs/ed-launch-new
for stage in geometry materials lidar forecast maps input airflow publish; do
  cases/ed_levin/run.sh "$stage" || break
done
```

The maps stage checks the RASP diagnostics, matches the displayed terrain against the NetCDF histories, verifies the material fractions against the static inputs and checks albedo against the output on all four grids. The publish stage links the child to its matching parent and promotes the case at the local viewer root. The original replay URLs remain available. Use a byte-range-capable HTTP server for the native 20 Hz recording.
