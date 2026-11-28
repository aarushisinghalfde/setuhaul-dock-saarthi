"""Resolve secrets from SSM SecureString parameters named by `*_SSM_PARAM` env vars (cloud only).
Used by the gateway Lambda entry and the AgentCore runtime. No-op locally (no *_SSM_PARAM set)."""
from __future__ import annotations

import os

_SECRET_ENV = {
    "DATABASE_URL_SSM_PARAM": "DATABASE_URL",
    "REDIS_URL_SSM_PARAM": "REDIS_URL",
    "OPENROUTER_API_KEY_SSM_PARAM": "OPENROUTER_API_KEY",
    "LANGSMITH_API_KEY_SSM_PARAM": "LANGSMITH_API_KEY",
    "CLOUDFRONT_SECRET_SSM_PARAM": "CLOUDFRONT_SECRET",
    "AGENTCORE_RUNTIME_ARN_SSM_PARAM": "AGENTCORE_RUNTIME_ARN",
    "GEOAPIFY_API_KEY_SSM_PARAM": "GEOAPIFY_API_KEY",   # written by scripts/deploy_agentcore.py
}


def load_ssm_secrets() -> list[str]:
    names = {os.environ[k]: v for k, v in _SECRET_ENV.items() if os.environ.get(k) and not os.environ.get(v)}
    if not names:
        return []
    import boto3

    resp = boto3.client("ssm").get_parameters(Names=list(names), WithDecryption=True)
    for p in resp["Parameters"]:
        os.environ[names[p["Name"]]] = p["Value"]
    return [names[p["Name"]] for p in resp["Parameters"]]
