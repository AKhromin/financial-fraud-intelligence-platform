-- Executed by psql on first initialisation of an empty postgres volume.
-- Only the database service receives the cluster administrator password.
\set ON_ERROR_STOP on
\getenv owner_password FFIP_DB_PASSWORD

BEGIN;
CREATE ROLE ffip_owner LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE
    PASSWORD :'owner_password';

-- Isolate this database. The migration role needs to create schemas, its
-- revision table in public, and temporary tables for the connection test.
REVOKE CONNECT, TEMPORARY ON DATABASE ffip FROM PUBLIC;
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
GRANT CONNECT, CREATE, TEMPORARY ON DATABASE ffip TO ffip_owner;
GRANT USAGE, CREATE ON SCHEMA public TO ffip_owner;
COMMIT;
\unset owner_password
