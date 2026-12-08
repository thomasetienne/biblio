"""Private Biblio OAuth backed by the MCP SDK and a durable grant store."""

from contextlib import closing, contextmanager
from hashlib import sha256
from hmac import compare_digest
import json
import logging
from pathlib import Path
import re
from secrets import token_urlsafe
import sqlite3
from time import time
from urllib.parse import parse_qs, urlsplit

import httpx

from mcp.server.auth.provider import (
    AccessToken, AuthorizationCode, AuthorizationParams, AuthorizeError,
    RefreshToken, RegistrationError, TokenError, construct_redirect_uri,
)
from mcp.server.auth.settings import AuthSettings, ClientRegistrationOptions, RevocationOptions
from mcp.shared.auth import OAuthClientInformationFull, OAuthToken
from starlette.responses import JSONResponse, RedirectResponse, Response

from .consent import HEADERS, consent_page


SCOPE = "biblio:use"
ACCESS_AGE = 3600
REFRESH_AGE = 30 * 86400
CHALLENGE_AGE = 600
CODE_AGE = 120
CALLBACK = re.compile(r"/connector/oauth/[A-Za-z0-9_-]+|/connector_platform_oauth_redirect")
LOG = logging.getLogger("uvicorn.error")


class OAuthResource:
    """Validate the optional token request resource before the SDK handles the grant."""

    def __init__(self, app, resource):
        self.app = app
        self.resource = resource

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["method"] != "POST" or scope["path"] != "/token":
            await self.app(scope, receive, send)
            return

        body = bytearray()
        while True:
            message = await receive()
            if message["type"] == "http.disconnect":
                return
            part = message.get("body", b"")
            if len(body) + len(part) > 4096:
                await Response(status_code=413)(scope, receive, send)
                return
            body.extend(part)
            if not message.get("more_body"):
                break

        try:
            fields = parse_qs(body.decode(), max_num_fields=16, keep_blank_values=True)
        except ValueError:
            await JSONResponse({"error": "invalid_request"}, status_code=400)(scope, receive, send)
            return
        if fields.get("resource", [self.resource]) != [self.resource]:
            await JSONResponse({"error": "invalid_target"}, status_code=400)(scope, receive, send)
            return

        async def replay():
            nonlocal body
            if body is None:
                return await receive()
            message = {"type": "http.request", "body": bytes(body), "more_body": False}
            body = None
            return message

        await self.app(scope, replay, send)


class Grants:
    def __init__(self, path: Path):
        path.touch(mode=0o600, exist_ok=True)
        self.path = path
        with self.transaction() as db:
            db.execute("""
                CREATE TABLE IF NOT EXISTS oauth_grants (
                    kind TEXT NOT NULL, digest TEXT NOT NULL, data TEXT NOT NULL,
                    expires INTEGER NOT NULL, PRIMARY KEY (kind, digest)
                )
            """)

    @contextmanager
    def transaction(self):
        with closing(sqlite3.connect(self.path, timeout=5)) as db, db:
            yield db

    def save(self, kind, key, data, expires, *, limit=500):
        with self.transaction() as db:
            db.execute("DELETE FROM oauth_grants WHERE expires <= ?", (int(time()),))
            count, = db.execute("SELECT COUNT(*) FROM oauth_grants WHERE kind = ?", (kind,)).fetchone()
            if count >= limit:
                return False
            db.execute("INSERT INTO oauth_grants VALUES (?, ?, ?, ?)", (
                kind, sha256(key.encode()).hexdigest(), json.dumps(data), expires,
            ))
        return True

    def find(self, kind, key, *, consume=False):
        statement = ("DELETE FROM oauth_grants WHERE kind = ? AND digest = ? AND expires > ? RETURNING data"
                     if consume else
                     "SELECT data FROM oauth_grants WHERE kind = ? AND digest = ? AND expires > ?")
        with self.transaction() as db:
            row = db.execute(statement, (kind, sha256(key.encode()).hexdigest(), int(time()))).fetchone()
        return json.loads(row[0]) if row else None


