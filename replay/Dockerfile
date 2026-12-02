FROM rasp-arwen:3.0.6-source
COPY capture.py /opt/arwen/gpuwm/core/ed_levin_capture.py
RUN python -c "from pathlib import Path; p=Path('/opt/arwen/gpuwm/core/model.py'); s=p.read_text(); marker='            # Scientific accumulators see every committed domain step.'; assert s.count(marker)==1; p.write_text(s.replace(marker, '            if grid_id == 4:\n                from gpuwm.core.ed_levin_capture import record\n                record(node, clock)\n'+marker))"
# ArWen fingerprints the Git tree for its preparation and history receipts.
RUN git -C /opt/arwen add gpuwm/core/model.py gpuwm/core/ed_levin_capture.py \
    && git -C /opt/arwen -c user.name="RASP build" -c user.email="build@localhost" commit -m "Record committed Ed Levin d04 replay fields"
