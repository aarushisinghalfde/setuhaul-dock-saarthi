"""AgentCore Runtime entry point (zip root, course pattern: runtime.py imports the app and runs it).
The SDK app serves GET /ping and POST /invocations on port 8080. Deployed by scripts/deploy_agentcore.py."""
from agent.runtime import app

if __name__ == "__main__":
    if app is None:
        raise SystemExit("bedrock-agentcore is not installed: this file only runs inside the AgentCore package")
    app.run()
