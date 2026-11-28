"""Package the agent and create/update the AgentCore Runtime (class zip pattern, ADR-006). Run by release.yml.

    python -m scripts.deploy_agentcore --version v0.4.0 [--bucket B --role ARN] [--dry-run]

1. Copies agent/ capacity/ common/ config/ models/ + runtime.py into a build folder (trained .pkl models included,
   .env never), and pip-installs requirements-agent.txt for linux arm64 / CPython 3.12 (binary wheels only),
   pinned to the versions that trained the models so the pickles load.
2. Zips it, uploads s3://<bucket>/agent/<version>.zip.
3. Creates or updates runtime `docksaarthi_agent` (PYTHON_3_12, entry runtime.py, PUBLIC network, env holds SSM
   parameter NAMES only), waits for READY, and writes its ARN to SSM /docksaarthi/agentcore_runtime_arn, which the
   gateway reads at cold start. Deleting that parameter (or AGENT_MODE=inprocess) puts the agent back in-process.
"""
from __future__ import annotations

import argparse
import importlib.metadata as md
import json
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BUILD = ROOT / "infra" / ".build" / "agent"
NAME = "docksaarthi_agent"
REGION = __import__("os").environ.get("AWS_REGION") or "ap-south-1"
ARN_PARAM = "/docksaarthi/agentcore_runtime_arn"
PINNED = ("scikit-learn", "numpy", "scipy", "joblib")  # must match the versions that pickled the models
ENV = {
    "APP_ENV": "aws", "LLM_FAKE": "0", "PRESIDIO_ENABLED": "0",  # Presidio runs in the gateway; spans are passed in
    "DATABASE_URL_SSM_PARAM": "/docksaarthi/database_url",
    "OPENROUTER_API_KEY_SSM_PARAM": "/docksaarthi/openrouter_api_key",
    "LANGSMITH_API_KEY_SSM_PARAM": "/docksaarthi/langsmith_api_key",
    "LANGSMITH_TRACING": "true", "LANGSMITH_PROJECT": "docksaarthi",
}
MAX_ZIP_MB = 240  # AgentCore direct code deploy limit is 250 MB zipped


def build(version: str) -> Path:
    for m in ("langid.pkl", "eta_slip.pkl"):
        if not (ROOT / "models" / m).exists():
            raise SystemExit(f"models/{m} missing: run `python -m agent.langid --train && python -m models.eta_slip --train`")
    shutil.rmtree(BUILD, ignore_errors=True)
    BUILD.mkdir(parents=True)
    ignore = shutil.ignore_patterns("__pycache__", "*.pyc", ".env*", "tests", "*.ipynb")
    for d in ("agent", "capacity", "common", "config", "models"):
        shutil.copytree(ROOT / d, BUILD / d, ignore=ignore)
    shutil.copy(ROOT / "runtime.py", BUILD / "runtime.py")
    reqs = (ROOT / "infra" / "docker" / "requirements-agent.txt").read_text(encoding="utf-8").splitlines()
    pins = []
    for pkg in PINNED:
        try:
            pins.append(f"{pkg}=={md.version(pkg)}")
        except md.PackageNotFoundError:
            pass
    req_file = BUILD.parent / "agent-requirements.txt"
    req_file.write_text("\n".join([r for r in reqs if r.strip() and not r.startswith("#")
                                   and not any(r.lower().startswith(p) for p in PINNED)] + pins) + "\n", encoding="utf-8")
    subprocess.run([sys.executable, "-m", "pip", "install", "--quiet", "--target", str(BUILD),
                    # AgentCore runs Amazon Linux 2023 (glibc 2.34): newer wheels (numpy 2, scikit-learn) ship only
                    # manylinux_2_28 for aarch64, so accept every tag up to 2_34, not just manylinux2014 (2_17).
                    "--platform", "manylinux2014_aarch64", "--platform", "manylinux_2_28_aarch64",
                    "--platform", "manylinux_2_34_aarch64", "--implementation", "cp", "--python-version", "3.12",
                    "--only-binary=:all:", "-r", str(req_file)], check=True)
    for junk in BUILD.rglob("__pycache__"):
        shutil.rmtree(junk, ignore_errors=True)
    zip_base = BUILD.parent / f"agent-{version}"
    zip_path = Path(shutil.make_archive(str(zip_base), "zip", BUILD))
    mb = zip_path.stat().st_size / 1e6
    print(f"package {zip_path.name}: {mb:.1f} MB ({', '.join(pins)})")
    if mb > MAX_ZIP_MB:
        raise SystemExit(f"zip is {mb:.0f} MB, over the {MAX_ZIP_MB} MB AgentCore limit")
    return zip_path


