#!/usr/bin/env bash
# Superseded by scripts/deploy_agentcore.py, which release.yml runs on every version tag. Kept as a manual entry:
#   infra/scripts/deploy_agent.sh --version v0.4.0 --bucket <agent bucket> --role <runtime role ARN>
source "$(dirname "$0")/_common.sh"
cd "$ROOT" && exec python3 -m scripts.deploy_agentcore "$@"
