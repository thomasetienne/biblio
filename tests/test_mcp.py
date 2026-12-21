from base64 import b64decode, urlsafe_b64encode
from hashlib import md5, sha256
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import httpx

try:
    from mcp import Client
except ModuleNotFoundError as error:
    if error.name != "mcp":
        raise
    Client = None

from biblio_cli import mcp_server
from biblio_cli.downloads import DownloadResult
from biblio_cli.mcp_bridge import read_token, validate_endpoint
from biblio_cli.remote_downloads import RemoteDownloads


@unittest.skipIf(Client is None, "Install biblio-cli[mcp] to run the MCP tests")
class MCPTests(unittest.IsolatedAsyncioTestCase):
    async def test_hosted_mode_exposes_only_search_and_returns_structured_results(self):
        record = {
            "title": "Germinal",
            "author": "Émile Zola",
            "language": "fr",
            "format": "epub",
            "size": "",
            "md5": "",
            "source_id": "gutenberg:123",
        }
        outcome = {
            "books": [record],
            "sources": [{"source": "gutenberg", "status": "ok"}],
        }
        search = self.enterContext(
            patch.object(mcp_server, "catalogue_search", return_value=outcome)
        )
        async with Client(mcp_server.create_server(None)) as session:
            tools = (await session.list_tools()).tools
            result = await session.call_tool(
                "search_books",
                {"query": "Germinal", "language": "FR", "format": "EPUB"},
            )
        self.assertEqual([tool.name for tool in tools], ["search_books"])
        self.assertTrue(tools[0].annotations.read_only_hint)
        self.assertFalse(result.is_error)
        self.assertEqual(result.structured_content, outcome)
        search.assert_called_once_with("Germinal", lang="fr", ext="epub", limit=10)

    async def test_local_download_returns_verified_checksums_and_source(self):
        directory = Path(self.enterContext(TemporaryDirectory()))
        saved = directory / "book.epub"
        download = self.enterContext(
            patch.object(
                mcp_server,
                "download_open",
                return_value=DownloadResult(
                    0, saved, "2" * 32, "3" * 64, "epub", "gutenberg:123"
                ),
            )
        )
        async with Client(mcp_server.create_server(directory)) as session:
            tools = (await session.list_tools()).tools
            result = await session.call_tool(
                "download_book", {"source_id": "gutenberg:123", "format": "EPUB"}
            )
        self.assertEqual(
            {tool.name for tool in tools}, {"search_books", "download_book"}
        )
        self.assertFalse(result.is_error)
        self.assertEqual(
            result.structured_content,
            {
                "path": str(saved),
                "md5": "2" * 32,
                "sha256": "3" * 64,
                "format": "epub",
                "source_id": "gutenberg:123",
            },
        )
        download.assert_called_once_with(
            "gutenberg:123", directory, isbn=None, ext="epub"
        )

    async def test_invalid_isbn_stops_before_contacting_the_catalogue(self):
        download = self.enterContext(patch.object(mcp_server, "download_open"))
        async with Client(mcp_server.create_server(Path.cwd())) as session:
            result = await session.call_tool(
                "download_book", {"md5": "1" * 32, "isbn": "123"}
            )
        self.assertTrue(result.is_error)
        self.assertIn("valid ISBN", result.content[0].text)
        download.assert_not_called()

    async def test_remote_download_can_be_read_via_mcp_and_the_temporary_url(self):
        token = "this-is-a-test-token-12345678"
        remote = RemoteDownloads("http://localhost")
        self.addAsyncCleanup(remote.close)
        server = mcp_server.create_server(None, remote)
        payload = b"synthetic ebook bytes"

        async def fetch(folder, *_):
            path = folder / "book.epub"
            path.write_bytes(payload)
            return path

        self.enterContext(
            patch("biblio_cli.remote_downloads.fetch_file", side_effect=fetch)
        )
        async with Client(server) as session:
            started = await session.call_tool(
                "download_book", {"source_id": "gutenberg:123"}
            )
            self.assertFalse(started.is_error)
            job_id = started.structured_content["job_id"]
            self.assertEqual(started.structured_content["status"], "pending")
            await remote.active
            finished = await session.call_tool("download_status", {"job_id": job_id})
            status = finished.structured_content
            self.assertEqual(status["status"], "ready")
            self.assertEqual(status["md5"], md5(payload).hexdigest())
            binary = await session.read_resource(status["resource_uri"])
            self.assertEqual(b64decode(binary.contents[0].blob), payload)

        app = mcp_server.create_remote_app(server, remote, token, "localhost")
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app)) as client:
            unauthorized = await client.get("http://localhost/mcp")
            self.assertEqual(unauthorized.status_code, 401)
            response = await client.get(status["url"])
            self.assertEqual(response.status_code, 200)
            self.assertIn(
                'filename="book.epub"', response.headers["content-disposition"]
            )
            self.assertEqual(response.content, payload)
            remote._expire(job_id)
            self.assertEqual((await client.get(status["url"])).status_code, 404)


