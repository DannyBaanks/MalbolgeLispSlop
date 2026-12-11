#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
mkdir -p build
zig build-exe -O ReleaseFast src/bolge19.zig -lc -femit-bin=build/bolge19
zig build-exe -O ReleaseFast src/materialize_mb.zig -femit-bin=build/materialize_mb
printf 'built build/bolge19 and build/materialize_mb with Zig %s\n' "$(zig version)"
