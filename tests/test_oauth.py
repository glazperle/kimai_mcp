"""Tests for the embedded OAuth 2.1 authorization server (streamable HTTP server).

All tests run against the Starlette ASGI app in-process (no real network
server); Kimai API calls are mocked out.
"""

import asyncio
import base64
import contextlib
import hashlib
import secrets
import time
from urllib.parse import parse_qs, urlparse

import pytest
from starlette.testclient import TestClient

from kimai_mcp.streamable_http_server import StreamableHTTPMCPServer, UserMCPSession
from kimai_mcp.user_config import UserConfig, UsersConfig

PUBLIC_URL = "http://localhost:8000"
REDIRECT_URI = "http://localhost:9876/callback"

USER_SLUG = "x7Kp2mQ9wL4rT6vN"
AUTH_SECRET = "super-secret-oauth-login-secret"
NO_OAUTH_SLUG = "noOauthUserSlug16"

INIT_PAYLOAD = {
    "jsonrpc": "2.0",
    "id": 1,
    "method": "initialize",
    "params": {
        "protocolVersion": "2025-03-26",
        "capabilities": {},
        "clientInfo": {"name": "pytest", "version": "1.0"},
    },
}
MCP_HEADERS = {"Accept": "application/json, text/event-stream"}


class FakeVersion:
    version = "2.40.0"
    version_id = 24000


class FakeKimaiClient:
    """Stand-in for KimaiClient - no network access."""

    def __init__(self, **kwargs):
        self.kwargs = kwargs
        self.closed = False

    async def get_version(self):
        return FakeVersion()

    async def close(self):
        self.closed = True


@pytest.fixture
def users_config() -> UsersConfig:
    return UsersConfig(
        users={
            USER_SLUG: UserConfig(
                kimai_url="https://kimai.example.com",
                kimai_token="token-1",
                auth_secret=AUTH_SECRET,
            ),
            NO_OAUTH_SLUG: UserConfig(
                kimai_url="https://kimai.example.com",
                kimai_token="token-2",
            ),
        }
    )


@pytest.fixture
def make_client(users_config, monkeypatch):
    """Factory creating a TestClient (lifespan running) for a server instance."""
    monkeypatch.setattr(
        "kimai_mcp.streamable_http_server.KimaiClient", FakeKimaiClient
    )
    stack = contextlib.ExitStack()

    def _make(**server_kwargs) -> TestClient:
        server = StreamableHTTPMCPServer(
            users_config=server_kwargs.pop("users_config", users_config),
            rate_limit_rpm=server_kwargs.pop("rate_limit_rpm", 0),
            public_url=server_kwargs.pop("public_url", PUBLIC_URL),
            **server_kwargs,
        )
        return stack.enter_context(TestClient(server.create_app(), base_url=PUBLIC_URL))

    yield _make
    stack.close()


def pkce_pair() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(48)
    challenge = (
        base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest())
        .decode()
        .rstrip("=")
    )
    return verifier, challenge


