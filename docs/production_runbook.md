# MuleTrace 360 production candidate

Status: **not deployed and not approved for public deployment**. The candidate Dockerfile built and passed local smoke tests, but the target host and Vercel routing are unverified. The recommended candidate is a Vercel Vite frontend, a Linux container web service for FastAPI, and managed PostgreSQL. Use a same-origin `/api/*` rewrite to the backend. The backend origin must also enforce access controls; a Vercel rewrite does not make the origin private. Use an ingress proxy or provider firewall with an independently managed secret header or equivalent, plus rate limiting. The application does not currently implement that origin-secret check. Turn off shared caching of API responses and verify cookies and redirects in the chosen proxy. Do not configure a public service until the owner approves its cost and exposure.

The LightGBM and Pillow dependency security findings remain unresolved. Their scope and current mitigations are documented in [PostgreSQL deployment readiness](postgres_deployment_readiness.md); assess them before production.

## What has been measured

On a local Docker Linux amd64 Python 3.11 environment, installing every pinned requirement into an uncompiled target directory used 525,848,174 bytes. Adding the backend, config, V2 files, models, required cycle and PaySim files, API entrypoint and requirements produced 534,735,500 bytes (509.96 MiB), excluding OS libraries and platform overhead. The dynamically linked `libgomp` was another 348,056 bytes on this host. This is a locally assembled payload, not the result of `vercel build`; Vercel can include different files and bytecode. It exceeds Vercel's documented standard 500 MB Python function limit; the large-function beta may be an option subject to project eligibility and cost. [Vercel limits](https://vercel.com/docs/functions/limitations)

The separately built candidate image contained 691,149,379 bytes in `/usr/local/lib/python3.11/site-packages` and 8,561,425 bytes in `/app`, 699,710,804 bytes (667.30 MiB) together, including compiled bytecode and base-image site packages. Docker reported 1.14 GB disk usage and 265 MB content size for that image; these are image-storage measurements, not Vercel function bundle measurements. The built image passed dataset, trace, evaluation and PDF GET smoke checks as UID 65534, with its root filesystem read-only and `/tmp` writable; authentication was disabled for that loopback-only test. Container peak memory for those checks was 503,279,616 bytes (479.96 MiB). These checks do not cover a production database connection, scaling, all endpoints or the deployed ingress.

A single local run with a 2 GiB memory limit and one OpenMP thread had 12.5 seconds to liveness, then 5.61 seconds for the first dataset request and 0.04 seconds for a warm request. A second run of dataset, evaluation and trace requests had a cgroup peak of 499,613,696 bytes (476.47 MiB); evaluation took 11.26 seconds. This host mounted the checkout from Windows and had authentication disabled only for loopback smoke tests. These are not Vercel cold starts, concurrent load tests, or production capacity guarantees. Vercel documents plan-dependent duration and memory limits; routing, final bundle inclusion, subprocess behavior, cold starts and limits remain unverified there. Its default non-streaming function response limit is 4.5 MB, so exports also require checking.

## Build and trust

Review the Dockerfile and `.dockerignore` and use an approved commit from a protected repository branch. Build from an independently verified source commit and clean checkout. The CI system must obtain the following trusted manifest hash from protected configuration, not from the image or build context; change it only after independently reviewing and approving a model update:

```text
e01b35a13bf2d17bce0833fcb0f76b0d1bf0173809ad81348f61365336a7846a
```

For example, after checking out the approved commit, run:

```sh
docker build --platform linux/amd64 \
  --build-arg TRUSTED_FREEZE_SHA256=e01b35a13bf2d17bce0833fcb0f76b0d1bf0173809ad81348f61365336a7846a \
  -t muletrace-backend:reviewed .
```

The local build rejected an intentionally wrong externally supplied hash and accepted the independently checked baseline, then checked its listed artifacts and the PaySim baseline. Repeat both acceptance and rejection checks in protected CI before relying on them. This protects the model only if the checkout, Dockerfile, build process, expected hash and resulting image digest are themselves trusted. Use protected CI, restrict write access to source and registry, retain the approved immutable image digest, and deploy by that digest. The model is loaded with joblib: never accept untrusted model files. The Dockerfile does not include local user, case or audit stores. `organizer_data` is also excluded; if a separately approved dataset is needed later, mount it read-only and set `MULETRACE_ORGANIZER_DIR` without treating it as the synthetic primary dataset.

## Runtime settings

