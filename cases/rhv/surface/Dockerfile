FROM rasp-arwen:3.0.6-spawn
COPY model_surface.py /opt/arwen/gpuwm/static/rhv_surface.py
COPY surface-input.npz /opt/arwen/gpuwm/static/rhv_surface_input.npz
RUN cd /opt/arwen && python -c "from pathlib import Path; p=Path('gpuwm/static/highres_production.py'); s=p.read_text(); anchor='        from .terrain_autosmooth import prepare_fields, bind_receipt'; assert s.count(anchor)==1; p.write_text(s.replace(anchor, '        from .rhv_surface import prescribed_surface\n        fields = prescribed_surface(fields, grid, domain_id, detail)\n'+anchor))" \
    && git add -f gpuwm/static/rhv_surface_input.npz && git add gpuwm/static/*.py \
    && git -c user.name="RASP build" -c user.email="build@localhost" commit -m "Ingest RHV survey terrain, municipal surface fractions and prescribed albedo"
