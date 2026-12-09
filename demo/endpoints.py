"""Endpoint configuration: config/endpoints.yaml, with live overrides from the Setting table."""

import copy
import os
import re

import yaml
from django.conf import settings

from .models import Setting

_VAR = re.compile(r"\$\{([A-Z0-9_]+)\}")


def _expand(value):
    if isinstance(value, str):
        return _VAR.sub(lambda m: os.environ.get(m.group(1), ""), value)
    if isinstance(value, dict):
        return {k: _expand(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_expand(v) for v in value]
    return value


def base_config() -> dict:
    # The workshop proxy's OpenAI-compatible base is the embeddings URL minus its last segment.
    if not os.environ.get("AOAI_BASE_URL") and os.environ.get("AOAI_EMBEDDINGS_URL"):
        os.environ["AOAI_BASE_URL"] = os.environ["AOAI_EMBEDDINGS_URL"].rsplit("/embeddings", 1)[0]
    return _expand(yaml.safe_load(settings.ENDPOINTS_FILE.read_text()))


def load() -> dict:
    """Effective configuration = file + overrides. Read per call so a change applies to the next step."""
    config = copy.deepcopy(base_config())
    for override in Setting.objects.all():
        node = config
        parts = override.key.split(".")
        for part in parts[:-1]:
            node = node.setdefault(part, {})
        node[parts[-1]] = override.value
    return config


def agent(name: str) -> dict:
    return load()["agents"].get(name, {"endpoint": "local", "model": "mock", "protocol": "a2a-1.0"})


def model_for(agent_name: str) -> tuple[str, dict]:
    config = load()
    profile = agent(agent_name).get("model", "mock")
    if settings.DEMO_FORCE_MOCK_LLM:
        profile = "mock"
    return profile, config["models"][profile]


def set_override(key: str, value) -> None:
    Setting.objects.update_or_create(key=key, defaults={"value": value})


def redacted() -> dict:
    """Configuration safe to show on screen and put in an export (no secrets are stored in it anyway)."""
    config = load()
    headers = config.get("telemetry", {}).get("otlp_headers")
    if headers:
        config["telemetry"]["otlp_headers"] = "<set>"
    return config
