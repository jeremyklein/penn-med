"""The hosted demo runs behind a proxy that terminates TLS. Form posts must still pass the CSRF origin check."""

from config.settings import proxy_settings


def test_laptop_has_no_proxy_settings():
    assert proxy_settings({}) == {"CSRF_TRUSTED_ORIGINS": []}


def test_hosted_trusts_the_proxy_scheme_and_its_origin():
    found = proxy_settings({"DJANGO_BEHIND_PROXY": "1", "DJANGO_CSRF_TRUSTED_ORIGINS": "https://demo.example.com, https://other.example.com"})
    assert found["SECURE_PROXY_SSL_HEADER"] == ("HTTP_X_FORWARDED_PROTO", "https")
    assert found["CSRF_TRUSTED_ORIGINS"] == ["https://demo.example.com", "https://other.example.com"]


def test_origin_alone_does_not_trust_forwarded_headers():
    assert "SECURE_PROXY_SSL_HEADER" not in proxy_settings({"DJANGO_CSRF_TRUSTED_ORIGINS": "https://demo.example.com"})
