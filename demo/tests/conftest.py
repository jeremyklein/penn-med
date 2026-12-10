import pytest


@pytest.fixture(autouse=True)
def no_real_anypoint_results(monkeypatch, tmp_path):
    """Tests never read the revocation measurement saved from a real Anypoint run on this machine."""
    from demo import anypoint

    monkeypatch.setattr(anypoint, "REVOCATION_FILE", tmp_path / "anypoint-revocation.json")
