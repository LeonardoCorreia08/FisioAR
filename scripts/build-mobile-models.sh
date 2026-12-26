#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

CLI_PACKAGE="@gltf-transform/cli@4.5.1"
CORE_PACKAGE="@gltf-transform/core@4.5.1"
EXTENSIONS_PACKAGE="@gltf-transform/extensions@4.5.1"
EXERCISES=(
  back-squat
  bicycle-crunch
  burpee
  jumping-jacks
  kettlebell-swing
  overhead-squat
  pike-walk
  pistol
  plank
  push-up
  quick-steps
  situps
  start-bicycle-situp
)

TMP_DIR="$(mktemp -d)"
trap 'rm -rf "$TMP_DIR"' EXIT

mkdir -p models/mobile-exercises models/mobile-hero "$TMP_DIR/gltf-tools"
rm -f models/mobile-exercises/*.glb models/mobile-hero/*.glb

# NodeIO is used once to strip unused facial morph targets. This removes
# large expression payloads while preserving the skeletal exercise animation.
 npm install --prefix "$TMP_DIR/gltf-tools" --no-save "$CORE_PACKAGE" "$EXTENSIONS_PACKAGE"
cp scripts/strip-mobile-morph-targets.mjs "$TMP_DIR/gltf-tools/strip-mobile-morph-targets.mjs"

build_mobile_glb() {
  local input="$1"
  local output="$2"
  local name="$3"
  local resized="$TMP_DIR/${name}-512.glb"
  local jpeg="$TMP_DIR/${name}-jpeg.glb"
  local optimized="$TMP_DIR/${name}-optimized.glb"
  local morph_stripped="$TMP_DIR/${name}-morph-stripped.glb"

  echo "Mobile GLB: $name"

  npx --yes "$CLI_PACKAGE" resize "$input" "$resized" --width 512 --height 512
  npx --yes "$CLI_PACKAGE" jpeg "$resized" "$jpeg" --quality 82 --formats "*" --slots "*"

  # Keep the skeleton hierarchy intact: no flatten/join/instancing. Geometry is
  # simplified to 35%, textures are capped at 512px/JPEG for iOS and Android compatibility, and vertex/animation
  # attributes are quantized without requiring Draco or a runtime decoder.
  npx --yes "$CLI_PACKAGE" optimize "$jpeg" "$optimized" \
    --simplify true \
    --simplify-ratio 0.35 \
    --simplify-error 0.015 \
    --compress quantize \
    --texture-compress false \
    --texture-size 512 \
    --flatten false \
    --join false \
    --instance false \
    --palette false \
    --weld true

  # Remove facial expressions/blendshapes (not used in exercise motion), then
  # prune their now-unused accessors and binary buffer views.
  node "$TMP_DIR/gltf-tools/strip-mobile-morph-targets.mjs" "$optimized" "$morph_stripped"
  npx --yes "$CLI_PACKAGE" prune "$morph_stripped" "$output"

  test -s "$output"
  echo "SIZE $(basename "$output") $(stat -c '%s' "$output") bytes"
}

for id in "${EXERCISES[@]}"; do
  build_mobile_glb "models/exercises/${id}.glb" \
    "models/mobile-exercises/${id}-mobile.glb" "$id"
done

build_mobile_glb "models/hero/fisioar-polichinelo-lowpoly.glb" \
  "models/mobile-hero/fisioar-polichinelo-mobile.glb" "polichinelo"

echo "Mobile GLB variants generated:"
du -h models/mobile-exercises/*.glb models/mobile-hero/*.glb
