import pytest

from eventor_mcp.config import Settings
from eventor_mcp.mcp_bearer_auth import bearer_token_matches, require_http_bearer_config


def test_bearer_token_matches() -> None:
    assert bearer_token_matches("my-secret-token", "Bearer my-secret-token")
    assert bearer_token_matches("my-secret-token", "bearer my-secret-token")
    assert not bearer_token_matches("expected", "Bearer wrong")
    assert not bearer_token_matches("expected", "Basic expected")
    assert not bearer_token_matches("expected", None)


def test_http_mcp_auth_empty_token_is_rejected() -> None:
    s = Settings(
        _env_file=None,
        EVENTOR_MCP_BEARER_TOKEN="",
        EVENTOR_MCP_PUBLIC_URL="",
    )
    with pytest.raises(ValueError, match="HTTP MCP requires"):
        require_http_bearer_config(s)


def test_http_mcp_auth_requires_public_url() -> None:
    s = Settings(
        _env_file=None,
        EVENTOR_MCP_BEARER_TOKEN="secret",
        EVENTOR_MCP_PUBLIC_URL="",
    )
    with pytest.raises(ValueError, match="EVENTOR_MCP_PUBLIC_URL"):
        require_http_bearer_config(s)


def test_http_mcp_auth_returns_token() -> None:
    s = Settings(
        _env_file=None,
        EVENTOR_MCP_BEARER_TOKEN="tok",
        EVENTOR_MCP_PUBLIC_URL="http://localhost:8000",
    )
    assert require_http_bearer_config(s) == "tok"


def test_insecure_http_requires_explicit_opt_in():
    s = Settings(_env_file=None, ALLOW_INSECURE_HTTP=True, EVENTOR_MCP_BEARER_TOKEN="", EVENTOR_MCP_PUBLIC_URL="")
    assert require_http_bearer_config(s) is None


@pytest.mark.parametrize("url", ["http://public.example", "https://public.example/path", "https://user:pass@public.example", "https://public.example?x=1"])
def test_rejects_unsafe_public_origin(url):
    s = Settings(_env_file=None, EVENTOR_MCP_BEARER_TOKEN="secret", EVENTOR_MCP_PUBLIC_URL=url)
    with pytest.raises(ValueError):
        require_http_bearer_config(s)


def test_insecure_http_cannot_bind_publicly():
    from eventor_mcp.cli import _validate_http_bind
    s = Settings(_env_file=None, ALLOW_INSECURE_HTTP=True)
    with pytest.raises(ValueError, match="loopback"):
        _validate_http_bind(s, "0.0.0.0")
    _validate_http_bind(s, "127.0.0.1")
