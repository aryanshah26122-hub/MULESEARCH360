# Production ingress security

This configuration is prepared but has not been deployed or tested on Vercel or Render. Do not enable traffic until the real provider path, origin gate, TLS, cookies, CSRF, no-store behavior and rate limits have been verified in an approved protected preview.

## Render backend

The backend enforces the origin-secret gate whenever Render's documented `RENDER=true` is present, including Render previews, or whenever `MULETRACE_ENV=production` is set on another host. Set the following **in addition to** the database, TLS, session, authentication and build settings in [render_supabase_security.md](render_supabase_security.md):

| Variable | Value |
| --- | --- |
| `MULETRACE_ENV` | `production` (explicitly selects the production behavior on non-Render hosts too). |
| `MULETRACE_ORIGIN_SECRET` | A freshly generated, cryptographically random 32-byte value encoded as exactly 64 lowercase hexadecimal characters, stored as a secret. It must match the Vercel secret for the same environment. |

Do not reuse the session secret, check the value into source control, log it, send it in chat, put it in a URL or expose it to browser code. A missing or invalid secret, or disabled authentication, returns a generic 503, including for the health check. Render requests are protected even if `MULETRACE_ENV` is accidentally omitted; other hosts must set `MULETRACE_ENV=production`.

Configure Render's health-check path as `GET /api/auth/me`. A request without the origin header receives only `{"status":"ok"}`; it does not parse cookies or expose the user or role. This is public liveness, not a database or model readiness check. Requests with the valid proxy header retain the existing `/api/auth/me` session response. All other direct requests without the correct header are denied before session handling. The backend and proxy set private/no-store cache headers; verify their behavior on the actual CDN and on generated errors.

## Vercel frontend and proxy

Use `frontend/` as the Vercel project root, `npm ci` as the install command, `npm run build` as the build command and `dist` as the output directory. [frontend/vercel.json](../frontend/vercel.json) routes `/api/*` server-side to the Render backend, sets `x-muletrace-origin` with a Vercel request-header transform, and sets no-store response headers. The transform uses `set` to replace a client-provided header. It does not reference the secret from Vite/browser JavaScript.

Configure these in the Vercel project for the intended environment:

| Variable | Value |
| --- | --- |
| `MULETRACE_BACKEND_ORIGIN` | The approved Render HTTPS origin only, for example `https://backend.example.com`, without a trailing slash, path, query, or credentials. This is server-side routing configuration, not a client-controlled value. |
| `MULETRACE_ORIGIN_SECRET` | The same 64-character lowercase hex secret as the corresponding Render environment; configure it as a Vercel Secret, without a `VITE_` prefix. Use a different value for preview environments. |

The checked-in configuration disables automatic Vercel deployments from `muletrace-deployment`; remove or change that branch guard only after deployment approval. Render pushes also use a skip-deploy commit marker. Restrict who can edit `MULETRACE_BACKEND_ORIGIN`: redirecting it to an untrusted server would send that server the origin secret and API traffic. Vercel's request-header transform and dynamic-origin syntax follow its [routing documentation](https://vercel.com/docs/routing/rewrites), but the deployed behavior—including header replacement, query strings, cookies, CSRF headers, status codes and error caching—must be verified in a protected preview. Do not publish or configure secrets merely to run these local tests.

Rotation currently supports one origin secret at a time. Plan a controlled maintenance window, update Render and Vercel using their secret managers, deploy the corresponding versions only after approval, verify the protected preview, and restore the previous coordinated values if verification fails. Do not publish either value or rely on a partial rotation.

## Rate limiting and remaining risk

The current database-backed failed-login lockout is per username, not a distributed per-IP rate limiter. It can be abused to lock out a known username, and it does not limit requests spread across many usernames. The origin gate also does not stop traffic that reaches the public liveness path. Configure distributed edge rate limits and DDoS controls before enabling public traffic, including a stricter rule for `POST /api/auth/login` and a separate broad rule for `/api/`; retain the database lockout. Start with rules in log-only mode, inspect traffic, then choose thresholds and a 429 action appropriate to shared IPs and legitimate usage. Use the edge's observed client IP, not arbitrary client-supplied forwarding headers. Protect direct Render liveness with provider/network controls as compatible with its health checks. Review plan limits and charges before enabling paid features. Vercel's WAF counters are regional and are not a globally exact per-IP limit. No rate-limit rule was created or applied here. [Vercel WAF rate limiting](https://vercel.com/docs/vercel-firewall/vercel-waf/rate-limiting)

The previously documented LightGBM and Pillow vulnerabilities remain unresolved; see [postgres_deployment_readiness.md](postgres_deployment_readiness.md). Do not load untrusted models or add untrusted image-processing paths. Review the earlier Supabase exposure and credential rotation with the project owner as described in [render_supabase_security.md](render_supabase_security.md).
