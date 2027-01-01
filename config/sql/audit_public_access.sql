-- Read-only catalog audit; run against the existing Supabase database as an administrator.
-- It reports metadata and permissions, never table rows or credentials.
WITH expected(name) AS (VALUES ('mt_users'),('mt_cases'),('mt_investigations'),('mt_audit_logs'),('mt_login_attempts')),
api_role(name) AS (VALUES ('anon'),('authenticated')),
objects AS (
  SELECT e.name, c.oid, c.relrowsecurity, c.relforcerowsecurity, c.relowner
  FROM expected e LEFT JOIN pg_namespace n ON n.nspname = 'public'
  LEFT JOIN pg_class c ON c.relnamespace = n.oid AND c.relname = e.name AND c.relkind IN ('r','p')
)
SELECT r.name AS api_role, o.name AS table_name, o.oid IS NOT NULL AS table_exists,
       o.relrowsecurity AS rls_enabled, o.relforcerowsecurity AS rls_forced,
       pg_get_userbyid(o.relowner) AS table_owner,
       CASE WHEN o.oid IS NULL OR to_regrole(r.name) IS NULL THEN NULL ELSE
         EXISTS (SELECT 1 FROM unnest(ARRAY['SELECT','INSERT','UPDATE','DELETE','TRUNCATE','REFERENCES','TRIGGER']) p
                 WHERE has_table_privilege(r.name, o.oid, p)) OR
         EXISTS (SELECT 1 FROM unnest(ARRAY['SELECT','INSERT','UPDATE','REFERENCES']) p
                 WHERE has_any_column_privilege(r.name, o.oid, p)) OR
         CASE WHEN current_setting('server_version_num')::int >= 170000
              THEN has_table_privilege(r.name, o.oid, 'MAINTAIN') ELSE false END
       END AS has_any_direct_or_inherited_privilege
FROM api_role r CROSS JOIN objects o ORDER BY r.name, o.name;

SELECT rolname, rolsuper, rolbypassrls, rolinherit, rolcanlogin
FROM pg_roles WHERE rolname IN ('anon','authenticated','muletrace_runtime') ORDER BY rolname;

-- Membership can permit SET ROLE even when ordinary inheritance is disabled.
SELECT a.rolname AS member, b.rolname AS member_of
FROM pg_roles a JOIN pg_roles b ON a.oid <> b.oid AND pg_has_role(a.oid, b.oid, 'MEMBER')
WHERE a.rolname IN ('anon','authenticated','muletrace_runtime') ORDER BY 1,2;

SELECT schemaname, tablename, policyname, roles, cmd, qual, with_check
FROM pg_policies WHERE schemaname='public' AND tablename IN
  ('mt_users','mt_cases','mt_investigations','mt_audit_logs','mt_login_attempts')
ORDER BY tablename, policyname;

SELECT r.name AS api_role, p.privilege,
       CASE WHEN to_regrole(r.name) IS NULL OR pg_get_serial_sequence('public.mt_audit_logs','id') IS NULL
            THEN NULL ELSE has_sequence_privilege(r.name, pg_get_serial_sequence('public.mt_audit_logs','id'), p.privilege) END AS granted
FROM (VALUES ('anon'),('authenticated')) r(name)
CROSS JOIN (VALUES ('USAGE'),('SELECT'),('UPDATE')) p(privilege) ORDER BY 1,2;

-- Review exposed views and SECURITY DEFINER functions separately for indirect paths.
SELECT c.relname, c.relkind, c.reloptions FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
WHERE n.nspname='public' AND c.relkind IN ('v','m') ORDER BY c.relname;
SELECT p.oid::regprocedure AS security_definer_function FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace
WHERE n.nspname='public' AND p.prosecdef ORDER BY 1;
