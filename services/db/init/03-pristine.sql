-- Read-only snapshot of the seeded data. NexaFlow restores tables from it (POST /internal/fixtures/restore).
CREATE SCHEMA pristine;
DO $$
DECLARE t record;
BEGIN
  FOR t IN SELECT table_name FROM information_schema.tables
           WHERE table_schema = 'public' AND table_type = 'BASE TABLE' ORDER BY table_name
  LOOP
    EXECUTE format('CREATE TABLE pristine.%I AS TABLE public.%I', t.table_name, t.table_name);
  END LOOP;
END $$;
GRANT USAGE ON SCHEMA pristine TO nexaflow_app;
GRANT SELECT ON ALL TABLES IN SCHEMA pristine TO nexaflow_app;
