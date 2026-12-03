"""Check the ArWen forecast receipt and every requested BLIPMAP frame."""
import argparse
from datetime import timedelta
import json
from pathlib import Path

from netCDF4 import Dataset
import numpy as np

from rasp_plot import SITES, diagnostics, frame_inventory, read


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path, help="timestamped forecast run directory")
    parser.add_argument("--domain", required=True, choices=("d02", "d03", "d04"))
    parser.add_argument("--dx", required=True, type=float, help="expected spacing in metres")
    parser.add_argument("--duration-min", type=int, default=60)
    parser.add_argument("--interval-min", type=int, default=10)
    parser.add_argument("--site", choices=SITES, default="ed-levin")
    args = parser.parse_args()
    site = SITES[args.site]
    if args.interval_min <= 0 or args.duration_min <= 0 or args.duration_min % args.interval_min:
        parser.error("Duration must be a positive multiple of the history interval")
    try:
        chain = args.run / "chain" / "run"
        receipt = json.loads((chain / "evidence" / "run-receipt.json").read_text())
        if receipt["status"] != "PASS" or not receipt["health"]["final"][args.domain]["ok"]:
            raise ValueError(f"ArWen health check failed for {args.domain}")
        frames = frame_inventory(chain / "wrfout", args.domain)
        start = min(frames)
        expected = [start + timedelta(minutes=offset) for offset in range(0, args.duration_min + 1, args.interval_min)]
        if sorted(frames) != expected:
            raise ValueError(f"Expected {len(expected)} frames at {args.interval_min}-minute intervals")
        for valid in expected:
            path, index = frames[valid]
            with Dataset(path) as nc:
                if not np.isclose(float(nc.DX), args.dx):
                    raise ValueError(f"{path.name} has DX={nc.DX}, expected {args.dx:g} m")
                lat, lon, terrain = (read(nc, key, index) for key in ("XLAT", "XLONG", "HGT"))
                if not (lat.min() < site.lat < lat.max() and lon.min() < site.lon < lon.max()):
                    raise ValueError(f"{site.name} is outside the {args.domain} grid")
                products = diagnostics(nc, index, lat, lon, terrain)
                for name, (values, _units, _wind) in products.items():
                    if values.shape != terrain.shape or np.isinf(values).any():
                        raise ValueError(f"Invalid {name} at {valid} UTC")
                    # The cumulus base is masked where the estimated cloud is absent.
                    if not name.startswith("Cumulus cloud base") and not np.isfinite(values).all():
                        raise ValueError(f"Non-finite {name} at {valid} UTC")
            print(f"{valid} UTC · {args.domain} · {len(products)} products checked")
        print(f"PASS · {args.dx:g} m · {len(expected)} frames · ArWen executor {receipt['wall_seconds']:.1f} s")
    except (ValueError, KeyError, OSError) as error:
        parser.exit(1, f"smoke_check: {error}\n")


if __name__ == "__main__":
    main()