def register_client(http: TestClient) -> dict:
    resp = http.post(
        "/register",
        json={
            "client_name": "Test Client",
            "redirect_uris": [REDIRECT_URI],
            "token_endpoint_auth_method": "none",
            "grant_types": ["authorization_code", "refresh_token"],
            "response_types": ["code"],
        },
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


def start_authorization(http: TestClient, client_id: str, challenge: str, state: str = "st4te") -> str:
    """GET /authorize and return the login transaction id."""
    resp = http.get(
        "/authorize",
        params={
            "client_id": client_id,
            "response_type": "code",
            "redirect_uri": REDIRECT_URI,
            "code_challenge": challenge,
            "code_challenge_method": "S256",
            "state": state,
        },
        follow_redirects=False,
    )
    assert resp.status_code == 302, resp.text
    location = resp.headers["location"]
    assert location.startswith(f"{PUBLIC_URL}/oauth/login?txn=")
    return parse_qs(urlparse(location).query)["txn"][0]


def login_and_get_code(http: TestClient, txn: str, state: str = "st4te") -> str:
    """POST the login form and return the authorization code."""
    resp = http.post(
        "/oauth/login",
        data={"txn": txn, "username": USER_SLUG, "secret": AUTH_SECRET},
        follow_redirects=False,
    )
    assert resp.status_code == 302, resp.text
    location = resp.headers["location"]
    assert location.startswith(REDIRECT_URI)
    query = parse_qs(urlparse(location).query)
    assert query["state"][0] == state
    return query["code"][0]


def obtain_tokens(http: TestClient) -> dict:
    """Run the complete PKCE authorization code flow and return the token response."""
    client_info = register_client(http)
    verifier, challenge = pkce_pair()
    txn = start_authorization(http, client_info["client_id"], challenge)
    code = login_and_get_code(http, txn)

    resp = http.post(
        "/token",
        data={
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": REDIRECT_URI,
            "client_id": client_info["client_id"],
            "code_verifier": verifier,
        },
    )
    assert resp.status_code == 200, resp.text
    tokens = resp.json()
    tokens["_client_id"] = client_info["client_id"]
    return tokens


# ---------------------------------------------------------------------------
# Metadata
# ---------------------------------------------------------------------------


def test_authorization_server_metadata(make_client):
    http = make_client()
    resp = http.get("/.well-known/oauth-authorization-server")
    assert resp.status_code == 200
    data = resp.json()
    assert data["issuer"].rstrip("/") == PUBLIC_URL
    assert data["authorization_endpoint"] == f"{PUBLIC_URL}/authorize"
    assert data["token_endpoint"] == f"{PUBLIC_URL}/token"
    assert data["registration_endpoint"] == f"{PUBLIC_URL}/register"
    assert data["code_challenge_methods_supported"] == ["S256"]
    assert "authorization_code" in data["grant_types_supported"]


def test_protected_resource_metadata(make_client):
    http = make_client()
    resp = http.get("/.well-known/oauth-protected-resource/mcp")
    assert resp.status_code == 200
    data = resp.json()
    assert data["resource"].rstrip("/") == f"{PUBLIC_URL}/mcp"
    assert data["authorization_servers"][0].rstrip("/") == PUBLIC_URL


# ---------------------------------------------------------------------------
# Dynamic client registration
# ---------------------------------------------------------------------------


def test_dynamic_client_registration(make_client):
    http = make_client()
    client_info = register_client(http)
    assert client_info["client_id"]
    assert client_info["redirect_uris"] == [REDIRECT_URI]
    assert client_info["token_endpoint_auth_method"] == "none"


# ---------------------------------------------------------------------------
# Authorization code flow with PKCE
# ---------------------------------------------------------------------------


def test_full_pkce_flow_end_to_end(make_client):
    http = make_client()
    tokens = obtain_tokens(http)
    assert tokens["access_token"]
    assert tokens["refresh_token"]
    assert tokens["token_type"].lower() == "bearer"
    assert tokens["expires_in"] == 3600


def test_login_page_renders_form(make_client):
    http = make_client()
    client_info = register_client(http)
    _, challenge = pkce_pair()
    txn = start_authorization(http, client_info["client_id"], challenge)

    resp = http.get(f"/oauth/login?txn={txn}")
    assert resp.status_code == 200
    assert "<form" in resp.text
    assert 'name="username"' in resp.text
    assert 'name="secret"' in resp.text


def test_login_with_wrong_secret_is_rejected(make_client):
    http = make_client()
    client_info = register_client(http)
    _, challenge = pkce_pair()
    txn = start_authorization(http, client_info["client_id"], challenge)

    resp = http.post(
        "/oauth/login",
        data={"txn": txn, "username": USER_SLUG, "secret": "wrong-secret"},
        follow_redirects=False,
    )
    assert resp.status_code == 401
    assert "Invalid user slug or auth secret" in resp.text
    # No redirect with an authorization code was issued
    assert "location" not in resp.headers


def test_login_with_unknown_user_is_rejected(make_client):
    http = make_client()
    client_info = register_client(http)
    _, challenge = pkce_pair()
    txn = start_authorization(http, client_info["client_id"], challenge)

    resp = http.post(
        "/oauth/login",
        data={"txn": txn, "username": "doesNotExist12345", "secret": "whatever"},
        follow_redirects=False,
    )
    assert resp.status_code == 401


def test_login_user_without_auth_secret_is_rejected_without_disclosure(make_client):
    # A user that exists but has no auth_secret must get the SAME generic
    # rejection as an unknown slug, so the response cannot be used to enumerate
    # valid slugs (which are the credential for the legacy /mcp/{slug} endpoint).
    http = make_client()
    client_info = register_client(http)
    _, challenge = pkce_pair()
    txn = start_authorization(http, client_info["client_id"], challenge)

    resp = http.post(
        "/oauth/login",
        data={"txn": txn, "username": NO_OAUTH_SLUG, "secret": "anything"},
        follow_redirects=False,
    )
    assert resp.status_code == 401
    assert "no auth_secret" not in resp.text
    assert NO_OAUTH_SLUG not in resp.text


def test_token_exchange_with_wrong_code_verifier_fails(make_client):
    http = make_client()
    client_info = register_client(http)
    _, challenge = pkce_pair()
    txn = start_authorization(http, client_info["client_id"], challenge)
    code = login_and_get_code(http, txn)

    resp = http.post(
        "/token",
        data={
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": REDIRECT_URI,
            "client_id": client_info["client_id"],
            "code_verifier": "completely-wrong-verifier-aaaaaaaaaaaaaaaaaaaa",
        },
    )
    assert resp.status_code == 400
    assert resp.json()["error"] == "invalid_grant"


def test_refresh_token_flow_rotates_tokens(make_client):
    http = make_client()
    tokens = obtain_tokens(http)

    resp = http.post(
        "/token",
        data={
            "grant_type": "refresh_token",
            "refresh_token": tokens["refresh_token"],
            "client_id": tokens["_client_id"],
        },
    )
    assert resp.status_code == 200, resp.text
    new_tokens = resp.json()
    assert new_tokens["access_token"] != tokens["access_token"]
    assert new_tokens["refresh_token"] != tokens["refresh_token"]

    # Old refresh token is no longer usable (rotation)
    resp = http.post(
        "/token",
        data={
            "grant_type": "refresh_token",
            "refresh_token": tokens["refresh_token"],
            "client_id": tokens["_client_id"],
        },
    )
    assert resp.status_code == 400
    assert resp.json()["error"] == "invalid_grant"

    # New access token works against /mcp
    resp = http.post(
        "/mcp",
        json=INIT_PAYLOAD,
        headers={**MCP_HEADERS, "Authorization": f"Bearer {new_tokens['access_token']}"},
    )
    assert resp.status_code == 200, resp.text


# ---------------------------------------------------------------------------
# Protected /mcp endpoint
# ---------------------------------------------------------------------------


def test_mcp_without_token_returns_401(make_client):
    http = make_client()
    resp = http.post("/mcp", json=INIT_PAYLOAD, headers=MCP_HEADERS)
    assert resp.status_code == 401
    assert "www-authenticate" in {k.lower() for k in resp.headers}


def test_mcp_with_invalid_token_returns_401(make_client):
    http = make_client()
    resp = http.post(
        "/mcp",
        json=INIT_PAYLOAD,
        headers={**MCP_HEADERS, "Authorization": "Bearer not-a-real-token"},
    )
    assert resp.status_code == 401


def test_mcp_with_valid_token_reaches_user_session(make_client):
    http = make_client()
    tokens = obtain_tokens(http)
    resp = http.post(
        "/mcp",
        json=INIT_PAYLOAD,
        headers={**MCP_HEADERS, "Authorization": f"Bearer {tokens['access_token']}"},
    )
    assert resp.status_code == 200, resp.text
    # The streamable HTTP transport assigns a session on initialize
    assert "mcp-session-id" in {k.lower() for k in resp.headers}


def test_session_initialized_on_demand(users_config, monkeypatch):
    """A configured user whose startup init failed is (re)initialized on demand.

    The request has to be driven all the way through the new session, not just
    inspected: a session manager whose ``run()`` was never entered looks fully
    initialized (``session_manager is not None``) but answers every request with
    "Task group is not initialized", and because it is cached the slug then
    stays broken until restart - worse than the 403/503 loop this heals.
    """
    monkeypatch.setattr(
        "kimai_mcp.streamable_http_server.KimaiClient", FakeKimaiClient
    )
    server = StreamableHTTPMCPServer(
        users_config=users_config, public_url=PUBLIC_URL, rate_limit_rpm=0
    )

    original_initialize = UserMCPSession.initialize
    failed_once: set[str] = set()

    async def flaky_initialize(self):
        """Fail the first init for USER_SLUG, as a Kimai outage at boot would."""
        if self.user_slug == USER_SLUG and self.user_slug not in failed_once:
            failed_once.add(self.user_slug)
            raise RuntimeError("Kimai unreachable at boot")
        await original_initialize(self)

    monkeypatch.setattr(UserMCPSession, "initialize", flaky_initialize)

    with TestClient(server.create_app(), base_url=PUBLIC_URL) as http:
        # Startup dropped the user, so only the other slug has a session.
        assert USER_SLUG not in server.user_sessions

        # The OAuth endpoint is the one that re-initializes on demand.
        tokens = obtain_tokens(http)
        auth = {**MCP_HEADERS, "Authorization": f"Bearer {tokens['access_token']}"}

        resp = http.post("/mcp", json=INIT_PAYLOAD, headers=auth)
        assert resp.status_code == 200, resp.text
        assert "mcp-session-id" in {k.lower() for k in resp.headers}

        session = server.user_sessions[USER_SLUG]
        assert session.session_manager is not None

        # The healed session keeps working on later requests.
        again = http.post("/mcp", json=INIT_PAYLOAD, headers=auth)
        assert again.status_code == 200, again.text
        assert server.user_sessions[USER_SLUG] is session


# ---------------------------------------------------------------------------
# Legacy slug routes
# ---------------------------------------------------------------------------


def test_legacy_slug_route_still_works(make_client):
    http = make_client()
    resp = http.post(f"/mcp/{USER_SLUG}", json=INIT_PAYLOAD, headers=MCP_HEADERS)
    assert resp.status_code == 200, resp.text


def test_legacy_unknown_slug_returns_404(make_client):
    http = make_client()
    resp = http.post("/mcp/unknownSlug123456", json=INIT_PAYLOAD, headers=MCP_HEADERS)
    assert resp.status_code == 404


def test_legacy_slugs_can_be_disabled(make_client):
    http = make_client(disable_legacy_slugs=True)
    resp = http.post(f"/mcp/{USER_SLUG}", json=INIT_PAYLOAD, headers=MCP_HEADERS)
    assert resp.status_code == 404
    # OAuth endpoint still answers (401 without a token)
    resp = http.post("/mcp", json=INIT_PAYLOAD, headers=MCP_HEADERS)
    assert resp.status_code == 401


# ---------------------------------------------------------------------------
# OAuth client persistence (state file)
# ---------------------------------------------------------------------------


def test_client_registration_is_persisted_to_state_file(make_client, tmp_path):
    state_file = tmp_path / "oauth_clients.json"
    http = make_client(oauth_state_file=str(state_file))
    client_info = register_client(http)

    assert state_file.exists()
    # A new provider instance loads the persisted client
    from kimai_mcp.oauth import KimaiOAuthProvider
    from kimai_mcp.user_config import UsersConfig

    provider = KimaiOAuthProvider(
        users_config=UsersConfig(users={}), public_url=PUBLIC_URL, state_file=state_file
    )
    assert client_info["client_id"] in provider._clients


# ---------------------------------------------------------------------------
# Provider-level: refresh token resource/audience binding & client binding
# ---------------------------------------------------------------------------


def _make_provider(users_config, **kwargs):
    from kimai_mcp.oauth import KimaiOAuthProvider

    return KimaiOAuthProvider(
        users_config=users_config, public_url=PUBLIC_URL, **kwargs
    )


def _register_full_client(provider, client_id="client-A"):
    """Register a client directly on the provider and return it."""
    from mcp.shared.auth import OAuthClientInformationFull

    client = OAuthClientInformationFull(
        client_id=client_id,
        redirect_uris=[REDIRECT_URI],
        token_endpoint_auth_method="none",
        grant_types=["authorization_code", "refresh_token"],
        response_types=["code"],
    )
    asyncio.run(provider.register_client(client))
    return client


def test_refresh_preserves_resource_binding(users_config):
    """After a refresh, the new access token keeps the original resource (RFC 8707)."""
    provider = _make_provider(users_config)
    client = _register_full_client(provider)
    resource = f"{PUBLIC_URL}/mcp"

    # Issue an initial token pair carrying a resource binding.
    initial = provider._issue_token_pair(
        client_id=client.client_id,
        scopes=["mcp"],
        subject=USER_SLUG,
        resource=resource,
    )
    first_access = provider._access_tokens[initial.access_token]
    assert first_access.resource == resource
    # The side mapping carries the resource for the refresh token.
    assert provider._refresh_token_resource[initial.refresh_token] == resource

    # First refresh.
    refresh_tok = provider._refresh_tokens[initial.refresh_token]
    refreshed = asyncio.run(
        provider.exchange_refresh_token(client, refresh_tok, ["mcp"])
    )
    new_access = provider._access_tokens[refreshed.access_token]
    assert new_access.resource == resource, "resource binding lost on first refresh"

    # Second refresh: binding must still be preserved (the original bug surfaced
    # only after the first rotation dropped the resource).
    refresh_tok2 = provider._refresh_tokens[refreshed.refresh_token]
    refreshed2 = asyncio.run(
        provider.exchange_refresh_token(client, refresh_tok2, ["mcp"])
    )
    new_access2 = provider._access_tokens[refreshed2.access_token]
    assert new_access2.resource == resource, "resource binding lost on second refresh"


def test_refresh_with_foreign_client_is_rejected(users_config):
    """A refresh token issued to client A must not be redeemable by client B."""
    from mcp.server.auth.provider import TokenError
    from mcp.shared.auth import OAuthClientInformationFull

    provider = _make_provider(users_config)
    client_a = _register_full_client(provider, client_id="client-A")

    issued = provider._issue_token_pair(
        client_id=client_a.client_id,
        scopes=["mcp"],
        subject=USER_SLUG,
        resource=None,
    )
    refresh_tok = provider._refresh_tokens[issued.refresh_token]

    # A different (attacker) client attempts to use the refresh token.
    client_b = OAuthClientInformationFull(
        client_id="client-B",
        redirect_uris=[REDIRECT_URI],
        token_endpoint_auth_method="none",
    )

    with pytest.raises(TokenError) as exc_info:
        asyncio.run(provider.exchange_refresh_token(client_b, refresh_tok, ["mcp"]))
    assert exc_info.value.error == "invalid_grant"

    # The original refresh token must remain valid for its real client.
    assert issued.refresh_token in provider._refresh_tokens
    refreshed = asyncio.run(
        provider.exchange_refresh_token(client_a, refresh_tok, ["mcp"])
    )
    assert refreshed.access_token


# ---------------------------------------------------------------------------
# Provider-level: client store cleanup (idle TTL)
# ---------------------------------------------------------------------------


def test_cleanup_removes_idle_client_but_keeps_active_one(users_config):
    from kimai_mcp.oauth import CLIENT_TTL_SECONDS

    provider = _make_provider(users_config)
    _register_full_client(provider, client_id="stale-client")
    _register_full_client(provider, client_id="fresh-client")

    now = time.time()
    # Simulate the stale client not being seen for longer than the TTL, while
    # the fresh client was just used. No real sleeping involved.
    provider._client_last_seen["stale-client"] = now - CLIENT_TTL_SECONDS - 100
    provider._client_last_seen["fresh-client"] = now

    removed = provider.cleanup_expired()

    assert removed >= 1
    assert "stale-client" not in provider._clients
    assert "stale-client" not in provider._client_last_seen
    assert "fresh-client" in provider._clients
    assert "fresh-client" in provider._client_last_seen


def test_cleanup_persists_client_store_after_pruning(users_config, tmp_path):
    from kimai_mcp.oauth import CLIENT_TTL_SECONDS

    state_file = tmp_path / "oauth_clients.json"
    provider = _make_provider(users_config, state_file=state_file)
    _register_full_client(provider, client_id="stale-client")
    _register_full_client(provider, client_id="fresh-client")

    provider._client_last_seen["stale-client"] = time.time() - CLIENT_TTL_SECONDS - 100

    provider.cleanup_expired()

    # The persisted state file must no longer contain the pruned client.
    fresh = _make_provider(users_config, state_file=state_file)
    assert "stale-client" not in fresh._clients
    assert "fresh-client" in fresh._clients


def test_get_client_renews_last_seen(users_config):
    from kimai_mcp.oauth import CLIENT_TTL_SECONDS

    provider = _make_provider(users_config)
    _register_full_client(provider, client_id="some-client")

    # Make it look idle, then touch it via get_client -> last-seen renewed.
    provider._client_last_seen["some-client"] = time.time() - CLIENT_TTL_SECONDS - 100
    found = asyncio.run(provider.get_client("some-client"))
    assert found is not None

    removed = provider.cleanup_expired()
    assert "some-client" in provider._clients
    assert removed == 0


def test_cleanup_removes_client_with_expired_secret(users_config):
    provider = _make_provider(users_config)
    client = _register_full_client(provider, client_id="secret-client")
    # Secret already expired in the past; last-seen is recent.
    client.client_secret_expires_at = int(time.time()) - 10
    provider._client_last_seen["secret-client"] = time.time()

    provider.cleanup_expired()
    assert "secret-client" not in provider._clients


# ---------------------------------------------------------------------------
# OIDC federated login backend (integration)
# ---------------------------------------------------------------------------

from kimai_mcp.oidc import OIDCConfig, OIDCLoginState

OIDC_EMAIL = "alice@firma.de"


def _make_fake_oidc(email: str):
    """Build a network-free fake OIDCClient that resolves to ``email``."""

    class _FakeOIDC:
        def __init__(self, config):
            self.config = config

        def make_login_state(self, txn):
            return OIDCLoginState(txn=txn, nonce="fixed-nonce", code_verifier="oidc-verifier"), "oidc-challenge"

        async def build_authorization_url(self, *, state, nonce, code_challenge, redirect_uri):
            return f"https://idp.test/authorize?state={state}&nonce={nonce}&code_challenge={code_challenge}"

        async def exchange_code(self, *, code, code_verifier, redirect_uri):
            return {"id_token": "fake-id-token", "access_token": "fake"}

        async def validate_id_token(self, id_token, *, expected_nonce):
            return {"email": email, "nonce": expected_nonce}

        def extract_identity(self, claims):
            return claims.get("email")

        async def aclose(self):
            pass

    return _FakeOIDC


@pytest.fixture
def oidc_users_config() -> UsersConfig:
    return UsersConfig(
        users={
            USER_SLUG: UserConfig(
                kimai_url="https://kimai.example.com",
                kimai_token="token-1",
                oidc_identity=OIDC_EMAIL,
            )
        }
    )


def _oidc_authorize(http: TestClient, client_id: str, challenge: str, state: str = "st4te") -> str:
    """GET /authorize on an OIDC-backed server; return the state sent to the IdP."""
    resp = http.get(
        "/authorize",
        params={
            "client_id": client_id,
            "response_type": "code",
            "redirect_uri": REDIRECT_URI,
            "code_challenge": challenge,
            "code_challenge_method": "S256",
            "state": state,
        },
        follow_redirects=False,
    )
    assert resp.status_code == 302, resp.text
    location = resp.headers["location"]
    assert location.startswith("https://idp.test/authorize"), location
    return parse_qs(urlparse(location).query)["state"][0]


def test_oidc_full_flow_end_to_end(make_client, oidc_users_config, monkeypatch):
    monkeypatch.setattr("kimai_mcp.oauth.OIDCClient", _make_fake_oidc(OIDC_EMAIL))
    http = make_client(
        users_config=oidc_users_config,
        oidc_config=OIDCConfig(issuer="https://idp.test", client_id="cid"),
    )
    client_info = register_client(http)
    verifier, challenge = pkce_pair()
    oidc_state = _oidc_authorize(http, client_info["client_id"], challenge)

    resp = http.get(
        "/oauth/oidc/callback",
        params={"code": "idp-code", "state": oidc_state},
        follow_redirects=False,
    )
    assert resp.status_code == 302, resp.text
    location = resp.headers["location"]
    assert location.startswith(REDIRECT_URI)
    query = parse_qs(urlparse(location).query)
    assert query["state"][0] == "st4te"
    code = query["code"][0]

    resp = http.post(
        "/token",
        data={
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": REDIRECT_URI,
            "client_id": client_info["client_id"],
            "code_verifier": verifier,
        },
    )
    assert resp.status_code == 200, resp.text
    access_token = resp.json()["access_token"]

    # The opaque-token path is unchanged: an OIDC-authenticated user reaches /mcp.
    resp = http.post(
        "/mcp",
        json=INIT_PAYLOAD,
        headers={**MCP_HEADERS, "Authorization": f"Bearer {access_token}"},
    )
    assert resp.status_code == 200, resp.text
    assert "mcp-session-id" in {k.lower() for k in resp.headers}


def test_oidc_local_login_form_not_mounted(make_client, oidc_users_config, monkeypatch):
    monkeypatch.setattr("kimai_mcp.oauth.OIDCClient", _make_fake_oidc(OIDC_EMAIL))
    http = make_client(
        users_config=oidc_users_config,
        oidc_config=OIDCConfig(issuer="https://idp.test", client_id="cid"),
    )
    # In OIDC mode the slug+secret form is not exposed.
    resp = http.get("/oauth/login?txn=whatever", follow_redirects=False)
    assert resp.status_code == 404


def test_oidc_callback_unmatched_identity_is_forbidden(make_client, oidc_users_config, monkeypatch):
    monkeypatch.setattr("kimai_mcp.oauth.OIDCClient", _make_fake_oidc("stranger@elsewhere.de"))
    http = make_client(
        users_config=oidc_users_config,
        oidc_config=OIDCConfig(issuer="https://idp.test", client_id="cid"),
    )
    client_info = register_client(http)
    _, challenge = pkce_pair()
    oidc_state = _oidc_authorize(http, client_info["client_id"], challenge)

    resp = http.get(
        "/oauth/oidc/callback",
        params={"code": "idp-code", "state": oidc_state},
        follow_redirects=False,
    )
    assert resp.status_code == 403, resp.text
    assert "location" not in resp.headers


def test_oidc_callback_invalid_state_rejected(make_client, oidc_users_config, monkeypatch):
    monkeypatch.setattr("kimai_mcp.oauth.OIDCClient", _make_fake_oidc(OIDC_EMAIL))
    http = make_client(
        users_config=oidc_users_config,
        oidc_config=OIDCConfig(issuer="https://idp.test", client_id="cid"),
    )
    resp = http.get(
        "/oauth/oidc/callback",
        params={"code": "idp-code", "state": "never-issued-state"},
        follow_redirects=False,
    )
    assert resp.status_code == 400, resp.text


def test_oidc_callback_provider_error_rejected(make_client, oidc_users_config, monkeypatch):
    monkeypatch.setattr("kimai_mcp.oauth.OIDCClient", _make_fake_oidc(OIDC_EMAIL))
    http = make_client(
        users_config=oidc_users_config,
        oidc_config=OIDCConfig(issuer="https://idp.test", client_id="cid"),
    )
    resp = http.get(
        "/oauth/oidc/callback",
        params={"error": "access_denied", "error_description": "user cancelled"},
        follow_redirects=False,
    )
    assert resp.status_code == 400, resp.text


# ---------------------------------------------------------------------------
# Automatic provisioning (OIDC backend + --auto-provision)
# ---------------------------------------------------------------------------

import json

from kimai_mcp.client import KimaiAPIError
from kimai_mcp.models import AccessTokenCreated, Plugin, User
from kimai_mcp.provisioning import ProvisioningConfig

NEWCOMER_EMAIL = "bob.brown@example.com"


def _kimai_user(user_id: int, username: str, email: str | None = None) -> User:
    return User(id=user_id, username=username, email=email, enabled=True)


def _make_provisioning_kimai(kimai_users, *, mint_error=None, probe_user=None):
    """A network-free KimaiClient standing in for both admin client and probe.

    The returned class exposes ``.calls``: every create_api_token() it saw.
    """
    calls: list[dict] = []

    class _FakeKimai:
        def __init__(self, base_url, api_token, **kwargs):
            self.base_url = base_url
            self.api_token = api_token

        async def get_users(self, **kwargs):
            return kimai_users

        async def get_version(self):
            return FakeVersion()

        async def get_plugins(self):
            return [Plugin(name="ApiTokenBundle", version="1.0.0")]

        async def create_api_token(self, user_id: int, name: str, replace_existing: bool = True):
            calls.append({"user_id": user_id, "name": name})
            if mint_error is not None:
                raise mint_error
            return AccessTokenCreated(id=len(calls), name=name, token=f"minted-{user_id}")

        async def get_current_user(self):
            # Only the probe client is built from a minted token; the admin
            # client asks the same question during the startup check.
            if not self.api_token.startswith("minted-"):
                return kimai_users[0]
            if probe_user is not None:
                return probe_user
            uid = int(self.api_token.rsplit("-", 1)[-1])
            return next(u for u in kimai_users if u.id == uid)

        async def close(self):
            pass

    _FakeKimai.calls = calls
    return _FakeKimai


def _provisioning_client(make_client, monkeypatch, fake_kimai, *, users_config=None, **kwargs):
    monkeypatch.setattr("kimai_mcp.oauth.OIDCClient", _make_fake_oidc(NEWCOMER_EMAIL))
    monkeypatch.setattr("kimai_mcp.provisioning.KimaiClient", fake_kimai)
    return make_client(
        users_config=users_config if users_config is not None else UsersConfig(),
        oidc_config=OIDCConfig(issuer="https://idp.test", client_id="cid"),
        provisioning_config=ProvisioningConfig(
            kimai_url="https://kimai.example.com", admin_token="admin-token", **kwargs
        ),
    )


def _oidc_callback(http: TestClient, oidc_state: str):
    return http.get(
        "/oauth/oidc/callback",
        params={"code": "idp-code", "state": oidc_state},
        follow_redirects=False,
    )


def _sign_in(http: TestClient, client_id: str):
    _, challenge = pkce_pair()
    return _oidc_callback(http, _oidc_authorize(http, client_id, challenge))


def test_provisioning_onboards_an_unknown_identity_end_to_end(make_client, monkeypatch):
    """The whole point: an identity nobody configured signs in and reaches /mcp."""
    fake = _make_provisioning_kimai([_kimai_user(7, "bob.brown", email=NEWCOMER_EMAIL)])
    http = _provisioning_client(make_client, monkeypatch, fake)

    client_info = register_client(http)
    verifier, challenge = pkce_pair()
    oidc_state = _oidc_authorize(http, client_info["client_id"], challenge)

    resp = _oidc_callback(http, oidc_state)
    assert resp.status_code == 302, resp.text
    code = parse_qs(urlparse(resp.headers["location"]).query)["code"][0]

    resp = http.post(
        "/token",
        data={
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": REDIRECT_URI,
            "client_id": client_info["client_id"],
            "code_verifier": verifier,
        },
    )
    assert resp.status_code == 200, resp.text
    access_token = resp.json()["access_token"]

    # The runtime slug has to be picked up by the on-demand session path.
    resp = http.post(
        "/mcp",
        json=INIT_PAYLOAD,
        headers={**MCP_HEADERS, "Authorization": f"Bearer {access_token}"},
    )
    assert resp.status_code == 200, resp.text
    assert fake.calls == [{"user_id": 7, "name": "Kimai MCP (auto)"}]


def test_provisioning_without_a_matching_kimai_user_stays_forbidden(make_client, monkeypatch):
    fake = _make_provisioning_kimai([_kimai_user(1, "someone.else", email="else@example.com")])
    users_config = UsersConfig()
    http = _provisioning_client(make_client, monkeypatch, fake, users_config=users_config)

    resp = _sign_in(http, register_client(http)["client_id"])

    assert resp.status_code == 403, resp.text
    assert users_config.users == {}


def test_provisioning_refuses_an_ambiguous_match(make_client, monkeypatch):
    fake = _make_provisioning_kimai(
        [
            _kimai_user(1, "bob.a", email=NEWCOMER_EMAIL),
            _kimai_user(2, "bob.b", email=NEWCOMER_EMAIL),
        ]
    )
    users_config = UsersConfig()
    http = _provisioning_client(make_client, monkeypatch, fake, users_config=users_config)

    resp = _sign_in(http, register_client(http)["client_id"])

    assert resp.status_code == 403, resp.text
    assert fake.calls == []
    assert users_config.users == {}


def test_provisioning_without_the_plugin_stays_forbidden(make_client, monkeypatch):
    fake = _make_provisioning_kimai(
        [_kimai_user(7, "bob.brown", email=NEWCOMER_EMAIL)],
        mint_error=KimaiAPIError("Not Found", 404),
    )
    users_config = UsersConfig()
    http = _provisioning_client(make_client, monkeypatch, fake, users_config=users_config)

    resp = _sign_in(http, register_client(http)["client_id"])

    assert resp.status_code == 403, resp.text
    assert users_config.users == {}


def test_provisioning_discards_a_token_that_belongs_to_someone_else(make_client, monkeypatch):
    """The security invariant, asserted end-to-end and not only as a unit test."""
    fake = _make_provisioning_kimai(
        [_kimai_user(7, "bob.brown", email=NEWCOMER_EMAIL)],
        probe_user=_kimai_user(99, "someone.else"),
    )
    users_config = UsersConfig()
    http = _provisioning_client(make_client, monkeypatch, fake, users_config=users_config)

    resp = _sign_in(http, register_client(http)["client_id"])

    assert resp.status_code == 403, resp.text
    assert users_config.users == {}


def test_a_configured_identity_is_never_provisioned(make_client, monkeypatch, oidc_users_config):
    """Hand-written configuration wins; Kimai admin is not contacted at all."""
    oidc_users_config.users[USER_SLUG].oidc_identity = NEWCOMER_EMAIL
    fake = _make_provisioning_kimai([_kimai_user(7, "bob.brown", email=NEWCOMER_EMAIL)])
    http = _provisioning_client(make_client, monkeypatch, fake, users_config=oidc_users_config)

    resp = _sign_in(http, register_client(http)["client_id"])

    assert resp.status_code == 302, resp.text
    assert fake.calls == []


def test_second_sign_in_reuses_the_slug_and_mints_once(make_client, monkeypatch):
    fake = _make_provisioning_kimai([_kimai_user(7, "bob.brown", email=NEWCOMER_EMAIL)])
    users_config = UsersConfig()
    http = _provisioning_client(make_client, monkeypatch, fake, users_config=users_config)

    client_id = register_client(http)["client_id"]
    for _ in range(2):
        assert _sign_in(http, client_id).status_code == 302

    assert len(fake.calls) == 1
    assert len(users_config.users) == 1


def test_provisioning_writes_nothing_without_a_store(make_client, monkeypatch, tmp_path):
    """In-memory mode provisions the user but leaves no file behind.

    The tmp_path assertion alone proved nothing: no store_path is passed here,
    so the server never knew that directory and it was empty either way. What
    makes the test bite is asserting that provisioning *did* happen (so the
    absence of a file is a choice, not a failed sign-in) and that the store the
    sibling test exercises really is absent.
    """
    users_config = UsersConfig()
    fake = _make_provisioning_kimai([_kimai_user(7, "bob.brown", email=NEWCOMER_EMAIL)])
    http = _provisioning_client(make_client, monkeypatch, fake, users_config=users_config)

    assert _sign_in(http, register_client(http)["client_id"]).status_code == 302

    # The user exists, in memory only.
    assert len(users_config.users) == 1
    match = users_config.get_user_by_oidc_identity(NEWCOMER_EMAIL)
    assert match is not None
    assert match[1].kimai_token == "minted-7"
    assert list(tmp_path.iterdir()) == []


def test_provisioning_persists_to_the_store_when_configured(make_client, monkeypatch, tmp_path):
    store = tmp_path / "provisioned.json"
    fake = _make_provisioning_kimai([_kimai_user(7, "bob.brown", email=NEWCOMER_EMAIL)])
    http = _provisioning_client(make_client, monkeypatch, fake, store_path=str(store))

    assert _sign_in(http, register_client(http)["client_id"]).status_code == 302

    persisted = json.loads(store.read_text(encoding="utf-8"))
    assert persisted[NEWCOMER_EMAIL]["kimai_token"] == "minted-7"


def test_server_boots_without_any_configured_user_when_provisioning_is_on(
    make_client, monkeypatch
):
    """A "sign in and nothing else" deployment has no users until someone does."""
    fake = _make_provisioning_kimai([_kimai_user(7, "bob.brown", email=NEWCOMER_EMAIL)])
    http = _provisioning_client(make_client, monkeypatch, fake)
    # Reaching the metadata endpoint at all means the lifespan came up.
    assert http.get("/.well-known/oauth-authorization-server").status_code == 200
