# Render and Supabase: deployment preparation

## Immediate live finding

A read-only metadata audit of the existing `muletrace-360` project found all five `public.mt_*` tables with RLS disabled. Both Supabase `anon` and `authenticated` roles had SELECT, INSERT, UPDATE and DELETE on every table; both also had privileges on the audit identity sequence. With the owner's explicit approval, the targeted access-control SQL was applied. A subsequent catalog audit found RLS enabled, no effective table/column or audit-sequence privileges and no role memberships for either API role, and no public-schema views or SECURITY DEFINER functions. A `SET LOCAL ROLE` check confirmed that SELECT was denied for both roles on all five tables without reading rows. End-to-end Data API requests remain untested. Counts of the five tables were unchanged by the SQL; no application accounts were recreated.

The earlier exposure does not prove whether anyone accessed data. The `mt_users` table stores password hashes, admin TOTP secrets and recovery-code hashes, so investigate access and credential rotation with the project owner. RLS and grant changes may affect existing clients that used the API roles. Service-role credentials can bypass RLS and must remain server-side and protected. The new runtime role exists as **NOLOGIN**; do not create the existing MuleTrace application accounts or rerun the data migration.

## Review and apply database protection

1. Take a verified backup and inspect [audit_public_access.sql](../config/sql/audit_public_access.sql) in the intended project. It reports role and catalog metadata, not table rows. Check every expected table exists, every API role exists, RLS and effective table/column/sequence privileges, role memberships, and any exposed views or SECURITY DEFINER functions. The audit alone cannot rule out all indirect API access; review exposed schemas, functions and grants, and test the Data API after the change with non-sensitive requests.
2. [prepare_runtime_role.sql](../config/sql/prepare_runtime_role.sql) has already been applied to this project after explicit approval. Do **not** run it again: it intentionally aborts if the role exists. In one transaction it created the **NOLOGIN** `muletrace_runtime` role, removed `PUBLIC`, `anon` and `authenticated` grants on the five tables and audit sequence, enabled RLS, and gave the new role a policy and only the table operations the application uses. It did not set a password or change data rows. Its local PostgreSQL 16 test covered rollback, public-role denials, and runtime login, cases, investigations, audit and lockout. Catalog checks confirmed its Supabase PostgreSQL 17 application; runtime authentication and pooler behavior remain unverified.
3. Avoid using the table owner, `service_role`, a superuser, or a BYPASSRLS role as the application login. The prepared role cannot log in until the next step.
4. Using an administrator `psql` connection with TLS verification, run `\password muletrace_runtime` interactively and enter a new high-entropy password when prompted; do not put it in SQL, shell history, logs, chat or a Git file. Then execute `ALTER ROLE muletrace_runtime LOGIN;`. Never reset or recreate the existing MuleTrace application accounts. See [PostgreSQL psql documentation](https://www.postgresql.org/docs/current/app-psql.html).
5. Re-run the read-only audit and review its output: all ten API-role/table combinations should exist, have RLS enabled, and show `has_any_direct_or_inherited_privilege = false`; audit-sequence privileges should all be false; `anon` and `authenticated` should have no role memberships or bypass privileges. Confirm the runtime role is neither owner nor superuser/BYPASSRLS. Verify anonymous and authenticated Data API access is denied through the project's actual exposed schemas and that no views or functions provide indirect access. If any check is inconclusive or differs, stop and investigate. Separately verify the existing application accounts using the runtime connection without printing their records or credentials.

## CA and Render settings

The supplied `prod-ca-2021.crt` contains one public certificate and no private key. It is copied into the image at `/app/config/certificates/supabase-root.crt`; the Dockerfile uses mode `0644`, runs as UID/GID 65534, and is configured to test readability and parse the CA during the image build. This change has **not** been rebuilt or tested on Render. The source and bundled certificate SHA-256 is `700723581420dd1ac98fd7e9ac529f0ef210eadcaf87fc868a3ad7d114c2f3b7`; verify the certificate's provenance and rotate the pinned file when Supabase rotates its CA. A disposable Linux container confirmed the copied public certificate was readable by UID 65534. A separate TLS-only connection to this project's **direct** database hostname verified the CA chain and hostname without sending database credentials. Neither check proves the unbuilt final image or the selected pooler endpoint.

Set these on the Render service, without recording values in the repository or build logs:

| Setting | Value |
| --- | --- |
| `DATABASE_URL` | Secret runtime-role PostgreSQL URL. Copy the **session pooler host and port** from Supabase Connect; for the shared pooler the username is `muletrace_runtime.<PROJECT_REF>`. Use the new runtime role's password, URL-encode reserved characters, and include `sslmode=verify-full&sslrootcert=%2Fapp%2Fconfig%2Fcertificates%2Fsupabase-root.crt` in the query. Never use the project owner password or publish the URL. |
| `MULETRACE_SESSION_SECRET` | A stable, high-entropy secret of at least 32 bytes; the same value on all instances. Rotating it invalidates existing sessions. |
| `MULETRACE_REQUIRE_AUTH` | `1` |
| `MULETRACE_SECURE_COOKIE` | `1` |
| `PGSSLMODE` | `verify-full` (also set by the image) |
| `PGSSLROOTCERT` | `/app/config/certificates/supabase-root.crt` (also set by the image) |
| `TRUSTED_FREEZE_SHA256` | Build-time, non-secret expected manifest hash from a separately protected CI/configuration source; see [production_runbook.md](production_runbook.md). |
| `PORT` | Supplied by Render. |

`DATABASE_URL` parameters override libpq environment defaults: explicitly set both TLS parameters as above and remove conflicting `sslmode` or `sslrootcert` values. Use the pooler hostname provided for this project, not an IP address or guessed regional hostname. Verify the CA chain and hostname with `verify-full` from the actual runtime; do not fall back to `require`, `verify-ca`, plaintext, or disabled verification if it fails. The shared pooler username includes the project reference. Session mode is the conservative choice for the application's transaction-scoped advisory locks and session configuration; confirm it with the provider. [Supabase connection guidance](https://supabase.com/docs/guides/database/connecting-to-postgres)

## Authentication, ingress and health checks

Set the Render health-check path to `/api/auth/me`. A 200 response indicates the HTTP process is alive; it does **not** confirm PostgreSQL access, correct runtime-role grants, TLS hostname verification, or model readiness. Through the approved frontend/ingress, perform an authenticated `/api/investigations` check for database access and `/api/dataset` for model and dataset readiness, then verify a case save/reopen, TOTP, CSRF and logout using designated test activity. Confirm `Secure`, `HttpOnly` and `SameSite` cookie behavior over HTTPS. Never log passwords, database URLs, cookies, TOTP values, or sensitive records.

`DATABASE_URL` forces authentication in the current backend and the session secret must be at least 32 bytes. Render also requires the origin-secret configuration in [ingress_security.md](ingress_security.md): without a valid secret the backend fails closed, and only the minimal liveness response is public. Configure distributed rate limiting and provider/network controls before exposing traffic. Preserve paths, cookies and CSRF headers through the same-origin frontend proxy, and verify no-store behavior in the real deployment. No Render service was created or deployed by these instructions.

The LightGBM and Pillow findings remain unresolved; see [postgres_deployment_readiness.md](postgres_deployment_readiness.md). The previously verified local application behavior does not establish live production safety.
