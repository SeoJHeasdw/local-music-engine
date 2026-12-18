#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
FLASH_ROOT="$PROJECT_ROOT/.runtime/ace-music-flash"
MODEL_ROOT="$PROJECT_ROOT/.runtime/models"
PORT="${MUSIC_ENGINE_FLASH_PORT:-18003}"
HOST="${MUSIC_ENGINE_FLASH_HOST:-127.0.0.1}"
case "$HOST" in
  127.0.0.1|localhost|::1) ;;
  *) echo "Flash host must be a loopback address" >&2; exit 1 ;;
esac

if [[ ! -x "$FLASH_ROOT/.venv/bin/python" ]]; then
  echo "Flash runtime is missing. Run ./scripts/bootstrap_flash.sh first." >&2
  exit 1
fi

# Start only on the pinned weights, and offline: a missing file stops here.
"$FLASH_ROOT/.venv/bin/python" -I "$SCRIPT_DIR/ace_weights.py" check --models "$MODEL_ROOT" \
  --pins "$SCRIPT_DIR/flash-weights.json" --model ace-music-v1-flash
export HF_HUB_OFFLINE="1"
export TOKENIZERS_PARALLELISM="false"
export HF_HUB_DISABLE_TELEMETRY="1"
# Flash reads saved choices (model folder, MLX precision) from ~/.config/acemusic. A separate
# ACE Music app on this Mac must not change what this engine runs.
export XDG_CONFIG_HOME="$PROJECT_ROOT/.runtime/flash-server/config"
export XDG_DATA_HOME="$PROJECT_ROOT/.runtime/flash-server/data"
export MUSIC_ENGINE_ACE_API_KEY_FILE="${MUSIC_ENGINE_ACE_API_KEY_FILE:-$PROJECT_ROOT/.runtime/ace-api-key}"

cd "$FLASH_ROOT"
exec .venv/bin/python "$SCRIPT_DIR/flash_api_server.py" --host "$HOST" --port "$PORT"
