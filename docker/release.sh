#!/usr/bin/env bash
# bash docker/release.sh staging|production ghcr.io/owner/shopcms:sha-abcdef0
set -euo pipefail
umask 077
mode=${1:?Specify staging or production}
image=${2:?Specify the tested immutable image tag}
case "$mode" in
  staging) compose_file=docker/docker-compose.staging.yml; env_file=.env.staging ;;
  production) compose_file=docker/docker-compose.vps.yml; env_file=.env.production ;;
  *) echo "Unknown release environment" >&2; exit 2 ;;
esac
case "$image" in *:latest) echo "Use an immutable image tag" >&2; exit 2 ;; esac
compose=(docker compose --env-file "$env_file" -f "$compose_file")
if [[ "$mode" == production ]]; then
  compose+=(-f docker/docker-compose.backup-offsite.yml)
fi
previous=$(cat ".deployed-image-$mode" 2>/dev/null || true)
export SHOPCMS_IMAGE="$image"
rollback() {
  if [[ -n "$previous" ]]; then
    schema=$(docker image inspect "$previous" --format '{{ index .Config.Labels "com.shopcms.checkout-schema" }}' 2>/dev/null || true)
    if [[ "$schema" != 1 ]]; then
      echo "Automatic rollback blocked: previous image predates checkout reservations. Operator recovery required." >&2
      return
    fi
    echo "Release failed; restoring previous application image" >&2
    export SHOPCMS_IMAGE="$previous"
    "${compose[@]}" up -d --no-build --pull never
  fi
}
trap rollback ERR
docker pull "$image"
"${compose[@]}" up -d db redis
if [[ "$mode" == production && -n "$previous" ]]; then
  "${compose[@]}" run --rm --no-deps -e SKIP_ENTRYPOINT_SETUP=1 web python manage.py shell -c \
    "from core.services.backup import BackupService; BackupService().create_platform_backup()"
fi
# Run additive migrations once before replacing workers or serving requests.
"${compose[@]}" run --rm --no-deps -e SKIP_ENTRYPOINT_SETUP=1 web python manage.py migrate --noinput
"${compose[@]}" run --rm --no-deps -e SKIP_ENTRYPOINT_SETUP=1 web python manage.py privatize_files
"${compose[@]}" up -d --no-build --pull never
ready=false
for attempt in $(seq 1 24); do
  if "${compose[@]}" exec -T web python -c \
    "import urllib.request; from django.conf import settings; import django; django.setup(); host=next((h.lstrip('.') for h in settings.ALLOWED_HOSTS if h != '*'), 'localhost'); r=urllib.request.Request('http://127.0.0.1:8000/api/v1/health/ready', headers={'X-Forwarded-Proto':'https', 'Host':host}); assert urllib.request.urlopen(r, timeout=5).status == 200"; then
    ready=true
    break
  fi
  sleep 5
done
[[ "$ready" == true ]]
printf '%s\n' "$image" > ".deployed-image-$mode"
trap - ERR
echo "Release healthy: $image"
