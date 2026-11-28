"""Lambda entry point (image CMD `gateway.lambda_handler.handler`). At cold start, resolve secrets from SSM
SecureString parameters into the environment (common/secrets.py), so no secret is ever in Terraform-managed env
vars, images or git. Then hand over to the FastAPI app (HTTP) or the scheduler jobs."""
from __future__ import annotations

from common.secrets import load_ssm_secrets

load_ssm_secrets()

from agent.warm import warm_up  # noqa: E402 - after secrets are in the environment
from gateway.main import handler as _handler  # noqa: E402

warm_up()  # cold start pays for Presidio/spaCy, the two small models, the DB connection and the LLM clients, not turn 1


def handler(event, context):
    return _handler(event, context)
