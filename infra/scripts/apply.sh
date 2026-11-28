#!/usr/bin/env bash
# Applies an EXISTING reviewed plan only, and only after you type the confirmation phrase. Creates AWS resources (cost).
source "$(dirname "$0")/_common.sh"
need terraform
[[ -f "$TF/tfplan" ]] || { echo "no tfplan: run infra/scripts/plan.sh and review it first"; exit 1; }
terraform -chdir="$TF" show -no-color tfplan | grep -E "^Plan:|will be (created|destroyed|updated)" | tail -40
echo
read -r -p "This creates real AWS resources in $REGION. Type 'apply docksaarthi' to continue: " ok
[[ "$ok" == "apply docksaarthi" ]] || { echo "aborted, nothing applied"; exit 1; }
terraform -chdir="$TF" apply tfplan
