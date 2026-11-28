#!/usr/bin/env bash
# Remove everything after grading. Dry-run lists steps; --execute --yes destroys (irreversible).
source "$(dirname "$0")/_common.sh"
YES=0; for a in "$@"; do [[ "$a" == "--yes" ]] && YES=1; done
if [[ $EXECUTE == 1 && $YES != 1 ]]; then echo "refusing: pass both --execute and --yes to destroy"; exit 1; fi
run aws bedrock-agentcore-control delete-agent-runtime --region "$REGION" --agent-runtime-id "${AGENT_RUNTIME_ID:-<id>}"
run aws s3 rm "s3://$(terraform -chdir="$TF" output -raw spa_bucket 2>/dev/null || echo '<spa-bucket>')" --recursive
run terraform -chdir="$TF" destroy -auto-approve
echo "State bucket (bootstrap) is kept on purpose; delete it last with terraform -chdir=$TF/bootstrap destroy."