def deploy(zip_path: Path, version: str, bucket: str, role: str) -> str:
    import boto3

    key = f"agent/{version}.zip"
    boto3.client("s3", region_name=REGION).upload_file(str(zip_path), bucket, key)
    ctl = boto3.client("bedrock-agentcore-control", region_name=REGION)
    spec = dict(
        agentRuntimeArtifact={"codeConfiguration": {"code": {"s3": {"bucket": bucket, "prefix": key}},
                                                    "runtime": "PYTHON_3_12", "entryPoint": ["runtime.py"]}},
        roleArn=role, networkConfiguration={"networkMode": "PUBLIC"}, environmentVariables=ENV,
        description=f"DockSaarthi driver agent {version}",
        lifecycleConfiguration={"idleRuntimeSessionTimeout": 900, "maxLifetime": 28800},
    )
    existing = [r for r in ctl.list_agent_runtimes().get("agentRuntimes", []) if r["agentRuntimeName"] == NAME]
    if existing:
        rid = existing[0]["agentRuntimeId"]
        ctl.update_agent_runtime(agentRuntimeId=rid, **spec)
        print(f"updating {rid}")
    else:
        rid = ctl.create_agent_runtime(agentRuntimeName=NAME, **spec)["agentRuntimeId"]
        print(f"created {rid}")
    for _ in range(90):  # up to ~7.5 min
        r = ctl.get_agent_runtime(agentRuntimeId=rid)
        if r["status"] == "READY":
            break
        if r["status"].endswith("FAILED"):
            raise SystemExit(f"runtime {r['status']}: {r.get('failureReason', '')}")
        time.sleep(5)
    else:
        raise SystemExit("runtime did not become READY in time")
    arn = r["agentRuntimeArn"]
    boto3.client("ssm", region_name=REGION).put_parameter(Name=ARN_PARAM, Value=arn, Type="String", Overwrite=True)
    print(json.dumps({"runtime_arn": arn, "version": r.get("agentRuntimeVersion"), "artifact": f"s3://{bucket}/{key}"}))
    return arn


def smoke(arn: str) -> None:
    """Invoke the runtime with a ping: imports the agent, loads both models, checks the DB. Writes no data."""
    import boto3

    payload = {"ping": True}
    resp = boto3.client("bedrock-agentcore", region_name=REGION).invoke_agent_runtime(
        agentRuntimeArn=arn, qualifier="DEFAULT", runtimeSessionId="docksaarthi-release-smoke-" + "0" * 16,
        contentType="application/json", accept="application/json", payload=json.dumps(payload).encode())
    out = json.loads(resp["response"].read())
    print("smoke:", json.dumps(out)[:400])
    warm = out.get("warm") or {}
    failed = [k for k in ("pii", "langid", "eta_model", "db") if not isinstance(warm.get(k), (int, float))]
    if out.get("reply") != "pong" or failed:
        raise SystemExit(f"AgentCore smoke failed: {failed or out}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--version", required=True)
    ap.add_argument("--bucket")
    ap.add_argument("--role")
    ap.add_argument("--dry-run", action="store_true", help="build the zip only")
    ap.add_argument("--no-smoke", action="store_true")
    a = ap.parse_args()
    zip_path = build(a.version)
    if a.dry_run:
        return 0
    if not (a.bucket and a.role):
        raise SystemExit("--bucket and --role are required to deploy")
    arn = deploy(zip_path, a.version, a.bucket, a.role)
    if not a.no_smoke:
        smoke(arn)
    return 0


if __name__ == "__main__":
    sys.exit(main())
