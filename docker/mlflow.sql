-- Run via psql as the cluster administrator. CREATE DATABASE cannot run inside BEGIN.
\set ON_ERROR_STOP on
\getenv tracking_password FFIP_MLFLOW_PASSWORD
SELECT 'CREATE ROLE ffip_mlflow LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE'
    WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'ffip_mlflow') \gexec
ALTER ROLE ffip_mlflow PASSWORD :'tracking_password';
\unset tracking_password
SELECT 'CREATE DATABASE ffip_mlflow OWNER ffip_mlflow'
    WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = 'ffip_mlflow') \gexec
REVOKE ALL ON DATABASE ffip_mlflow FROM PUBLIC;
GRANT CONNECT ON DATABASE ffip_mlflow TO ffip_mlflow;
DO $$
BEGIN
    IF has_database_privilege('ffip_mlflow', 'ffip', 'CONNECT')
       OR has_database_privilege('ffip_api', 'ffip_mlflow', 'CONNECT')
       OR has_database_privilege('ffip_owner', 'ffip_mlflow', 'CONNECT') THEN
        RAISE EXCEPTION 'Expected isolated FFIP and MLflow logins';
    END IF;
END $$;