class BridgeConfigurationTests(unittest.TestCase):
    @unittest.skipUnless(os.name == "posix", "requires POSIX file permissions")
    def test_reads_a_private_file_and_rejects_a_shared_one(self):
        directory = Path(self.enterContext(TemporaryDirectory()))
        token = directory / "token"
        token.write_text("test-token\n")
        token.chmod(0o600)
        self.assertEqual(read_token(token), "test-token")
        token.chmod(0o644)
        with self.assertRaisesRegex(ValueError, "readable only by you"):
            read_token(token)

    def test_requires_https_outside_loopback(self):
        validate_endpoint("https://example.test/mcp")
        validate_endpoint("http://127.0.0.1:8080/mcp")
        for endpoint in (
            "http://example.test/mcp", "https://user:token@example.test/mcp",
            "https://example.test/mcp?token=example",
        ):
            with self.subTest(endpoint=endpoint), self.assertRaises(ValueError):
                validate_endpoint(endpoint)


@unittest.skipIf(Client is None, "Install biblio-cli[mcp] to run the OAuth tests")
class OAuthTests(unittest.IsolatedAsyncioTestCase):
    async def test_firebase_verifies_the_google_owner(self):
        from biblio_cli.consent import consent_page
        from biblio_cli.firebase_identity import FirebaseIdentity

        identity = FirebaseIdentity("biblio-test", "AIza" + "a" * 35, "owner@example.test")
        page = consent_page(firebase=identity)
        self.assertIn(b"Continuer avec Google", page.body)
        self.assertNotIn(b"Code priv", page.body)
        self.assertNotIn(b"owner@example.test", page.body)
        self.assertIn("frame-src 'self'", page.headers["content-security-policy"])
        owner = {"email": "Owner@example.test", "emailVerified": True, "localId": "123",
                 "providerUserInfo": [{"providerId": "google.com"}]}

        def verify(request):
            self.assertEqual(request.url.host, "identitytoolkit.googleapis.com")
            return httpx.Response(200, json={"users": [owner]})

        def client(**kwargs):
            return httpx.AsyncClient(transport=httpx.MockTransport(verify), **kwargs)

        with patch("biblio_cli.firebase_identity.httpx", SimpleNamespace(AsyncClient=client)):
            self.assertEqual(await identity.verify_owner("signed-token"), "firebase:123")
            owner["emailVerified"] = False
            self.assertIsNone(await identity.verify_owner("unverified-account"))
            owner["emailVerified"] = True
            owner["email"] = "stranger@example.test"
            self.assertIsNone(await identity.verify_owner("different-account"))

    async def test_chatgpt_callback_pkce_and_restart(self):
        from biblio_cli.oauth import BiblioOAuth, SCOPE

        origin = "http://localhost:8080"
        db = Path(self.enterContext(TemporaryDirectory())) / "oauth.sqlite3"
        owner_code = "a" * 32
        desktop_token = "b" * 32
        remote = RemoteDownloads(origin)
        self.addAsyncCleanup(remote.close)
        oauth = BiblioOAuth(origin, db, owner_code, desktop_token)
        server = mcp_server.create_server(None, remote, oauth)
        app = mcp_server.create_remote_app(server, remote, desktop_token, "localhost", oauth)
        transport = httpx.ASGITransport(app=app)
        callback = "https://chatgpt.com/connector/oauth/biblio-test"
        verifier = "v" * 64
        challenge = urlsafe_b64encode(sha256(verifier.encode()).digest()).decode().rstrip("=")
        registration = {
            "redirect_uris": [callback], "grant_types": ["authorization_code", "refresh_token"],
            "response_types": ["code"], "token_endpoint_auth_method": "client_secret_post",
        }

        async with app.router.lifespan_context(app), httpx.AsyncClient(transport=transport, base_url=origin) as client:
            denied = await client.get("/mcp")
            self.assertEqual(denied.status_code, 401)
            self.assertIn("resource_metadata=", denied.headers["www-authenticate"])
            meta = await client.get("/.well-known/oauth-protected-resource/mcp")
            self.assertEqual(meta.json()["resource"], oauth.resource)
            rogue = await client.post("/register", json={**registration, "redirect_uris": ["https://example.test/other"]})
            self.assertEqual(rogue.status_code, 400)
            registered = await client.post("/register", json=registration)
            self.assertEqual(registered.status_code, 201, registered.text)
            client_id = registered.json()["client_id"]
            credentials = {"client_id": client_id, "client_secret": registered.json()["client_secret"]}
            start = await client.get("/authorize", params={
                "response_type": "code", "client_id": client_id, "state": "roundtrip",
                "redirect_uri": callback, "code_challenge": challenge, "code_challenge_method": "S256",
                "resource": oauth.resource,
            })
            self.assertEqual(start.status_code, 302, start.text)
            approval = start.headers["location"]
            page = await client.get(approval)
            self.assertIn("Connecter ChatGPT à Biblio", page.text)
            self.assertIn("style-src 'self'", page.headers["content-security-policy"])
            self.assertEqual(page.headers["cache-control"], "no-store")
            for asset in ("consent.css", "biblio-library.webp"):
                self.assertEqual((await client.get(f"/oauth/assets/{asset}")).status_code, 200)
            rejected = await client.post(approval, data={"secret": "incorrect"})
            self.assertEqual(rejected.status_code, 403)
            self.assertIn('aria-invalid="true"', rejected.text)
            approved = await client.post(approval, data={"secret": owner_code})
            self.assertEqual(approved.status_code, 303, approved.text)
            duplicate = await client.post(approval, data={"secret": owner_code})
            self.assertEqual(duplicate.status_code, 409)
            self.assertIn("Autorisation déjà envoyée", duplicate.text)
            params = parse_qs(urlsplit(approved.headers["location"]).query)
            self.assertEqual(params["state"], ["roundtrip"])
            exchange = dict(credentials, grant_type="authorization_code", code=params["code"][0],
                            code_verifier=verifier, redirect_uri=callback, resource=oauth.resource)
            self.assertEqual((await client.post("/token", data=dict(exchange, code_verifier="w" * 64))).status_code, 400)
            wrong_resource = await client.post("/token", data=dict(exchange, resource="https://other.example/mcp"))
            self.assertEqual(wrong_resource.json()["error"], "invalid_target")
            tokens = await client.post("/token", data=exchange)
            self.assertEqual(tokens.status_code, 200, tokens.text)
            self.assertEqual((await client.post("/token", data=exchange)).status_code, 400)
            access = tokens.json()["access_token"]
            headers = {"Authorization": f"Bearer {access}", "Accept": "application/json, text/event-stream"}
            call = await client.post("/mcp", headers=headers, json={
                "jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {},
            })
            self.assertEqual(call.status_code, 200, call.text)
            self.assertIn("search_books", {tool["name"] for tool in call.json()["result"]["tools"]})
            reopened = BiblioOAuth(origin, db, owner_code, desktop_token)
            self.assertEqual((await reopened.load_access_token(access)).scopes, [SCOPE])
            refresh = dict(credentials, grant_type="refresh_token", refresh_token=tokens.json()["refresh_token"])
            refreshed = await client.post("/token", data=refresh)
            self.assertEqual(refreshed.status_code, 200, refreshed.text)
            self.assertEqual((await client.post("/token", data=refresh)).status_code, 400)
            self.assertIsNotNone(await reopened.load_access_token(desktop_token))

            cancelled_start = await client.get("/authorize", params=start.request.url.params)
            cancelled = await client.post(cancelled_start.headers["location"], data={"decision": "cancel"})
            self.assertEqual(cancelled.status_code, 303)
            cancelled_query = parse_qs(urlsplit(cancelled.headers["location"]).query)
            self.assertEqual(cancelled_query, {"error": ["access_denied"], "state": ["roundtrip"]})
            expired = await client.get(cancelled_start.headers["location"])
            self.assertEqual(expired.status_code, 404)
            self.assertIn("Connexion expirée", expired.text)
