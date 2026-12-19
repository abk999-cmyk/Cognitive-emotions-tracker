#!/usr/bin/env bash
# One-command start for the Cognitive Emotions Tracker v2.
#   ./start.sh            set up (first run only), start the server, open the dashboard
#   PORT=9000 ./start.sh  use another port
#   NO_BROWSER=1 ./start.sh   don't open a browser window
# Everything runs on this Mac: the server listens on 127.0.0.1 only.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")"
PORT="${PORT:-8765}"
URL="http://127.0.0.1:${PORT}"

# 1. Python environment (once). Prefers uv; falls back to python3 -m venv.
if [ ! -x .venv/bin/python ]; then
  echo "Creating Python environment in .venv ..."
  if command -v uv >/dev/null 2>&1; then
    uv venv --python 3.13 .venv >/dev/null 2>&1 || uv venv .venv
  else
    python3 -m venv .venv
  fi
fi
if [ ! -f .venv/.deps-ok ] || [ requirements.txt -nt .venv/.deps-ok ]; then
  echo "Installing Python packages ..."
  if command -v uv >/dev/null 2>&1; then
    uv pip install --python .venv/bin/python -q -r requirements.txt
  else
    .venv/bin/python -m pip install -q -r requirements.txt
  fi
  touch .venv/.deps-ok
fi

# 2. Face-tracking assets (once, ~18 MB, hash-checked).
./scripts/fetch_assets.sh

# 3. Open the dashboard once the server answers. Chrome's --app mode gives it its
#    own window, which can sit behind your other windows while it tracks.
if [ "${NO_BROWSER:-0}" != "1" ]; then
  (
    for _ in $(seq 1 60); do
      curl -sf "${URL}/api/settings" >/dev/null 2>&1 && break
      sleep 0.25
    done
    # Launch Chrome through macOS (`open`), never by running its binary from this
    # shell: macOS attributes camera/mic permission to whoever launched the app, so a
    # Chrome started from a terminal would ask on the terminal's behalf, and the
    # camera request can hang with no prompt. If Chrome is already running, `open -n`
    # just hands the URL to it.
    if [ -d "/Applications/Google Chrome.app" ]; then
      open -na "Google Chrome" --args --app="$URL"
    else
      open "$URL"
    fi
  ) &
fi

echo "Cognitive Emotions Tracker running at ${URL}  (Ctrl+C to stop)"
exec .venv/bin/python -m tracker --port "$PORT" --log-level warning
