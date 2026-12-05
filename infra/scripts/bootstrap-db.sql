-- One-time database bootstrap, run by a Microsoft Entra administrator of the server
-- AFTER phase 1 of the deployment and BEFORE the migration job runs.
--
-- It maps the two managed identities to PostgreSQL roles and recreates, in Azure, the split
-- used locally (db/init/01-roles.sh):
--
--   local role       Azure role                         rights
--   insights_owner   <migration identity name>          creates and owns every schema object
--   insights_app     insights_app (NOLOGIN group)       receives table privileges from migrations
--   insights_api     <api identity name>                member of insights_app; NOBYPASSRLS
--
-- Run it with psql from a machine that can reach the server, signed in as a member of the
-- administrator group. The server has no public access, so that is either a machine on the
-- private network or, for a short-lived demo, a temporary firewall rule for one address
-- (infra/README.md, "Hosted demo"):
--
--   export PGHOST=<postgresFqdn output>  PGUSER='<admin group display name>'  PGSSLMODE=require
--   export PGPASSWORD="$(az account get-access-token --resource-type oss-rdbms --query accessToken -o tsv)"
--   psql -d postgres -v ON_ERROR_STOP=1 \
--        -v api_identity='<apiIdentityName output>' \
--        -v api_object_id='<apiIdentityPrincipalId output>' \
--        -v migration_identity='<migrationIdentityName output>' \
--        -v migration_object_id='<migrationIdentityPrincipalId output>' \
--        -f infra/scripts/bootstrap-db.sql
--
-- Function names and arguments follow the Azure Database for PostgreSQL documentation
-- ("Manage Microsoft Entra roles"): pgaadauth_create_principal_with_oid(roleName, objectId,
-- objectType, isAdmin, isMfa), which must be called while connected to the "postgres" database.
-- The object-id variant is used so that the mapping does not depend on display names being
-- unique in the tenant. Executed once against a real server (PostgreSQL 17, 2026-12-04) by a
-- user administrator; an administrator group is the recommended setup and was not exercised.

\set ON_ERROR_STOP on

\if :{?api_identity}
\else
  DO $$ BEGIN RAISE EXCEPTION 'missing psql variable: -v api_identity=...'; END $$;
\endif
\if :{?api_object_id}
\else
  DO $$ BEGIN RAISE EXCEPTION 'missing psql variable: -v api_object_id=...'; END $$;
\endif
\if :{?migration_identity}
\else
  DO $$ BEGIN RAISE EXCEPTION 'missing psql variable: -v migration_identity=...'; END $$;
\endif
\if :{?migration_object_id}
\else
  DO $$ BEGIN RAISE EXCEPTION 'missing psql variable: -v migration_object_id=...'; END $$;
\endif

-- ---------------------------------------------------------------------------------------
-- 1. Server-level roles (connected to "postgres")
-- ---------------------------------------------------------------------------------------
\connect postgres

-- Managed identities are Microsoft Entra service principals: objectType 'service'.
-- isAdmin = false: neither becomes a member of azure_pg_admin, neither gets CREATEDB/CREATEROLE.
SELECT * FROM pg_catalog.pgaadauth_create_principal_with_oid(
  :'migration_identity', :'migration_object_id', 'service', false, false);
SELECT * FROM pg_catalog.pgaadauth_create_principal_with_oid(
  :'api_identity', :'api_object_id', 'service', false, false);

-- The group that receives table privileges. It cannot log in.
CREATE ROLE insights_app NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS;

-- The API inherits insights_app's privileges but cannot SET ROLE to it or grant it onwards.
GRANT insights_app TO :"api_identity" WITH INHERIT TRUE, SET FALSE, ADMIN FALSE;

-- Refuse to continue if either identity came out more powerful than intended.
-- (Changing BYPASSRLS needs a superuser, which no customer role has on this service, so the
-- script asserts the attributes instead of trying to set them.)
SELECT coalesce(bool_or(rolsuper OR rolbypassrls OR rolcreaterole OR rolcreatedb), true) AS too_powerful
  FROM pg_catalog.pg_roles
 WHERE rolname IN (:'api_identity', :'migration_identity') \gset
\if :too_powerful
  DO $$ BEGIN RAISE EXCEPTION 'an identity role has SUPERUSER, BYPASSRLS, CREATEROLE or CREATEDB'; END $$;
\endif

SELECT count(*) = 0 AS api_not_admin
  FROM pg_catalog.pg_auth_members m
  JOIN pg_catalog.pg_roles g ON g.oid = m.roleid
  JOIN pg_catalog.pg_roles u ON u.oid = m.member
 WHERE u.rolname = :'api_identity' AND g.rolname = 'azure_pg_admin' \gset
\if :api_not_admin
\else
  DO $$ BEGIN RAISE EXCEPTION 'the API role is a member of azure_pg_admin'; END $$;
\endif

-- ---------------------------------------------------------------------------------------
-- 2. Database-level privileges (connected to "insights")
-- ---------------------------------------------------------------------------------------
\connect insights

-- Only the two application roles may connect. (The administrator keeps access as a member
-- of the role that owns the database.)
REVOKE ALL ON DATABASE insights FROM PUBLIC;
GRANT CONNECT, TEMPORARY ON DATABASE insights TO :"migration_identity";
GRANT CONNECT ON DATABASE insights TO insights_app;

-- The migration identity creates the schema objects (tables, sequences, policies,
-- alembic_version) and therefore owns all of them. The API gets nothing directly: it only
-- receives what migrations grant to insights_app (see the database contract), and because
-- tables use FORCE ROW LEVEL SECURITY and the role is NOBYPASSRLS, every row it sees is
-- filtered by the tenant policy.
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
GRANT USAGE, CREATE ON SCHEMA public TO :"migration_identity";
GRANT USAGE ON SCHEMA public TO insights_app;

-- Show the result for the operator's records.
SELECT r.rolname, r.rolcanlogin, r.rolinherit, r.rolbypassrls, r.rolcreaterole, r.rolcreatedb,
       ARRAY(SELECT g.rolname
               FROM pg_catalog.pg_auth_members m
               JOIN pg_catalog.pg_roles g ON g.oid = m.roleid
              WHERE m.member = r.oid) AS member_of
  FROM pg_catalog.pg_roles r
 WHERE r.rolname IN (:'api_identity', :'migration_identity', 'insights_app')
 ORDER BY r.rolname;
