# Cross-build environment for the portable Windows folder (ADR 0005).
# Holds tools only: no project files, no Microsoft SDK (cargo-xwin downloads it
# into the cache volume at build time; do not publish an image or volume with it).
FROM node:24-trixie-slim AS node

FROM rust:1.100.1-trixie
RUN apt-get update \
 && apt-get install -y --no-install-recommends clang libarchive-tools lld llvm zip \
 && rm -rf /var/lib/apt/lists/*
# Debian installs these with version suffixes or outside PATH
ENV PATH="/usr/lib/llvm-19/bin:${PATH}"
RUN rustup target add x86_64-pc-windows-msvc \
 && cargo install --locked cargo-xwin --version 0.24.2
COPY --from=node /usr/local/bin/node /usr/local/bin/node
COPY --from=node /usr/local/lib/node_modules /usr/local/lib/node_modules
RUN ln -s ../lib/node_modules/npm/bin/npm-cli.js /usr/local/bin/npm \
 && npm install -g pnpm@12.26.0
COPY --from=ghcr.io/astral-sh/uv:0.13.12 /uv /usr/local/bin/uv
ENV REGLYPH_BUILD_CONTAINER=1
ENV CARGO_TARGET_DIR=/cache/target XWIN_CACHE_DIR=/cache/xwin UV_CACHE_DIR=/cache/uv \
    UV_PYTHON_INSTALL_DIR=/cache/python UV_PROJECT_ENVIRONMENT=/cache/venv \
    npm_config_store_dir=/cache/pnpm pnpm_config_store_dir=/cache/pnpm
COPY entrypoint.sh /usr/local/bin/reglyph-windows
ENTRYPOINT ["bash", "/usr/local/bin/reglyph-windows"]
