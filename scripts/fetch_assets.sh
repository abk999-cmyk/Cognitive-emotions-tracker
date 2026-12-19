#!/usr/bin/env bash
# Download the MediaPipe face-tracking assets once (~18 MB) and vendor them locally,
# so the app never loads code or models from a CDN at runtime.
# Versions and SHA-256 hashes are pinned; a mismatch aborts.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
VENDOR="$ROOT/static/vendor/mediapipe"
MODELS="$ROOT/static/models"

MP_VERSION="1.5.0"
MP_TGZ_URL="https://registry.npmjs.org/@mediapipe/tasks-vision/-/tasks-vision-${MP_VERSION}.tgz"
MP_TGZ_SHA="a7c5ae711487d0d68b30d8d725d8fd468f89b3573a80d37d22879cab57db1350"
MODEL_URL="https://storage.googleapis.com/mediapipe-models/face_landmarker/face_landmarker/float16/1/face_landmarker.task"
MODEL_SHA="64184e229b263107bc2b804c6625db1341ff2bb731874b0bcc2fe6544e0bc9ff"

check() { # file expected_sha
  local got
  got="$(shasum -a 256 "$1" | awk '{print $1}')"
  if [ "$got" != "$2" ]; then
    echo "SHA-256 mismatch for $1 (got $got, expected $2)" >&2
    return 1
  fi
}

# MediaPipe's JS bundle has a built-in usage logger that POSTs performance stats to
# Google every 60 s, with no option to turn it off. Point it at a local endpoint
# that discards everything (tracker/server.py), so nothing leaves this Mac.
TELEMETRY_URL="https://odml.pa.googleapis.com/v1/log"
LOCAL_SINK="/mediapipe-telemetry-sink"
patch_telemetry() {
  local f="$VENDOR/vision_bundle.mjs"
  if grep -q "$TELEMETRY_URL" "$f"; then
    sed -i '' "s#${TELEMETRY_URL}#${LOCAL_SINK}#g" "$f"
  fi
  if grep -q "odml.pa.googleapis.com" "$f" || ! grep -q "$LOCAL_SINK" "$f"; then
    echo "Could not disable MediaPipe's telemetry in $f; refusing to continue." >&2
    exit 1
  fi
}

if [ -f "$VENDOR/vision_bundle.mjs" ] && [ -f "$VENDOR/wasm/vision_wasm_internal.wasm" ] && [ -f "$MODELS/face_landmarker.task" ]; then
  patch_telemetry
  exit 0
fi

TMP="$(mktemp -d)"
trap 'rm -r "$TMP"' EXIT

echo "Fetching MediaPipe tasks-vision ${MP_VERSION} (one-time, ~18 MB)..."
curl -sSfL -o "$TMP/mp.tgz" "$MP_TGZ_URL"
check "$TMP/mp.tgz" "$MP_TGZ_SHA"
tar -xzf "$TMP/mp.tgz" -C "$TMP" package/vision_bundle.mjs package/wasm/vision_wasm_internal.js \
  package/wasm/vision_wasm_internal.wasm package/LICENSE
mkdir -p "$VENDOR/wasm"
cp "$TMP/package/vision_bundle.mjs" "$TMP/package/LICENSE" "$VENDOR/"
cp "$TMP/package/wasm/vision_wasm_internal.js" "$TMP/package/wasm/vision_wasm_internal.wasm" "$VENDOR/wasm/"
patch_telemetry

echo "Fetching face landmarker model (3.6 MB)..."
mkdir -p "$MODELS"
curl -sSfL -o "$TMP/face_landmarker.task" "$MODEL_URL"
check "$TMP/face_landmarker.task" "$MODEL_SHA"
cp "$TMP/face_landmarker.task" "$MODELS/"
echo "Assets ready."
