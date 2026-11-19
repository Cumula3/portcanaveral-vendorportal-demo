# Port Canaveral PVMS preview

Three prototype screens behind one username and password, for Canaveral Port Authority
to click through before signing.

| Entry point | Screen | Source mockup |
|---|---|---|
| `/new-application` | New Vendor Application | `pvms-new-application.html` |
| `/vendor-portal` | Vendor Portal | `pvms-vendor-portal.html` |
| `/netsuite` | PVMS inside NetSuite | `pvms-netsuite_1.html` |
| `/` | Landing page linking all three | hand written |
| `/healthz` | Liveness, also behind the credential | |

Short aliases also resolve, so a pasted or half remembered URL still lands:
`/apply`, `/application`, `/new`, `/portal`, `/vendor`, `/pvms`, and any of the
`.html` forms.

## Signing in

The site shows its own sign-in form. A browser that suppresses the native Basic Auth
prompt (managed Chrome or Edge, some corporate proxies) still gets in, and a wrong
password is reported on the page instead of a silent re-prompt. A good sign-in sets a
12 hour `pvms_session` cookie, HttpOnly and Secure behind Render, derived from the
password, so rotating `PVMS_PASSWORD` signs every browser out. Spaces around a pasted
user name or password are ignored. `/logout` clears the cookie.

Tools can still send HTTP Basic Auth, so `curl -u user:password` keeps working.
Every refusal is logged with its cause (no credential sent, form submitted with no
match, cookie present with no match) and never with a value.

## Why a web service and not a Render Static Site

Render Static Sites cannot do HTTP Basic Auth, and this preview has to be private.
`server.py` is a standard library HTTP server that serves the same static files with
one credential in front. No dependencies, no database, no state.

## Run locally

```bash
PVMS_USER=portcanaveral PVMS_PASSWORD=<password> python3 server.py
open http://localhost:8000
```

The service refuses to start without both variables, and refuses a password under
eight characters, so an unprotected deploy is not possible by accident.

## Rebuild the pages

`static/` is generated. The three mockups have no links between them, so `build.py`
copies each one and injects a small fixed switcher before `</body>` giving the
reviewer Overview plus the other two screens on every page. It uses a `pvmsnav__`
class prefix and sets no styles on any existing element, so it cannot disturb the
mockup's own layout.

```bash
python3 build.py            # rebuild from ~/Downloads
python3 build.py --check    # assert the switcher is present in all three
```

Re-running is safe. An existing switcher is stripped before the new one goes in, so
the output is stable no matter how many times it runs. When a mockup is updated,
drop the new file in `~/Downloads` under the same name and rebuild.

`static/index.html` is the landing page. It is hand written and is not regenerated.

## Live

https://portcanaveral-vendorportal-demo.onrender.com

Render service `portcanaveral-vendorportal-demo`, Oakmorelabs workspace, Ohio,
starter plan, one instance. Every route including `/healthz` is behind the
credential, so the service has no health check path and Render marks it live on the
port binding. A path based health check on a single instance was producing
intermittent `x-render-routing: no-server` 404s at the edge; removing it stopped them.

The repository is public so Render can fetch it without the GitHub App. No
credentials are in it: `PVMS_USER` and `PVMS_PASSWORD` exist only as Render service
environment variables.

Auto deploy does not fire from a public repo without the GitHub App webhook. Deploy a
change with:

```bash
curl -sS -X POST "https://api.render.com/v1/services/srv-dbrks5l9fdbs738i4dug/deploys" \
  -H "Authorization: Bearer $RENDER_API_KEY" -H "Content-Type: application/json" \
  -d '{"clearCache":"do_not_clear"}'
```

## Deploy

The blueprint is `render.yaml`. Push this directory to a Git repository, point a new
Render Blueprint at it, and set `PVMS_USER` and `PVMS_PASSWORD` when prompted. They
are `sync: false`, so they are never committed.

## Tests

```bash
python3 test_site.py
```

Starts the server on a spare port and checks every route: 401 without credentials,
401 with the wrong password, 200 with the right ones, all three pages served with
their switcher, aliases redirected, health check open, and no path traversal.

---

Prepared for Canaveral Port Authority by Cumula 3 Group, LLC. The screens are fully
clickable and the data is illustrative sample data, not live Port records.