class BiblioOAuth:
    def __init__(self, origin: str, path: Path, login_secret: str, desktop_token: str, *,
                 firebase=None, retry_url="https://chatgpt.com/plugins"):
        self.origin = origin.rstrip("/")
        self.resource = f"{self.origin}/mcp"
        self.grants = Grants(path)
        self.login_secret = login_secret.encode()
        self.desktop_token = desktop_token.encode()
        self.firebase = firebase
        self.retry_url = retry_url
        self.settings = AuthSettings(
            issuer_url=self.origin,
            resource_server_url=self.resource,
            validate_token_resource=True,
            required_scopes=[SCOPE],
            client_registration_options=ClientRegistrationOptions(
                enabled=True, valid_scopes=[SCOPE], default_scopes=[SCOPE],
            ),
            revocation_options=RevocationOptions(enabled=True),
        )

    async def get_client(self, client_id):
        record = self.grants.find("client", client_id)
        return OAuthClientInformationFull.model_validate(record) if record else None

    async def register_client(self, client_info):
        for uri in client_info.redirect_uris or []:
            parts = urlsplit(str(uri))
            if (parts.scheme != "https" or parts.netloc != "chatgpt.com" or parts.query or parts.fragment
                    or not CALLBACK.fullmatch(parts.path)):
                raise RegistrationError("invalid_redirect_uri", "Use a ChatGPT OAuth callback.")
        if not client_info.redirect_uris or not self.grants.save(
            "client", client_info.client_id, client_info.model_dump(mode="json"), int(time()) + 365 * 86400,
        ):
            raise RegistrationError("invalid_client_metadata", "Client registration could not be saved.")

    async def authorize(self, client, params):
        if params.resource not in {None, self.resource}:
            raise AuthorizeError("invalid_target", "This server only issues tokens for Biblio.")
        approval = token_urlsafe(32)
        saved = self.grants.save("approval", approval, {
            "client_id": client.client_id, "params": params.model_dump(mode="json"),
        }, int(time()) + CHALLENGE_AGE, limit=30)
        if not saved:
            raise AuthorizeError("temporarily_unavailable", "Too many pending authorizations.")
        return f"{self.origin}/oauth/approve/{approval}"

    def consent(self, status):
        return consent_page(status, firebase=self.firebase, retry_url=self.retry_url)

    def unavailable_consent(self, key):
        return self.consent(409 if self.grants.find("completed", key) is not None else 404)

    async def approve(self, request):
        key = request.path_params["approval"]
        if not self.grants.find("approval", key):
            return self.unavailable_consent(key)
        if request.method == "GET":
            return self.consent(200)
        body = bytearray()
        limit = 8192 if self.firebase is not None else 1024
        async for part in request.stream():
            if len(body) + len(part) > limit:
                return Response(status_code=413, headers=HEADERS)
            body.extend(part)
        try:
            fields = parse_qs(body.decode(), max_num_fields=4)
        except ValueError:
            return Response(status_code=400, headers=HEADERS)
        cancelled = fields.get("decision") == ["cancel"]
        subject = "owner"
        if not cancelled:
            if self.firebase is not None:
                try:
                    subject = await self.firebase.verify_owner(fields.get("firebase_id_token", [""])[0])
                except (httpx.HTTPError, ValueError):
                    return self.consent(503)
            elif not compare_digest(fields.get("secret", [""])[0].encode(), self.login_secret):
                subject = None
            if subject is None:
                return self.consent(403)
        approved = self.grants.find("approval", key, consume=True)
        if not approved:
            return self.unavailable_consent(key)
        params = AuthorizationParams.model_validate(approved["params"])
        if cancelled:
            return RedirectResponse(
                construct_redirect_uri(str(params.redirect_uri), error="access_denied", state=params.state),
                status_code=303, headers=HEADERS,
            )
        code = token_urlsafe(32)
        grant = AuthorizationCode(
            code=code, scopes=params.scopes or [SCOPE], expires_at=int(time()) + CODE_AGE,
            client_id=approved["client_id"], code_challenge=params.code_challenge,
            redirect_uri=params.redirect_uri, redirect_uri_provided_explicitly=params.redirect_uri_provided_explicitly,
            resource=self.resource, subject=subject,
        )
        if not self.grants.save("code", code, grant.model_dump(mode="json", exclude={"code"}), int(grant.expires_at)):
            return Response(status_code=503, headers=HEADERS)
        self.grants.save("completed", key, {}, int(time()) + CHALLENGE_AGE)
        LOG.info("Biblio OAuth consent accepted")
        return RedirectResponse(
            construct_redirect_uri(str(params.redirect_uri), code=code, state=params.state),
            status_code=303, headers=HEADERS,
        )

    async def load_authorization_code(self, client, authorization_code):
        stored = self.grants.find("code", authorization_code)
        return AuthorizationCode(code=authorization_code, **stored) if stored and stored["client_id"] == client.client_id else None

    async def exchange_authorization_code(self, client, authorization_code):
        if not self.grants.find("code", authorization_code.code, consume=True):
            raise TokenError("invalid_grant", "Authorization code was already used or expired.")
        LOG.info("Biblio OAuth authorization code exchanged")
        return self.issue(client.client_id, authorization_code.scopes, authorization_code.subject)

    async def load_refresh_token(self, client, refresh_token):
        stored = self.grants.find("refresh", refresh_token)
        return RefreshToken(token=refresh_token, **stored) if stored and stored["client_id"] == client.client_id else None

    async def exchange_refresh_token(self, client, refresh_token, scopes):
        if not self.grants.find("refresh", refresh_token.token, consume=True):
            raise TokenError("invalid_grant", "Refresh token was already used or expired.")
        return self.issue(client.client_id, scopes, refresh_token.subject)

    async def load_access_token(self, token):
        if compare_digest(token.encode(), self.desktop_token):
            return AccessToken(token=token, client_id="biblio-desktop", scopes=[SCOPE], resource=self.resource, subject="owner")
        stored = self.grants.find("access", token)
        return AccessToken(token=token, **stored) if stored else None

    async def revoke_token(self, token):
        self.grants.find("refresh" if isinstance(token, RefreshToken) else "access", token.token, consume=True)

    def issue(self, client_id, scopes, subject):
        tokens = {"access": token_urlsafe(32), "refresh": token_urlsafe(32)}
        for kind, lifetime in (("access", ACCESS_AGE), ("refresh", REFRESH_AGE)):
            expires = int(time()) + lifetime
            if not self.grants.save(kind, tokens[kind], {
                "client_id": client_id, "scopes": scopes, "resource": self.resource,
                "subject": subject, "expires_at": expires,
            }, expires):
                raise TokenError("invalid_grant", "Token storage limit reached.")
        return OAuthToken(
            access_token=tokens["access"], refresh_token=tokens["refresh"], expires_in=ACCESS_AGE,
            scope=" ".join(scopes),
        )
