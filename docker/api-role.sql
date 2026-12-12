-- Works on existing WP2 volumes as well as a fresh installation.
\set ON_ERROR_STOP on
\getenv api_password FFIP_API_PASSWORD
BEGIN;
SELECT 'CREATE ROLE ffip_api LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE'
    WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'ffip_api') \gexec
ALTER ROLE ffip_api PASSWORD :'api_password';
GRANT CONNECT ON DATABASE ffip TO ffip_api;
COMMIT;
\unset api_password
