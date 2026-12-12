# Independent platform console

The platform console is served at `/admin/`, with its own Django views,
templates, forms and static assets. Django Admin URLs are not mounted in any
environment. Store operations remain available through `/manage/`.

Existing active superuser accounts sign in at `/admin/login/` with their phone
number and password. Enabled TOTP and recovery codes are checked before a
session is established. Logout is POST-only. No data migration or frontend
build is required. Production deployments should collect static assets as usual.

## Management API

Existing `/api/v1/super-admin/` routes retain bearer authentication and also
accept an active superuser's Django session. Unsafe session requests must send
the CSRF cookie/token using `X-CSRFToken`; bearer requests retain their existing
contract.

The shared form-backed endpoints are:

- `GET/POST /api/v1/super-admin/management/{resource}`
- `GET/PUT/DELETE /api/v1/super-admin/management/{resource}/{id}`
- `GET/PUT /api/v1/super-admin/stores/{id}/config`
- `GET /api/v1/super-admin/audit`
- `GET /api/v1/super-admin/backup-jobs`

Resources are `stores`, `users`, `memberships`, `roles`, `permissions`, `domains`,
`themes`, `plugins`, `store-plugins`, and `settings`. POST and PUT accept
`{"fields": {...}}`; PUT merges supplied fields into the current values. Foreign
keys use the model field name (`store`, `user`, `role`, `theme`, `plugin`) and an
integer ID. Role permissions use an array of IDs. Validation failures return
HTTP 422 with an `errors` object keyed by field name. Lists return `items`,
`count`, `page`, and `pages`, with 20 items per page; `q`, `store`, `status`,
`is_active`, and `scope` filters apply where the resource supports them.

Deleting a store deactivates it. Users, themes, plugins and store-plugin
assignments are managed through their status fields. System roles cannot be
deleted or have their identity/scope changed, and the last active superuser
cannot be demoted or deactivated. Structured settings must be edited through
the config form/API rather than the raw settings resource.

The console creates and downloads platform backups with the existing backup
service, and lists backup history for both stores and the platform. It does not
install theme/plugin code or restore platform backups. Theme directories must
refer to an installed directory under `themes/`.

Platform mutations are audited as `platform_change`, with actor, resource and
operation only. Form payloads, passwords and provider credentials are not copied
into audit metadata. The audit API and console omit historical metadata to avoid
exposing secrets from older records.
