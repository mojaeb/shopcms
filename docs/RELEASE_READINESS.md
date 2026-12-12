# Release procedure

The checkout release adds `orders.StockReservation` (orders migration 0004) and allows an empty
URL for private media (files migration 0002). Apply migrations
before replacing application containers. Orders created before this release do not
have immutable checkout snapshots: paid transactions without orders are flagged in
`metadata.fulfillment_error` for operator review/retry; an absent historical cart
cannot be reconstructed safely. Do not clear or edit those payments.

## Required operator actions

1. `.env.production` is no longer tracked. Keep the server's file in place. Rotate
   the exposed Django `SECRET_KEY`, database password and any real gateway, SMS,
   storage or monitoring credentials present in its Git history. Update each service
   and all web/worker environment files together. Rotating the Django key invalidates
   existing sessions/JWTs; plan for customers to sign in again. Do not rewrite Git
   history as part of this release. Restrict local/server env file access to operators.
2. Mount an off-server backup filesystem (NFS/SSHFS or equivalent) and set
   `BACKUP_OFFSITE_PATH` in the server environment file. Verify it is actually a remote
   mount (`findmnt`), not merely a directory on the application disk. The Compose
   override refuses a missing host directory, but cannot prove storage is off-server.
   Nightly jobs fail instead of reporting success when the offsite copy fails.
3. Deploy the exact image to staging, run the browser suite and a gateway sandbox
   smoke test, and restore a backup in an isolated database/storage environment.
   Never run the recovery drill against production. Preserve users, store IDs, themes
   and plugin records for per-store restoration; store archives do not include these
   platform-owned parent records. Platform disaster recovery uses the PostgreSQL dump
   plus both public and private media trees.
4. Configure the GitHub `staging` and `production` environments and their SSH secrets.
   Protect production with a required reviewer. CD deploys staging before production,
   using the same immutable image tag. Initialize `.deployed-image-production` with
   the currently running immutable image before the first managed release. Leave old
   images available for rollback.

## Commands

```bash
python manage.py migrate --noinput
python manage.py privatize_files
RUN_BROWSER_TESTS=1 pytest --tb=short
bash docker/release.sh staging ghcr.io/OWNER/shopcms:sha-COMMIT
bash docker/release.sh production ghcr.io/OWNER/shopcms:sha-COMMIT
```

`privatize_files` relocates existing non-public files and all digital product assets,
removes their public originals/thumbnails after commit, and may be rerun. Purge any
previously cached copies from public CDNs before enabling digital sales. Provision
the `private_media_volume` before enabling digital sales and include it in backups.
Private files are outside `/media/`; do not add a public alias for that volume.

Production rejects sandbox/simulated payment creation, verification and refunds.
Booking, appointment, rental and POD stay disabled. Digital and subscription sales
are disabled unless `ENABLE_DIGITAL_SALES` / `ENABLE_SUBSCRIPTION_SALES` is explicitly
enabled after acceptance. Distance/API shipping modes remain hidden in production
until a real provider replaces the straight-line fallback.

Payment reconciliation runs every five minutes, queries recent failed/cancelled
Zarinpal transactions as well as pending ones, retries paid fulfillment errors and
releases reservations after 60 minutes. A late successful payment reacquires available
stock/discounts; insufficient stock leaves a paid transaction flagged for manual
fulfillment or refund. Alert on `metadata.fulfillment_error`, failed backup jobs and
worker/Beat absence. Keep web, worker and Beat on the same image.

## Validation and rollback

Run the suite against PostgreSQL, including concurrent last-item checkouts and
duplicate callbacks. Browser tests exercise mobile OTP login, address creation,
checkout success/failure and isolation between two domains. Unit tests block
unmocked external HTTP and use temporary media/backup roots.

`release.sh` checks application readiness and restores the previous application image
on failure when it carries checkout schema label `1`. The initial upgrade from a
legacy image requires operator recovery if readiness fails; automatic rollback to
a version that ignores reservations is blocked. This is a rolling container replacement with possible interruption, not
zero downtime. Database migrations are additive and are not reversed automatically.
Never roll back to an image that cannot understand pending orders/reservations; drain
pending checkouts or deploy a forward fix. For schema/data failure use the verified
pre-release backup and an operator-directed recovery window.

This repository prepares the release; it does not rotate provider credentials,
configure a remote mount, contact the real gateway or deploy without server access.
