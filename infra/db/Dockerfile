# Postgres 16 + PostGIS 3.4 + pgvector, used by docker-compose.yml
FROM postgis/postgis:16-3.4
RUN apt-get update \
 && apt-get install -y --no-install-recommends postgresql-16-pgvector \
 && apt-get clean
COPY init.sql /docker-entrypoint-initdb.d/10-extensions.sql
