import pytest


@pytest.fixture(autouse=True)
def no_real_anypoint(monkeypatch, tmp_path):
    """Tests never touch the real Anypoint org: no sign-in, no contract change, no saved measurement from this machine."""
    from demo import anypoint, apimanager

    monkeypatch.setattr(anypoint, "REVOCATION_FILE", tmp_path / "anypoint-revocation.json")
    monkeypatch.delenv("ANYPOINT_USERNAME", raising=False)
    monkeypatch.delenv("ANYPOINT_PASSWORD", raising=False)

    def refuse(*args, **kwargs):
        raise AssertionError("a test tried to change a contract in the real Anypoint org")

    monkeypatch.setattr(apimanager, "set_agent_contract", refuse)
    monkeypatch.setattr(apimanager, "wait_for_gateway", refuse)
