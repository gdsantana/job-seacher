#!/usr/bin/env bash
set -euo pipefail

if [[ $# -ne 2 || ! $1 =~ ^v(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$ ]]; then
  echo "Usage: $0 vX.Y.Z EMPTY_OUTPUT_DIRECTORY" >&2
  exit 2
fi

tag=$1
out=$2
if [[ -e $out && ( ! -d $out || -n $(find "$out" -mindepth 1 -print -quit) ) ]]; then
  echo "Output directory must be new or empty: $out" >&2
  exit 1
fi
mkdir -p "$out"
stage=$(mktemp -d)
trap 'rm -rf "$stage"' EXIT

cp scripts/install.sh "$out/install.sh"
cp deploy/compose.release.yml "$stage/compose.yml"
cp scripts/update-homelab.sh "$stage/update-homelab.sh"
cp deploy/.env.example "$stage/.env.example"
mkdir "$stage/config"
cp config/sources.yaml config/profiles.yaml "$stage/config/"
printf '%s\n' "$tag" > "$stage/version"
# Sem isto, o tar do macOS inclui entradas ._* e o instalador recusa o pacote.
export COPYFILE_DISABLE=1
tar --no-xattrs -C "$stage" -czf "$out/job-searcher-deploy.tar.gz" compose.yml update-homelab.sh version .env.example config/sources.yaml config/profiles.yaml
