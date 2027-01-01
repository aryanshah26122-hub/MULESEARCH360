-- Review and run once as the owner/administrator of the existing public.mt_* tables.
-- This changes roles, grants and RLS only; it does not create or modify data rows.
-- If the role already exists, stop rather than altering its password or privileges.
BEGIN;

DO $$
DECLARE t text;
BEGIN
  IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'muletrace_runtime') THEN
    RAISE EXCEPTION 'muletrace_runtime already exists; inspect it before proceeding';
  END IF;
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'anon') OR
     NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'authenticated') THEN
    RAISE EXCEPTION 'Expected Supabase API roles are missing';
  END IF;
  FOREACH t IN ARRAY ARRAY['mt_users','mt_cases','mt_investigations','mt_audit_logs','mt_login_attempts'] LOOP
    IF to_regclass(format('public.%I', t)) IS NULL THEN
      RAISE EXCEPTION 'Missing expected table public.%', t;
    END IF;
  END LOOP;
  IF pg_get_serial_sequence('public.mt_audit_logs', 'id') IS NULL THEN
    RAISE EXCEPTION 'Missing audit identity sequence';
  END IF;
END $$;

CREATE ROLE muletrace_runtime NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOREPLICATION NOBYPASSRLS;
ALTER ROLE muletrace_runtime SET search_path = pg_catalog, public, pg_temp;

REVOKE ALL ON TABLE public.mt_users, public.mt_cases, public.mt_investigations,
  public.mt_audit_logs, public.mt_login_attempts FROM PUBLIC, anon, authenticated;
DO $$
DECLARE s text;
BEGIN
  s := pg_get_serial_sequence('public.mt_audit_logs', 'id');
  EXECUTE format('REVOKE ALL ON SEQUENCE %s FROM PUBLIC, anon, authenticated', s::regclass);
END $$;

ALTER TABLE public.mt_users ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.mt_cases ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.mt_investigations ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.mt_audit_logs ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.mt_login_attempts ENABLE ROW LEVEL SECURITY;

CREATE POLICY muletrace_runtime_access ON public.mt_users TO muletrace_runtime USING (true) WITH CHECK (true);
CREATE POLICY muletrace_runtime_access ON public.mt_cases TO muletrace_runtime USING (true) WITH CHECK (true);
CREATE POLICY muletrace_runtime_access ON public.mt_investigations TO muletrace_runtime USING (true) WITH CHECK (true);
CREATE POLICY muletrace_runtime_access ON public.mt_audit_logs TO muletrace_runtime USING (true) WITH CHECK (true);
CREATE POLICY muletrace_runtime_access ON public.mt_login_attempts TO muletrace_runtime USING (true) WITH CHECK (true);

GRANT USAGE ON SCHEMA public TO muletrace_runtime;
GRANT SELECT, INSERT, UPDATE ON public.mt_users, public.mt_cases, public.mt_investigations TO muletrace_runtime;
GRANT SELECT, INSERT ON public.mt_audit_logs TO muletrace_runtime;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.mt_login_attempts TO muletrace_runtime;

-- Abort rather than silently relying on inherited or column-level API grants.
DO $$
DECLARE r text; t text; p text; seq text;
BEGIN
  IF has_schema_privilege('muletrace_runtime', 'public', 'CREATE') THEN
    RAISE EXCEPTION 'Runtime role inherits CREATE on public; review schema privileges';
  END IF;
  FOREACH r IN ARRAY ARRAY['anon','authenticated'] LOOP
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = r AND (rolsuper OR rolbypassrls)) OR
       pg_has_role(r, 'muletrace_runtime', 'MEMBER') THEN
      RAISE EXCEPTION 'API role % has elevated privileges or runtime membership', r;
    END IF;
    IF EXISTS (SELECT 1 FROM pg_roles member_of WHERE member_of.rolname <> r
               AND pg_has_role(r, member_of.rolname, 'MEMBER')) THEN
      RAISE EXCEPTION 'API role % has role memberships; review possible SET ROLE access', r;
    END IF;
    FOREACH t IN ARRAY ARRAY['mt_users','mt_cases','mt_investigations','mt_audit_logs','mt_login_attempts'] LOOP
      FOREACH p IN ARRAY ARRAY['SELECT','INSERT','UPDATE','DELETE','TRUNCATE','REFERENCES','TRIGGER'] LOOP
        IF has_table_privilege(r, format('public.%I',t), p) THEN
          RAISE EXCEPTION 'API role % retains % on public.% through a grant or membership', r, p, t;
        END IF;
      END LOOP;
      IF current_setting('server_version_num')::int >= 170000 AND
         has_table_privilege(r, format('public.%I',t), 'MAINTAIN') THEN
        RAISE EXCEPTION 'API role % retains MAINTAIN on public.%', r, t;
      END IF;
      FOREACH p IN ARRAY ARRAY['SELECT','INSERT','UPDATE','REFERENCES'] LOOP
        IF has_any_column_privilege(r, format('public.%I',t), p) THEN
          RAISE EXCEPTION 'API role % retains column % on public.%', r, p, t;
        END IF;
      END LOOP;
    END LOOP;
    seq := pg_get_serial_sequence('public.mt_audit_logs','id');
    FOREACH p IN ARRAY ARRAY['USAGE','SELECT','UPDATE'] LOOP
      IF has_sequence_privilege(r, seq, p) THEN
        RAISE EXCEPTION 'API role % retains % on audit sequence', r, p;
      END IF;
    END LOOP;
  END LOOP;
END $$;
COMMIT;
