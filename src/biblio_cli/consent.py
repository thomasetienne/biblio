"""Render the Biblio OAuth consent page without scripts or third-party assets."""

from pathlib import Path
from html import escape
from string import Template

from starlette.responses import HTMLResponse


UI = Path(__file__).with_name("oauth_ui")
ASSETS = UI / "assets"
PAGE = Template((UI / "page.html").read_text(encoding="utf-8"))
APPROVE = Template((UI / "approve.html").read_text(encoding="utf-8"))
GOOGLE = Template((UI / "google.html").read_text(encoding="utf-8"))
PERMISSIONS = (UI / "permissions.html").read_text(encoding="utf-8")
HEADERS = {
    "Cache-Control": "no-store",
    "Content-Security-Policy": (
        "default-src 'none'; style-src 'self'; img-src 'self'; "
        "form-action 'self'; frame-ancestors 'none'; base-uri 'none'"
    ),
    "Referrer-Policy": "no-referrer",
}


def consent_page(status: int = 200, *, firebase=None, retry_url="https://chatgpt.com/plugins") -> HTMLResponse:
    headers = HEADERS.copy()
    permissions = ""
    if status in {404, 409}:
        completed = status == 409
        title = heading = "Autorisation déjà envoyée" if completed else "Connexion expirée"
        message = (
            "Reviens dans ton onglet ChatGPT pour vérifier la connexion."
            if completed else "Ouvre Biblio dans ChatGPT pour reprendre la connexion."
        )
        body = (
            f'<p class="intro">{message}</p>'
            f'<a class="primary retry" href="{escape(retry_url, quote=True)}">Ouvrir Biblio dans ChatGPT</a>'
        )
    else:
        title = "Connecter ChatGPT"
        heading = "Connecter ChatGPT à Biblio"
        permissions = PERMISSIONS
        if firebase is None:
            invalid = status == 403
            body = APPROVE.substitute(
                error='<p id="secret-error" class="error" role="alert">Code incorrect. Réessaie.</p>' if invalid else "",
                error_reference=" secret-error" if invalid else "",
                invalid=' aria-invalid="true"' if invalid else "",
            )
        else:
            errors = {403: "Ce compte Google n’est pas autorisé pour Biblio.",
                      503: "Google est temporairement indisponible. Réessaie."}
            body = GOOGLE.substitute(project=firebase.project_id, key=firebase.api_key,
                                     error=errors.get(status, ""))
            headers["Content-Security-Policy"] += (
                "; script-src 'self' https://www.gstatic.com https://apis.google.com"
                "; frame-src 'self'"
                "; connect-src 'self' https://identitytoolkit.googleapis.com https://securetoken.googleapis.com"
            )
    return HTMLResponse(PAGE.substitute(title=title, heading=heading, permissions=permissions, body=body),
                        status_code=status, headers=headers)
