#!/usr/bin/env bash
# Install the pinned ACE Music V1 Flash runtime (code, MLX environment and weights).
# New songs and new versions run on it; ACE-Step (bootstrap_ace.sh) stays for range edits.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
RUNTIME_ROOT="$PROJECT_ROOT/.runtime"
FLASH_ROOT="$RUNTIME_ROOT/ace-music-flash"
MODEL_ROOT="$RUNTIME_ROOT/models"
FLASH_TAG="v0.3.2"
FLASH_COMMIT="9ceb015365da1b90dbeaab9e64f8e75ca6db1e83"
PYTHON_VERSION="3.12.12"

command -v uv >/dev/null 2>&1 || {
  echo "uv is required. Install it with: brew install uv" >&2
  exit 1
}

mkdir -p "$RUNTIME_ROOT" "$MODEL_ROOT"
if [[ -e "$FLASH_ROOT" && ! -d "$FLASH_ROOT/.git" ]]; then
  echo "Refusing to replace $FLASH_ROOT: it is not a Flash checkout" >&2
  exit 1
fi
if [[ ! -d "$FLASH_ROOT/.git" ]]; then
  git clone --branch "$FLASH_TAG" --depth 1 https://github.com/ACE-Music/ACE-Music-V1-Flash.git "$FLASH_ROOT"
fi

current_commit="$(git -C "$FLASH_ROOT" rev-parse HEAD)"
if [[ "$current_commit" != "$FLASH_COMMIT" ]]; then
  echo "Flash checkout does not match $FLASH_TAG ($FLASH_COMMIT): $current_commit" >&2
  exit 1
fi

uv python install "$PYTHON_VERSION"
(
  cd "$FLASH_ROOT"
  # Only the MLX extra: the PyTorch, vLLM and audio.cpp paths are not used on this Mac.
  UV_PROJECT_ENVIRONMENT=.venv uv sync --locked --extra mlx --python "$PYTHON_VERSION"
)

# Weights come only from the revision in flash-weights.json, and every file is checked
# against its SHA-256. The server starts offline and refuses to run without them.
"$FLASH_ROOT/.venv/bin/python" -I "$SCRIPT_DIR/ace_weights.py" download --models "$MODEL_ROOT" \
  --pins "$SCRIPT_DIR/flash-weights.json"

echo "ACE Music V1 Flash $FLASH_TAG is ready at $FLASH_ROOT with the pinned weights in $MODEL_ROOT"
