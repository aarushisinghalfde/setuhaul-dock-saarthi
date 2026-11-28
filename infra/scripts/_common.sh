#!/usr/bin/env bash
# Shared helpers. Every script is DRY-RUN by default: it prints the commands. Pass --execute to run them.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
TF="$ROOT/infra/terraform"
REGION="${AWS_REGION:-ap-south-1}"
EXECUTE=0
for a in "$@"; do [[ "$a" == "--execute" ]] && EXECUTE=1; done
run() { if [[ $EXECUTE == 1 ]]; then echo "+ $*"; "$@"; else echo "[dry-run] $*"; fi; }
# read KEY from the local .env without echoing it
env_get() { { grep -E "^$1=" "${ENV_FILE:-$ROOT/.env}" 2>/dev/null || true; } | head -1 | cut -d= -f2- ; }
need() { command -v "$1" >/dev/null || { if [[ $EXECUTE == 1 ]]; then echo "missing tool: $1"; exit 1; else echo "[dry-run] note: $1 not installed here"; fi; }; }
