import pytest


@pytest.fixture(autouse=True)
def no_real_anypoint(monkeypatch, tmp_path):
    """Tests never touch the real Anypoint org: no sign-in, no contract change, no saved state from this machine."""
    from demo import anypoint, apilane, apimanager

    monkeypatch.setattr(anypoint, "REVOCATION_FILE", tmp_path / "anypoint-revocation.json")
    monkeypatch.setattr(apilane, "SNAPSHOT_FILE", tmp_path / "anypoint-api-gateway.json")
    monkeypatch.setattr(apilane, "KEY_FILE", tmp_path / "api_token_key.pem")
    for key in ("ANYPOINT_USERNAME", "ANYPOINT_PASSWORD", "FOLLOWUP_CLIENT_ID", "FOLLOWUP_CLIENT_SECRET", "SOR_API_GATEWAY_URL", "SOR_UPSTREAM_URL"):
        monkeypatch.delenv(key, raising=False)

    def refuse(*args, **kwargs):
        raise AssertionError("a test tried to change a contract in the real Anypoint org")

    monkeypatch.setattr(apimanager, "set_agent_contract", refuse)
    monkeypatch.setattr(apimanager, "wait_for_gateway", refuse)
