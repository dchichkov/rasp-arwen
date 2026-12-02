FROM rasp-arwen:3.0.6-replay
COPY fixed-spawn.patch /tmp/fixed-spawn.patch
RUN cd /opt/arwen && git apply /tmp/fixed-spawn.patch && git add gpuwm && git -c user.name="RASP build" -c user.email="build@localhost" commit -m "Prepare own-grid statics for scheduled nest births"