Set these in the backend host's secret/configuration manager, not in the Git repository or build arguments:

| Variable | Value |
| --- | --- |
| `DATABASE_URL` | Provider connection URL with certificate verification, for example `sslmode=verify-full` and a trusted root CA as required by the provider. Use a least-privilege runtime user and a pooler sized for concurrent instances. |
| `MULETRACE_SESSION_SECRET` | Identical independently generated high-entropy secret of at least 32 bytes on all instances. Keep it stable across compatible releases; rotating it signs out existing sessions. |
| `MULETRACE_REQUIRE_AUTH` | `1` |
| `MULETRACE_SECURE_COOKIE` | `1`; the browser-facing site must use HTTPS. |
| `PORT` | Supplied by the host; the image defaults to `10000`. |
| `OMP_NUM_THREADS` | `1` in the image; evaluate changes under load. |

Do not set `MULETRACE_DISABLE_AUTH`. `TEST_DATABASE_URL` is for disposable test databases only. Protect database backups and TOTP secrets; test certificate verification, secret rotation, restore, connection limits and billing before production.

## Deployment procedure, after approval

1. Provision the selected managed PostgreSQL service with encrypted connections and backups. Stop local writers and take verified backups of the local JSON stores and the target database. Use an empty target schema for the initial import. Run the migration against the frozen source snapshot from a controlled administrative environment using a TLS-verified `DATABASE_URL`: `python -m backend.migrate_to_postgres --directory exports`. Repeat it against the same unchanged snapshot to check idempotency, compare returned counts and representative histories, credentials and audit records, then retain the backups. Do not start concurrent writers during migration. If the database has no admin, run `python -m backend.auth create-admin --username <admin-name>` in a secure interactive administrative environment and store its TOTP and recovery codes securely; do not capture its output in logs.
2. Build the image as above in protected CI. Retain the image by digest in an approved private registry. Configure a container-hosted web service with that digest, the runtime variables above, HTTPS, enough memory and CPU for measured peak plus concurrency headroom, and health check path `/api/auth/me`. Render, for example, requires binding `0.0.0.0:$PORT`; the image does this. A Render web service has a public origin unless additional controls are applied. [Render web services](https://render.com/docs/web-services)
3. Configure the backend ingress to restrict direct-origin access, enforce rate limits, and return `Cache-Control: private, no-store` for API responses. Confirm that the proxy forwards the original path, method, query string, `Cookie`, `Set-Cookie`, `X-CSRF-Token` and status codes. Do not trust client-supplied forwarded headers except from the known proxy.
4. Create a **separate** Vercel frontend project rooted at `frontend/`, with install command `npm ci`, build command `npm run build`, and output directory `dist`. Do not use the root `vercel.json`, which targets the unvalidated single-function design. Add this frontend-project `vercel.json`, substituting the approved HTTPS backend origin while retaining `/api/`:

```json
{
  "rewrites": [
    { "source": "/api/:path*", "destination": "https://BACKEND_ORIGIN/api/:path*" }
  ]
}
```

Vercel documents external rewrites, but this specific routing configuration has not been deployed or verified. [Vercel rewrites](https://vercel.com/docs/routing/rewrites)
5. Before enabling user traffic, run a protected preview through the actual frontend domain. Check `/api/auth/me` returns 200 and `auth_required: true`; this is liveness only and does not prove PostgreSQL or model readiness. Log in as a test analyst, call `/api/investigations` to exercise database reads and `/api/dataset` to load and verify the model and synthetic dataset; then exercise case save/reopen, TOTP for an admin, CSRF rejection, PDF/JSON exports, and logout. Confirm cookies are Secure and scoped to the frontend domain. Do not log passwords, cookies, TOTP seeds, database URLs or case contents. Measure cold starts, peak memory, concurrency, timeouts and response sizes on the actual plans, and verify all frozen hashes in the deployed image.

## Rollback

Retain the previous approved frontend deployment, backend image digest, database backup and compatible configuration. If a release fails, disable new writes, switch the frontend and backend back to their last compatible versions, verify liveness and authenticated database/model checks, and re-enable writes only after confirming compatibility. If the schema or data changed, restore or reconcile from a tested backup under an explicit data-loss window; do not blindly restore over newer writes. Switching `DATABASE_URL` off uses stale local JSON and is not a safe rollback for database writes. Maintain an operator-approved recovery procedure for failed migration and TOTP/secret rotation.
