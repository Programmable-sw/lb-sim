#!/usr/bin/env bash
set -eu
cd "$(dirname "$0")"
sha256sum -c SHA256SUMS >/dev/null
dir=$(mktemp -d)
trap 'rm -rf "$dir"' EXIT
xz -dc core/libhtsim.a.xz > "$dir/libhtsim.a"
g++ -std=c++17 -O2 -include ./pair_keys.h -Icore sendonly.cpp backend.cpp "$dir/libhtsim.a" -o "${1:-/tmp/strict8-frozen-simulate}"
