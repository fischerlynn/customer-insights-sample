#!/bin/sh
# Runs once, when the database volume is first created.
#
# Three roles keep "who can change the schema" apart from "who serves requests":
#   insights_owner  owns the databases and runs migrations
#   insights_app    a group that receives table privileges; cannot log in
#   insights_api    the login the API uses; a member of insights_app, and
#                   explicitly unable to bypass row-level security
set -eu

psql -v ON_ERROR_STOP=1 \
     -v owner_pw="${INSIGHTS_OWNER_PASSWORD:?INSIGHTS_OWNER_PASSWORD is required}" \
     -v api_pw="${INSIGHTS_API_PASSWORD:?INSIGHTS_API_PASSWORD is required}" \
     --username "$POSTGRES_USER" --dbname postgres <<'SQL'
CREATE ROLE insights_owner LOGIN PASSWORD :'owner_pw'
  NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS;
CREATE ROLE insights_app NOLOGIN;
CREATE ROLE insights_api LOGIN PASSWORD :'api_pw'
  NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS IN ROLE insights_app;

CREATE DATABASE insights OWNER insights_owner;
CREATE DATABASE insights_test OWNER insights_owner;

REVOKE ALL ON DATABASE insights FROM PUBLIC;
REVOKE ALL ON DATABASE insights_test FROM PUBLIC;
GRANT CONNECT ON DATABASE insights TO insights_app;
GRANT CONNECT ON DATABASE insights_test TO insights_app;
SQL
