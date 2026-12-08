"""Verify the owner of Biblio's OAuth consent with Firebase Authentication."""

from dataclasses import dataclass
import os
import re

import httpx
from starlette.responses import Response


AUTH_HELPERS = {"handler", "handler.js", "iframe", "iframe.js", "experiments.js"}
MAX_FORM_BYTES = 16_384


@dataclass(frozen=True)
class FirebaseIdentity:
    project_id: str
    api_key: str
    email: str

    @classmethod
    def from_env(cls):
        project = os.environ.get("BIBLIO_FIREBASE_PROJECT_ID", "")
        key = os.environ.get("BIBLIO_FIREBASE_API_KEY", "")
        email = os.environ.get("BIBLIO_OWNER_EMAIL", "").strip().casefold()
        if not (project or key or email):
            return None
        if (
            not re.fullmatch(r"[a-z][a-z0-9-]{4,28}[a-z0-9]", project)
            or not re.fullmatch(r"AIza[A-Za-z0-9_-]{35}", key)
            or not re.fullmatch(r"[^@\s]+@[^@\s]+", email)
        ):
            raise ValueError("Configure the Firebase project ID, Web API key and verified owner email together.")
        return cls(project, key, email)

    @property
    def domain(self):
        return f"{self.project_id}.firebaseapp.com"

    async def auth_helper(self, request):
        """Serve the Firebase helpers on Biblio's origin for browser storage isolation."""
        asset = request.path_params["asset"]
        if asset not in AUTH_HELPERS or (request.method == "POST" and asset != "handler"):
            return Response(status_code=404)
        body = bytearray()
        async for part in request.stream():
            if len(body) + len(part) > MAX_FORM_BYTES:
                return Response(status_code=413)
            body.extend(part)
        query = request.url.query
        url = f"https://{self.domain}/__/auth/{asset}"
        if query:
            url += f"?{query}"
        headers = {}
        if "content-type" in request.headers and request.method == "POST":
            headers["Content-Type"] = request.headers["content-type"]
        try:
            async with httpx.AsyncClient(timeout=8) as client:
                response = await client.request(request.method, url, content=bytes(body), headers=headers)
        except httpx.RequestError:
            return Response(status_code=503)
        if response.is_redirect:
            return Response(status_code=502)
        return Response(
            response.content, status_code=response.status_code,
            headers={
                "Content-Type": response.headers.get("content-type", "application/octet-stream"),
                "Cache-Control": "no-store",
                "Referrer-Policy": "no-referrer",
                "X-Content-Type-Options": "nosniff",
            },
        )

    async def verify_owner(self, id_token: str) -> str | None:
        if not id_token:
            return None
        async with httpx.AsyncClient(timeout=8) as client:
            result = await client.post(
                "https://identitytoolkit.googleapis.com/v1/accounts:lookup",
                params={"key": self.api_key},
                json={"idToken": id_token},
            )
        if result.status_code in {400, 401, 403}:
            return None
        result.raise_for_status()
        users = result.json().get("users", [])
        if len(users) != 1:
            return None
        user = users[0]
        subject = user.get("localId")
        providers = user.get("providerUserInfo", [])
        if (
            subject and not user.get("disabled")
            and user.get("emailVerified") is True
            and (user.get("email") or "").casefold() == self.email
            and any(p.get("providerId") == "google.com" for p in providers)
        ):
            return f"firebase:{subject}"
        return None
