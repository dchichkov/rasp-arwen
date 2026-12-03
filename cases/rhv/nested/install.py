"""Install the RHV static overlay in the pinned ArWen 3.0.6 source image."""
from pathlib import Path

path=Path('/opt/arwen/gpuwm/static/highres_production.py')
text=path.read_text()
anchor='        from .terrain_autosmooth import prepare_fields, bind_receipt'
outside='    if not overlay_active(config, grid):\n        fields = prepare_fields(baseline, grid, domain_id=domain_id, run=run)'
for key in (anchor,outside):
    if text.count(key)!=1:raise RuntimeError(f'Unexpected ArWen static path: {key}')
text=text.replace(anchor,'        from .rhv_nested import prescribed_surface\n        fields = prescribed_surface(fields, grid, domain_id, detail)\n'+anchor)
text=text.replace(outside,'''    if not overlay_active(config, grid):
        if int(domain_id) == 1 and config is not None and config.enabled:
            from .rhv_nested import prescribed_surface
            detail = {}
            baseline = prescribed_surface(baseline, grid, domain_id, detail)
            baseline_receipt = {**(baseline_receipt or {}), **detail}
        fields = prepare_fields(baseline, grid, domain_id=domain_id, run=run)''')
path.write_text(text)

# Keep the measured slope ceiling. A tall ridge may need more passes to attain it.
import sys
budget=int(sys.argv[1]) if len(sys.argv)>1 else 32
if budget!=32:
    smoother=path.with_name("terrain_autosmooth.py")
    src=smoother.read_text()
    if not 32<=budget<=256 or src.count("MAX_PASSES = 32")!=1:
        raise ValueError("Unexpected terrain pass budget")
    smoother.write_text(src.replace("MAX_PASSES = 32",f"MAX_PASSES = {budget}"))
