#!/usr/bin/env bash
# Copy secrets from your local .env into SSM SecureString parameters (/docksaarthi/*). Values are never printed.
source "$(dirname "$0")/_common.sh"
need aws
declare -A MAP=( [DATABASE_URL]=database_url [REDIS_URL]=redis_url [OPENROUTER_API_KEY]=openrouter_api_key
                 [LANGSMITH_API_KEY]=langsmith_api_key [CLOUDFRONT_SECRET]=cloudfront_origin_secret )
for k in "${!MAP[@]}"; do
  v="$(env_get "$k")"
  if [[ -z "$v" || "$v" == *dummy* || "$v" == change-me* ]]; then echo "skip $k (empty or dummy)"; continue; fi
  name="/docksaarthi/${MAP[$k]}"
  if [[ $EXECUTE == 1 ]]; then
    aws ssm put-parameter --region "$REGION" --name "$name" --type SecureString --overwrite --value "$v" >/dev/null
    echo "+ set $name"
  else
    echo "[dry-run] aws ssm put-parameter --name $name --type SecureString --overwrite --value ****"
  fi
done
