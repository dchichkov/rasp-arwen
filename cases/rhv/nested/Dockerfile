FROM rasp-arwen:3.0.6-spawn
COPY model_nested.py /opt/arwen/gpuwm/static/rhv_nested.py
COPY nested-input.npz /opt/arwen/gpuwm/static/rhv_nested_input.npz
COPY install.py /tmp/install-rhv.py
ARG TERRAIN_SMOOTH_MAX_PASSES=32
RUN cd /opt/arwen && python /tmp/install-rhv.py "$TERRAIN_SMOOTH_MAX_PASSES" && git add -f gpuwm/static/rhv_nested_input.npz && git add gpuwm/static/*.py && git -c user.name="RASP build" -c user.email="build@localhost" commit -m "Apply aligned RHV material fractions to the four nested grids"
