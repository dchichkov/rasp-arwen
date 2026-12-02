ARG CUDA_IMAGE=nvidia/cuda:12.9.1-devel-ubuntu24.04
FROM ${CUDA_IMAGE} AS base

RUN apt-get update && apt-get install -y --no-install-recommends \
    ca-certificates curl git python3 python3-venv \
    && rm -rf /var/lib/apt/lists/*
RUN python3 -m venv /opt/rasp-venv
ENV PATH=/opt/rasp-venv/bin:$PATH MPLBACKEND=Agg
WORKDIR /work

# Also useful for comparing a local source build to the published binaries.
FROM base AS release
RUN pip install --no-cache-dir 'gpuwm[gpu-cu12]==3.0.6'

FROM release AS plot
RUN pip install --no-cache-dir 'rasterio>=1.4,<2'

FROM base AS source
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential cmake pkg-config python3-dev libssl-dev \
    && rm -rf /var/lib/apt/lists/*
ENV PATH=/root/.cargo/bin:$PATH CARGO_BUILD_JOBS=8
RUN curl -fsSL https://sh.rustup.rs -o /tmp/rustup.sh \
    && sh /tmp/rustup.sh -y --profile minimal --default-toolchain 1.95.0 \
    && rm /tmp/rustup.sh
RUN git clone --depth 1 --branch v3.0.6 https://github.com/recastsystems/arwen.git /opt/arwen \
    && test "$(git -C /opt/arwen rev-parse HEAD)" = 92afdc1f43ff0c960af7502ebdc0c0e6671cdc86
WORKDIR /opt/arwen
RUN pip install --no-cache-dir './gpuwm-data' './gpuwm-kernels' './gpuwm-kernels-startup' -e '.[gpu-cu12]'
RUN cd tools/rw_wps && cargo build --release --locked --offline
COPY --from=release /opt/rasp-venv/lib/python3.12/site-packages/gpuwm/libexec/bridges /opt/arwen/gpuwm/libexec/bridges
RUN git config --system --add safe.directory /opt/arwen
RUN pip install --no-cache-dir 'wrf-rust>=0.2.39,<0.3'
WORKDIR /work
