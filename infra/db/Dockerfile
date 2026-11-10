# PostGIS 16 + pgvector. Not built by default: docker-compose.yml runs the stock
# postgis/postgis:16-3.5 image, which covers Phases 1 and 2. Build this image with `make db-image`
# and set LAPC_DB_IMAGE=la-plancheck-db when pgvector is needed (Phase 4 "ask the code").
#
# postgis/postgis:16-3.5 is built on Debian bookworm. The older 16-3.4 tag is bullseye-based and
# the PostgreSQL apt repository no longer publishes bullseye packages, so apt-get update fails
# there. pgvector comes from the PostgreSQL apt repository; if that package is ever unavailable
# the extension is built from source instead (pinned release).
FROM postgis/postgis:16-3.5

ARG PGVECTOR_VERSION=v0.8.0

RUN set -eux; \
    apt-get update; \
    if ! apt-get install -y --no-install-recommends postgresql-16-pgvector; then \
      apt-get install -y --no-install-recommends \
        build-essential git ca-certificates postgresql-server-dev-16; \
      git clone --branch "$PGVECTOR_VERSION" --depth 1 \
        https://github.com/pgvector/pgvector.git /usr/src/pgvector; \
      make -C /usr/src/pgvector OPTFLAGS=""; \
      make -C /usr/src/pgvector install; \
      rm -r /usr/src/pgvector; \
      apt-get purge -y --auto-remove build-essential git postgresql-server-dev-16; \
    fi; \
    apt-get clean

COPY init.sql /docker-entrypoint-initdb.d/10-extensions.sql
