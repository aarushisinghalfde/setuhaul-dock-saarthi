#!/usr/bin/env bash
# Build the gateway Lambda image and push to ECR. Prints the image URI for terraform.tfvars (gateway_image_uri).
source "$(dirname "$0")/_common.sh"
need docker; need aws
ACCOUNT="$(aws sts get-caller-identity --query Account --output text 2>/dev/null || echo 123456789012)"
REPO="${ECR_REPO:-docksaarthi-pilot-gateway}"
TAG="${TAG:-$(git -C "$ROOT" rev-parse --short HEAD)}"
URI="$ACCOUNT.dkr.ecr.$REGION.amazonaws.com/$REPO:$TAG"
run bash -c "aws ecr get-login-password --region $REGION | docker login --username AWS --password-stdin $ACCOUNT.dkr.ecr.$REGION.amazonaws.com"
run docker build --platform linux/amd64 --provenance=false -f "$ROOT/infra/docker/Dockerfile.lambda" -t "$URI" "$ROOT"
run docker push "$URI"
echo "gateway_image_uri = \"$URI\""
