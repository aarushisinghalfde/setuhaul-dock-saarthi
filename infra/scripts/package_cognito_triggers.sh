#!/usr/bin/env bash
# Builds infra/.build/cognito_triggers (zipped by Terraform's archive_file): gateway/cognito_triggers.py + common/
# + psycopg for Lambda python3.12 x86_64. Local build step only; uploads nothing.
source "$(dirname "$0")/_common.sh"
OUT="$ROOT/infra/.build/cognito_triggers"
run rm -rf "$OUT"
run mkdir -p "$OUT/gateway" "$OUT/common"
run cp "$ROOT/gateway/cognito_triggers.py" "$OUT/gateway/"
run touch "$OUT/gateway/__init__.py"
run cp "$ROOT/common/__init__.py" "$ROOT/common/settings.py" "$ROOT/common/db.py" "$ROOT/common/secrets.py" "$OUT/common/"
run python3 -m pip install --quiet --target "$OUT" --platform manylinux2014_x86_64 --implementation cp \
    --python-version 3.12 --only-binary=:all: "psycopg[binary]>=3.2"
