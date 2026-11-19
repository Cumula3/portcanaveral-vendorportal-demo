#!/usr/bin/env python3
"""Port Canaveral PVMS demo site.

Serves the three prototype pages behind one HTTP Basic Auth credential. Standard
library only, so there is nothing to install and nothing to keep patched.

Render's Static Site product cannot do Basic Auth, which is why this is a small web
service instead. It still serves nothing but static files.

Routes
    /                     landing page, the three entry points
    /netsuite             Preferred Vendor Management System, NetSuite view
    /new-application      New Vendor Application
    /vendor-portal        Vendor Portal
    /healthz              liveness, also behind the credential

Credentials come from PVMS_USER and PVMS_PASSWORD. The service refuses to start
without them, so an unprotected deploy is not possible by accident.

Sign in works two ways. A browser gets a sign-in form (POST /login) that sets a
session cookie, so it does not depend on the native Basic Auth prompt, which some
managed browsers suppress. Tools such as curl can still send the credential as HTTP
Basic Auth. Leading and trailing spaces around a pasted user name or password are
ignored. A failed sign-in says so on the page instead of re-prompting silently.

    PVMS_USER=... PVMS_PASSWORD=... python3 server.py
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import logging
import os
import sys
import urllib.parse
from http.cookies import SimpleCookie
from datetime import datetime, timezone
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

STATIC = Path(__file__).resolve().parent / "static"

# route -> file in static/
ROUTES = {
    "/": "index.html",
    "/netsuite": "netsuite.html",
    "/new-application": "new-application.html",
    "/vendor-portal": "vendor-portal.html",
}
# Tolerate the shapes people actually type or paste.
ALIASES = {
    "/index.html": "/",
    "/home": "/",
    "/netsuite.html": "/netsuite",
    "/pvms": "/netsuite",
    "/pvms-netsuite": "/netsuite",
    "/new-application.html": "/new-application",
    "/application": "/new-application",
    "/apply": "/new-application",
    "/new": "/new-application",
    "/vendor-portal.html": "/vendor-portal",
    "/portal": "/vendor-portal",
    "/vendor": "/vendor-portal",
}

USER = os.environ.get("PVMS_USER", "").strip()
PASSWORD = os.environ.get("PVMS_PASSWORD", "").strip()
COOKIE = "pvms_session"
SESSION_HOURS = 12

log = logging.getLogger("pvms")


def _credentials_match(user: str, password: str) -> bool:
    """Constant time match of a submitted pair against the configured one.

    Both sides are stripped: a credential pasted from an email often carries a
    trailing space or newline, and that is not a reason to lock a reviewer out.
    """
    u = hmac.compare_digest(user.strip().encode(), USER.encode())
    p = hmac.compare_digest(password.strip().encode(), PASSWORD.encode())
    return u and p


def _session_token() -> str:
    # Derived from the password, so rotating PVMS_PASSWORD signs every browser out
    # and no second secret has to exist on Render.
    return hmac.new(PASSWORD.encode(), b"pvms-session-v1", hashlib.sha256).hexdigest()


def _login_page(message: str = "", next_path: str = "/") -> bytes:
    note = (f'<p style="color:#b3261e;margin:0 0 1rem">{message}</p>' if message else "")
    nxt = urllib.parse.quote(next_path, safe="/")
    return (
        "<!doctype html><meta charset=utf-8>"
        "<meta name=viewport content=\"width=device-width,initial-scale=1\">"
        "<title>Sign in</title>"
        "<body style=\"font:16px/1.6 system-ui;padding:3rem 1.5rem;color:#0d1f30;"
        "max-width:26rem;margin:0 auto\">"
        "<h1 style=\"font-size:1.25rem;margin:0 0 .25rem\">Port Canaveral PVMS</h1>"
        "<p style=\"margin:0 0 1.5rem;color:#4a5968\">This preview is private. "
        "Sign in to continue.</p>"
        f"{note}"
        f"<form method=post action=\"/login?next={nxt}\" autocomplete=off>"
        "<label style=\"display:block;margin:0 0 1rem\">User name"
        "<input name=user required autocapitalize=none autocorrect=off spellcheck=false "
        "style=\"display:block;width:100%;box-sizing:border-box;margin-top:.25rem;"
        "padding:.6rem .7rem;font:inherit;border:1px solid #9aa7b4;border-radius:4px\">"
        "</label>"
        "<label style=\"display:block;margin:0 0 1.25rem\">Password"
        "<input name=password type=password required "
        "style=\"display:block;width:100%;box-sizing:border-box;margin-top:.25rem;"
        "padding:.6rem .7rem;font:inherit;border:1px solid #9aa7b4;border-radius:4px\">"
        "</label>"
        "<button style=\"font:inherit;font-weight:600;padding:.6rem 1.4rem;"
        "background:#0d1f30;color:#fff;border:0;border-radius:4px;cursor:pointer\">"
        "Sign in</button></form></body>"
    ).encode()


class Handler(BaseHTTPRequestHandler):
    server_version = "pvms"
    sys_version = ""
    protocol_version = "HTTP/1.1"

    # ------------------------------------------------------------------ helpers
    def _send(self, status, body: bytes, ctype="text/html; charset=utf-8", extra=None):
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "SAMEORIGIN")
        self.send_header("Referrer-Policy", "no-referrer")
        # A demo that is being clicked through should never serve a stale page.
        self.send_header("Cache-Control", "no-store")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _authorised(self) -> str:
        """Return which credential admitted the request, or "" for none.

        The name is logged on a refusal (never a value) so a reviewer's failed attempt
        can be told apart from a bare page load or a stale cookie.
        """
        auth = self.headers.get("Authorization", "")
        if auth.startswith("Basic "):
            try:
                user, _, password = base64.b64decode(auth[6:].strip()).decode("utf-8").partition(":")
            except Exception:
                user = password = ""
            if _credentials_match(user, password):
                return "basic"
            self._refused = "basic header present, no match"
        jar = SimpleCookie()
        try:
            jar.load(self.headers.get("Cookie", ""))
        except Exception:
            jar = SimpleCookie()
        if COOKIE in jar:
            if hmac.compare_digest(jar[COOKIE].value, _session_token()):
                return "cookie"
            self._refused = "cookie present, no match"
        return ""

    _refused = "no credential sent"

    def _secure(self) -> bool:
        return self.headers.get("X-Forwarded-Proto", "").lower() == "https"

    def _challenge(self, next_path: str = "/", message: str = ""):
        log.info("refused %s %s: %s", self.command, self.path.split("?", 1)[0], self._refused)
        self._send(HTTPStatus.UNAUTHORIZED, _login_page(message, next_path))

    def _safe_next(self) -> str:
        query = urllib.parse.urlparse(self.path).query
        nxt = urllib.parse.parse_qs(query).get("next", ["/"])[0]
        # Only a path on this site. Never an absolute or scheme relative URL.
        if not nxt.startswith("/") or nxt.startswith("//") or "\\" in nxt:
            return "/"
        return nxt

    def do_POST(self):
        path = self.path.split("?", 1)[0]
        if path != "/login":
            self._send(HTTPStatus.NOT_FOUND, b"not found", "text/plain; charset=utf-8")
            return
        length = int(self.headers.get("Content-Length") or 0)
        if length > 4096:
            self._send(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, b"too large", "text/plain; charset=utf-8")
            return
        form = urllib.parse.parse_qs(self.rfile.read(length).decode("utf-8", "replace"))
        user = form.get("user", [""])[0]
        password = form.get("password", [""])[0]
        nxt = self._safe_next()
        if not _credentials_match(user, password):
            self._refused = "form submitted, no match"
            self._challenge(nxt, "The user name or password did not match. Check for a "
                                 "missing character and try again.")
            return
        cookie = (f"{COOKIE}={_session_token()}; Path=/; HttpOnly; SameSite=Lax; "
                  f"Max-Age={SESSION_HOURS * 3600}" + ("; Secure" if self._secure() else ""))
        log.info("signed in by form")
        self._send(HTTPStatus.SEE_OTHER, b"", "text/plain; charset=utf-8",
                   extra={"Location": nxt, "Set-Cookie": cookie})

    # ------------------------------------------------------------------ verbs
    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        path = self.path.split("?", 1)[0].split("#", 1)[0]
        if len(path) > 1 and path.endswith("/"):
            path = path.rstrip("/") or "/"

        # Every route is behind the credential, /healthz included. Nothing about this
        # preview is public. Render therefore has no health check path and marks the
        # service live on the port binding instead, which is also less churn than a
        # path check on a single instance.
        if path == "/logout":
            self._send(HTTPStatus.SEE_OTHER, b"", "text/plain; charset=utf-8",
                       extra={"Location": "/",
                              "Set-Cookie": f"{COOKIE}=; Path=/; Max-Age=0; HttpOnly; SameSite=Lax"})
            return

        if not self._authorised():
            self._challenge(next_path=path if path in ROUTES or path.lower() in ALIASES else "/")
            return

        if path == "/login":
            # Already signed in and landed on the form by a stale link.
            self._send(HTTPStatus.SEE_OTHER, b"", "text/plain; charset=utf-8",
                       extra={"Location": "/"})
            return

        if path == "/healthz":
            self._send(HTTPStatus.OK, b"ok", "text/plain; charset=utf-8")
            return

        path = ALIASES.get(path.lower(), path)
        name = ROUTES.get(path)
        if name is None:
            body = (b"<!doctype html><meta charset=utf-8><title>Not found</title>"
                    b"<body style=\"font:16px/1.6 system-ui;padding:3rem;color:#0d1f30\">"
                    b"<h1 style=\"font-size:1.25rem\">Page not found</h1>"
                    b"<p><a href=\"/\" style=\"color:#1a5fa8\">Back to the three entry "
                    b"points</a></p></body>")
            self._send(HTTPStatus.NOT_FOUND, body)
            return

        target = (STATIC / name).resolve()
        # Belt and braces: nothing outside static/ can ever be served.
        if not str(target).startswith(str(STATIC)) or not target.is_file():
            self._send(HTTPStatus.NOT_FOUND, b"not found", "text/plain; charset=utf-8")
            return

        self._send(HTTPStatus.OK, target.read_bytes())

    def log_message(self, fmt, *args):
        log.info("%s %s", self.address_string(), fmt % args)


def preflight() -> None:
    problems = []
    if not USER or not PASSWORD:
        problems.append("PVMS_USER and PVMS_PASSWORD must both be set")
    if len(PASSWORD) < 8:
        problems.append("PVMS_PASSWORD must be at least 8 characters")
    for route, name in ROUTES.items():
        if not (STATIC / name).is_file():
            problems.append(f"missing static file for {route}: static/{name}")
    if problems:
        for p in problems:
            print(f"refusing to start: {p}", file=sys.stderr)
        raise SystemExit(1)


def main() -> None:
    logging.basicConfig(level=logging.INFO,
                        format="%(asctime)s %(levelname)s %(message)s")
    preflight()
    port = int(os.environ.get("PORT", "8000"))
    srv = ThreadingHTTPServer(("0.0.0.0", port), Handler)
    log.info("pvms up on 0.0.0.0:%d, user %s, %d entry points, started %s",
             port, USER, len(ROUTES) - 1,
             datetime.now(timezone.utc).isoformat(timespec="seconds"))
    for route in ROUTES:
        log.info("  route %s -> static/%s", route, ROUTES[route])
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        log.info("stopping")
        srv.server_close()


if __name__ == "__main__":
    main()
