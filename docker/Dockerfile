ARG BASE_IMAGE_REGISTRY=docker.io/library
FROM ${BASE_IMAGE_REGISTRY}/postgres:16-bookworm AS postgres_tools

FROM ${BASE_IMAGE_REGISTRY}/python:3.12-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1
ENV DJANGO_SETTINGS_MODULE=config.settings.production

LABEL com.shopcms.checkout-schema="1"

WORKDIR /app

ARG DEBIAN_MIRROR=https://deb.debian.org/debian
ARG DEBIAN_SECURITY_MIRROR=https://deb.debian.org/debian-security

RUN sed -i \
    -e "s|^URIs: https\?://deb.debian.org/debian$|URIs: ${DEBIAN_MIRROR}|" \
    -e "s|^URIs: https\?://deb.debian.org/debian-security$|URIs: ${DEBIAN_SECURITY_MIRROR}|" \
    /etc/apt/sources.list.d/debian.sources \
    && apt-get -o Acquire::https::Timeout=15 -o Acquire::http::Timeout=15 -o Acquire::Retries=1 -o APT::Update::Error-Mode=any update \
    && apt-get install -y --no-install-recommends \
    libpq-dev \
    liblz4-1 \
    libzstd1 \
    libreadline8 \
    gcc \
    curl \
    && rm -rf /var/lib/apt/lists/*

COPY --from=postgres_tools /usr/lib/postgresql/16/bin/pg_dump /usr/local/bin/pg_dump
COPY --from=postgres_tools /usr/lib/postgresql/16/bin/psql /usr/local/bin/psql

COPY requirements/ requirements/
RUN pip install --no-cache-dir -r requirements/production.txt

COPY . .

RUN mkdir -p logs staticfiles media private_media backups \
    && chmod +x docker/entrypoint.sh

ENV SECRET_KEY=build-time-dummy-key
ENV ALLOWED_HOSTS=*
RUN python manage.py collectstatic --noinput --clear --settings=config.settings.production

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=10s --start-period=40s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/v1/health/live')" || exit 1

ENTRYPOINT ["/bin/sh", "/app/docker/entrypoint.sh"]
CMD ["gunicorn", "config.wsgi:application", "-c", "docker/gunicorn.conf.py"]
