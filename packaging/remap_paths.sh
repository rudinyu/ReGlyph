# Sourced by the build scripts (ROOT set): keep this machine's folders out of the
# Rust binaries, which otherwise carry the source paths of every crate.
# tools/check_local_paths.py verifies the result.
_flags=("--remap-path-prefix=$HOME=/home" "--remap-path-prefix=${CARGO_HOME:-$HOME/.cargo}=/cargo"
        "--remap-path-prefix=$ROOT=/reglyph")  # the last match wins
# unit-separator form: a folder name may hold spaces
CARGO_ENCODED_RUSTFLAGS="$(IFS=$'\x1f'; printf '%s' "${_flags[*]}")"
export CARGO_ENCODED_RUSTFLAGS
unset _flags
