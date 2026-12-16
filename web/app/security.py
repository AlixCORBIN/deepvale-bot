"""En-têtes de sécurité, contrôle de l'hôte et protection CSRF.

- Hôte : seuls les noms de WEB_ALLOWED_HOSTS sont servis (protection contre le DNS rebinding).
- Écritures (POST, PUT, DELETE) : jeton CSRF dans l'en-tête X-CSRF-Token (lu par la page via
  GET /api/session, illisible depuis un autre site), Origin identique à l'hôte si présent,
  Sec-Fetch-Site différent de « cross-site », corps JSON uniquement (pas de formulaire simple).
- CSP stricte : aucun script ni style en ligne, aucune ressource externe.
"""
import hmac
import os
import secrets
from urllib.parse import urlsplit

from fastapi.responses import JSONResponse

CSRF_TOKEN = os.environ.get("WEB_CSRF_TOKEN") or secrets.token_urlsafe(32)
ALLOWED_HOSTS = {h.strip().lower() for h in os.environ.get("WEB_ALLOWED_HOSTS", "localhost,127.0.0.1").split(",")
                 if h.strip()}
UNSAFE = {"POST", "PUT", "PATCH", "DELETE"}

HEADERS = {
    "Content-Security-Policy": "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' blob:; "
                               "font-src 'self'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; "
                               "form-action 'none'; object-src 'none'",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "X-Frame-Options": "DENY",
    "Cross-Origin-Opener-Policy": "same-origin",
    "Cross-Origin-Resource-Policy": "same-origin",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
}


def host_ok(host: str) -> bool:
    host = (host or "").lower()
    return host in ALLOWED_HOSTS or host.rsplit(":", 1)[0] in ALLOWED_HOSTS


def write_allowed(method, headers) -> str | None:
    """Raison du refus d'une écriture, ou None si elle est acceptée."""
    if method not in UNSAFE:
        return None
    if not hmac.compare_digest(headers.get("x-csrf-token", ""), CSRF_TOKEN):
        return "Jeton CSRF absent ou invalide. Recharger la page."
    if headers.get("sec-fetch-site") == "cross-site":
        return "Requête d'un autre site refusée."
    origin = headers.get("origin")
    if origin and urlsplit(origin).netloc.lower() != (headers.get("host") or "").lower():
        return "Origine refusée."
    if not (headers.get("content-type") or "").startswith("application/json"):
        return "Corps JSON attendu."
    return None


def install(app):
    @app.middleware("http")
    async def guard(request, call_next):
        if not host_ok(request.headers.get("host", "")):
            return JSONResponse({"error": "Hôte non autorisé."}, status_code=421)
        reason = write_allowed(request.method, request.headers)
        if reason:
            return JSONResponse({"error": reason}, status_code=403)
        resp = await call_next(request)
        for k, v in HEADERS.items():
            resp.headers.setdefault(k, v)
        return resp
