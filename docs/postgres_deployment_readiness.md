# PostgreSQL and deployment readiness

**Not deployment-ready.** PostgreSQL integration tests have run against a disposable local PostgreSQL 16 container. The target provider and Vercel configuration still require private validation. No production database or public deployment has been provisioned by this project. Existing V2 data is synthetic; organizer data is optional and isolated from V2 scoring.

## Configuration

- `DATABASE_URL`: PostgreSQL connection string. Use TLS with certificate verification supported by the provider, and a pooler appropriate for serverless connections. Do not commit or print the URL. Setting it selects PostgreSQL and requires authentication regardless of `MULETRACE_DISABLE_AUTH`.
- `MULETRACE_SESSION_SECRET`: a unique, randomly generated secret of at least 32 UTF-8 bytes, identical across instances. Database-backed session signing rejects a missing or shorter secret. Store it in the host's secret manager, not in source control.
- `MULETRACE_REQUIRE_AUTH=1`: explicitly enforce authentication. `DATABASE_URL` also enforces it.
- `MULETRACE_SECURE_COOKIE=1`: mark session and CSRF cookies Secure; serve only over HTTPS.
- `TEST_DATABASE_URL`: connection to a **disposable** PostgreSQL database for the opt-in integration tests. Tests create and drop their own randomly named schema; the account must have schema creation privileges. Never point tests at production.

TOTP secrets and password hashes are stored in PostgreSQL; restrict database access, encrypt storage and backups, and use TLS. Database outage fails requests rather than falling back silently to files. The connection is currently opened per operation; verify pooler limits and latency under the expected workload.

## Migration and rollback

Stop all writers and take verified, protected backups of the JSON files and target database. Use a fresh target database/schema for the first import; do not mix a prior manual audit import with this migration. Configure `DATABASE_URL` in the shell without committing or displaying it, then run:

```powershell
.\.venv\Scripts\python.exe -m backend.migrate_to_postgres --directory exports
```

The command creates the `mt_*` tables and imports the four local files in one transaction. Missing files are treated as empty; malformed files or differing existing keyed records abort the transaction. Repeating the same snapshot does not duplicate records or audit entries, including identical repeated audit lines. Existing files are never deleted. The migration checks conflicts rather than overwriting database records. Keep the source unchanged during import, check returned counts and verify representative records, histories, login and audit records before allowing writes.

Unsetting `DATABASE_URL` returns the application to local JSON storage, but the old files do **not** receive changes made in PostgreSQL. A rollback after database writes requires a separately tested export/reconciliation and controlled cutover; simply switching back can lose access to newer changes. The migration is not a live synchronization tool. Existing process-local failed-login attempts cannot be migrated and reset at cutover.

## Verification before deployment

Run `python -m pytest tests/test_postgres_integration.py -q` with `TEST_DATABASE_URL` configured, then run the full suite. Also test separate application processes, connection failures, backup and restore, secure cookies over HTTPS, migration conflicts, and production-sized workloads with the actual provider. The integration suite is skipped when the variable is absent; skipped tests are not a pass.

`vercel.json` and `api/index.py` are an unverified candidate configuration. Do not deploy until a private build confirms Python dependency installation, rewrite behavior, inclusion of every file in `models/freeze.json`, `config/`, the cycle export and benchmark data, and that local user/case/audit files are excluded. The Windows development environment's Python site-packages measured approximately 589 MB and the V2/model files approximately 8.3 MB; these are not a Linux Vercel bundle measurement. Vercel currently documents a 500 MB uncompressed standard Python function limit and plan-dependent duration and memory limits; large functions have separate eligibility and billing considerations. See [Vercel function limits](https://vercel.com/docs/functions/limitations) and [FastAPI deployment](https://vercel.com/docs/frameworks/backend/fastapi). Measure the actual bundle, cold start, peak memory and longest requests in the intended plan. No claim of compatibility follows from the candidate configuration.

The Python requirements audit found `CVE-2026-92786` in LightGBM 4.7.0 and `CVE-2026-137940` in Pillow 13.0.0. [Red Hat's LightGBM advisory](https://access.redhat.com/security/cve/cve-2026-92786) describes exploitation through a malicious model used for SHAP prediction. This app loads a fixed local model after checking its hash against a local manifest, and does not expose a model-upload endpoint; SHAP is used, so keep the model **and manifest** trusted and protected. Their colocated hashes alone do not authenticate either file against an attacker who can replace both. A compatible upstream fix has not been verified.

[Pillow's advisory](https://github.com/python-pillow/Pillow/security/advisories/GHSA-rr9w-vmjp-9cg9) describes a crash requiring ImageMath division or modulo on crafted image data. No direct ImageMath calls were found in the application or installed ReportLab Python sources; this is a scoped code review, not proof that every dependency path is unreachable. The advisory identifies 13.1.0 as patched; the upstream maintainer indicated the fix was planned for that release, and its availability and compatibility must be verified before changing the pin. Continue to avoid adding untrusted image-processing paths in the meantime. The npm audit reported no known vulnerabilities at the time of the check.
