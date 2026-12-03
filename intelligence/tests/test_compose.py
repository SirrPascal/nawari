from pathlib import Path

import yaml

COMPOSE = Path(__file__).resolve().parents[1] / "deploy/compose.yaml"


def test_candidate_is_isolated_and_cannot_contact_external_ai_by_default():
    config = yaml.safe_load(COMPOSE.read_text())
    services = config["services"]
    assert set(services) == {"open-webui", "ollama"}
    assert all("candidate" in service["profiles"] for service in services.values())
    assert config["networks"]["intelligence_internal"]["internal"] is True
    assert services["open-webui"]["ports"] == [
        "127.0.0.1:${NAWARI_INTELLIGENCE_LOOPBACK_PORT:-13000}:8080"
    ]
    assert "ports" not in services["ollama"]
    assert services["open-webui"]["environment"]["ENABLE_OPENAI_API"] == "false"
    assert services["open-webui"]["environment"]["ENABLE_TOOL_SERVERS"] == "false"
    assert services["open-webui"]["environment"]["ENABLE_SIGNUP"] == "false"
    assert services["open-webui"]["environment"]["WEBUI_SECRET_KEY_FILE"] == (
        "/app/backend/data/.webui_secret_key"
    )
    assert services["open-webui"]["command"] == [
        "bash",
        "-c",
        "umask 077; exec bash start.sh",
    ]
    assert all(
        service["mem_limit"] and service["cpus"] for service in services.values()
    )
