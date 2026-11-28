#!/usr/bin/env bash
# Package the agent (class zip pattern, ADR-006) and create/update the AgentCore Runtime. Python 3.12, arm64.
# Env vars go into the runtime config (SSM parameter NAMES only, never values); .env is never packaged.
# UNCERTAIN: bedrock-agentcore-control CLI flags change between versions; check `aws bedrock-agentcore-control help`.
source "$(dirname "$0")/_common.sh"
need aws
BUILD="$ROOT/infra/.build/agent"; ZIP="$ROOT/infra/.build/agent.zip"
BUCKET="${AGENT_BUCKET:-$(terraform -chdir="$TF" output -raw agent_artifact_bucket 2>/dev/null || echo docksaarthi-pilot-agent-artifacts-123456789012)}"
ROLE="${AGENT_ROLE:-$(terraform -chdir="$TF" output -raw agentcore_runtime_role_arn 2>/dev/null || echo arn:aws:iam::123456789012:role/docksaarthi-pilot-agentcore-runtime)}"
NAME="docksaarthi_agent"
run rm -rf "$BUILD" "$ZIP"
run mkdir -p "$BUILD"
for d in agent capacity common config models; do run cp -r "$ROOT/$d" "$BUILD/"; done
run python3 -m pip install --quiet --target "$BUILD" --platform manylinux2014_aarch64 --implementation cp \
    --python-version 3.12 --only-binary=:all: -r "$ROOT/infra/docker/requirements-agent.txt"
run python3 -c "import shutil; shutil.make_archive('${ZIP%.zip}', 'zip', '$BUILD')"
run aws s3 cp "$ZIP" "s3://$BUCKET/agent/$(git -C "$ROOT" rev-parse --short HEAD).zip"
ENV_JSON='{"APP_ENV":"aws","LLM_FAKE":"0","DATABASE_URL_SSM_PARAM":"/docksaarthi/database_url","OPENROUTER_API_KEY_SSM_PARAM":"/docksaarthi/openrouter_api_key","LANGSMITH_API_KEY_SSM_PARAM":"/docksaarthi/langsmith_api_key","LANGSMITH_TRACING":"true","LANGSMITH_PROJECT":"docksaarthi"}'
if aws bedrock-agentcore-control list-agent-runtimes --region "$REGION" --query "agentRuntimes[?agentRuntimeName=='$NAME'].agentRuntimeId" --output text 2>/dev/null | grep -q .; then
  ACTION=update-agent-runtime
else
  ACTION=create-agent-runtime
fi
run aws bedrock-agentcore-control "$ACTION" --region "$REGION" --agent-runtime-name "$NAME" --role-arn "$ROLE" \
    --agent-runtime-artifact "codeConfiguration={code={s3={bucket=$BUCKET,prefix=agent/}},runtime=PYTHON_3_12,entryPoint=[agent/runtime.py]}" \
    --network-configuration networkMode=PUBLIC --environment-variables "$ENV_JSON"
echo "Then set agentcore_runtime_arn in terraform.tfvars and re-plan."
