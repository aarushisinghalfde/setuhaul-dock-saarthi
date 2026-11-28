#!/usr/bin/env bash
# Build the SPA with Cognito settings and sync to the private S3 bucket, then invalidate CloudFront.
source "$(dirname "$0")/_common.sh"
need npm; need aws
B="$(terraform -chdir="$TF" output -raw spa_bucket 2>/dev/null || echo '<spa-bucket>')"
D="$(terraform -chdir="$TF" output -raw cloudfront_distribution_id 2>/dev/null || echo '<distribution-id>')"
run env VITE_AUTH_MODE=cognito npm --prefix "$ROOT/web" run build
run aws s3 sync "$ROOT/web/dist" "s3://$B" --delete
run aws cloudfront create-invalidation --distribution-id "$D" --paths "/*"
