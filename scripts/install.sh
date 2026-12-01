#!/usr/bin/env bash
# Install the dispatcher skill idempotently without overwriting conflicts.
# Run: bash scripts/install.sh; requires Bash, ln, and a local checkout.
set -euo pipefail
repo_root="$(cd "$(dirname "$0")/.." && pwd -P)"
skills_dir="${SKILLS_DIR:-$HOME/.agents/skills}"
for skill in agent-use; do
  target="$skills_dir/$skill"
  source_path="$repo_root/skills/$skill"
  if [[ -e "$target" || -L "$target" ]]; then
    if [[ ! -L "$target" || "$(readlink "$target")" != "$source_path" ]]; then
      printf 'Installation failed: conflicting content at %s; left unchanged\n' "$target" >&2
      exit 1
    fi
  fi
done
registry="$repo_root/config/dispatcher.json"
config_base="$HOME/.config"
if [[ -n "${XDG_CONFIG_HOME:-}" && "$XDG_CONFIG_HOME" == /* ]]; then
    config_base="$XDG_CONFIG_HOME"
fi
target="$config_base/agent-use/dispatcher.json"
mkdir -p "$(dirname "$target")"
python3 -B - "$target" "$registry" <<'PY'
import os
from pathlib import Path
import sys
target, registry = sys.argv[1:]
try:
    os.symlink(registry, target)
except FileExistsError:
    try:
        matches = Path(target).is_symlink() and Path(target).resolve(strict=True) == Path(registry).resolve(strict=True)
    except (OSError, RuntimeError):
        matches = False
    if not matches:
        print(f"Refusing to replace the existing registry: {target}", file=sys.stderr)
        print(f'Use AGENT_USE_CONFIG="{registry}" temporarily, or merge the registries yourself.', file=sys.stderr)
        sys.exit(1)
    print(f"Already installed: {target}")
else:
    print(f"Installed: {target}")
PY
mkdir -p "$skills_dir"
for skill in agent-use; do
  target="$skills_dir/$skill"
  if [[ ! -L "$target" ]]; then
    ln -s "$repo_root/skills/$skill" "$target"
  fi
  printf 'Installed: %s\n' "$target"
done
