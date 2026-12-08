# EdgeOS Ops read-only database role

A Postgres login role, `edgeos_ops_readonly` by default, for the EdgeOS Ops
assistant. It can `SELECT` every table and view in the `public` schema, across
all tenants, and do nothing else.

Code: [`app/core/ops_readonly_role.py`](../app/core/ops_readonly_role.py).
CLI: [`scripts/ops_readonly_role.py`](../scripts/ops_readonly_role.py).
Tests: [`tests/core/test_ops_readonly_role.py`](../tests/core/test_ops_readonly_role.py).

This is a manual operation, not an Alembic migration: the password exists only
in the environment that runs the script, and the role is optional per
deployment.

## What the role gets

| Item | Value |
|------|-------|
| Attributes | `LOGIN NOINHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION`, `CONNECTION LIMIT 5`, no role memberships |
| Row Level Security | `BYPASSRLS`, or one permissive `FOR SELECT ... USING (true)` policy per RLS table for this role only (see [RLS modes](#rls-modes)) |
| Database | `CONNECT` |
| Schema `public` | `USAGE` (no `CREATE`) |
| Tables and views | `SELECT ON ALL TABLES IN SCHEMA public`, which includes `alembic_version` |
| Future tables | `ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT ON TABLES`, for tables created by the user that runs the script |
| Sequences | none, so it cannot call `nextval`/`setval` |
| Session defaults | `default_transaction_read_only=on`, `statement_timeout=30s`, `lock_timeout=2s`, `idle_in_transaction_session_timeout=1min` |

`default_transaction_read_only` is an extra layer only, because a session can
turn it off. What actually blocks writes is the set of privileges, and the
tests check that writes fail even with that setting turned off.

Every `apply` revokes whatever the role had before, grants the set above,
then runs `check` in the same transaction. If any check fails, the whole apply
rolls back. Failing checks include a write privilege on any table (including
one granted to `PUBLIC`), `CREATE` on a schema or the database, a role
attribute, a membership, a missing session setting, a usable sequence, or an
executable `SECURITY DEFINER` function other than
`public.app_effective_tenant_id()`.

The password is turned into a SCRAM-SHA-256 verifier on the client side, so
the plain password never reaches the server or its logs.

### Future tables

Default privileges cover only tables created by the user that ran `apply`. In
the standard deployment that is the backend's `POSTGRES_USER`, the same user
that runs `alembic upgrade head` in `prestart.sh`, so new migration tables are
readable without a rerun. If migrations ever run as a different user, rerun
`apply` after each migration. `check` warns about any table the role cannot
read.

### RLS modes

Tenant tables use RLS, and without an extra rule the role would see zero rows.
The `--rls-mode` option picks how it gets around that:

- `auto` (the default): uses `bypassrls` when the connected user may grant it
  (a superuser, or on PG16+ a user that has `BYPASSRLS` itself, such as the RDS
  master user). Otherwise it falls back to `policies`.
- `bypassrls`: gives the role the `BYPASSRLS` attribute. It covers every table,
  present and future, and grants no write access.
- `policies`: adds a policy named `<role>_select` to each RLS table, applying
  only to this role. It also grants `EXECUTE` on `public.app_effective_tenant_id()`
  so the existing tenant policies can be evaluated (for this role the function
  returns NULL). New RLS tables return no rows until `apply` runs again, and
  `check` lists them.

`CREATE POLICY` / `DROP POLICY` take a brief `ACCESS EXCLUSIVE` lock on each RLS
table. A rerun only touches tables that are missing the policy. The script
sets `lock_timeout=3s` so it fails fast and does not hold up app queries
behind a long transaction. If it times out, rerun it.

## Run it

Run the script where the backend's production `POSTGRES_*` settings are
available, for example inside the production backend container (the image
ships `scripts/`). Generate the password in a secret manager, at least 24
characters. Don't pass it on the command line or put it in shell history.

```bash
# 1. Create the role (or converge it). The password is read from stdin.
docker exec -i <backend-container> \
  python scripts/ops_readonly_role.py apply --password-stdin < /path/to/ops-db-password

#    Alternative: export OPS_DB_PASSWORD from your secret manager, then
#    python scripts/ops_readonly_role.py apply

# 2. Audit what it can do (read-only; exits 1 on problems)
docker exec <backend-container> python scripts/ops_readonly_role.py check
```

Options: `--role NAME` (or `OPS_DB_ROLE`) to change the role name,
`--rls-mode auto|bypassrls|policies`, and `--valid-until 2027-06-30` to make
the password expire.

Then give the assistant a connection string:

```
postgresql://edgeos_ops_readonly:<password>@<TENANT_DB_PUBLIC_HOST>:5432/<POSTGRES_DB>?sslmode=verify-full
```

On PostgreSQL 14 or older, `PUBLIC` has `CREATE` on `public` by default, and
`apply` refuses to finish until you run `REVOKE CREATE ON SCHEMA public FROM
PUBLIC;` (the default since PG15). `PUBLIC` also keeps `TEMP` on the database,
which only allows session-local temporary tables.

## Rotate the password

Rerun `apply` with the new password. It is idempotent, and only the password
and any drift change.

```bash
docker exec -i <backend-container> \
  python scripts/ops_readonly_role.py apply --password-stdin < /path/to/new-password
```

Sessions that are already open stay connected. To force them to reconnect
with the new password, run `disable` and then `apply` again.

## Disable or revoke

```bash
# Kill switch: NOLOGIN and terminate open sessions. Grants stay; re-enable with apply.
docker exec <backend-container> python scripts/ops_readonly_role.py disable

# Remove completely: disable, drop its policies, revoke every grant, DROP ROLE.
docker exec <backend-container> python scripts/ops_readonly_role.py revoke --yes
```

If `DROP ROLE` reports remaining dependencies (for example, a grant made by
another user), revoke them as that user and run `revoke --yes` again.

## Sensitive data the role can read

It can read everything, so the connection string is as sensitive as a
production dump. The notable tables are listed below.

Live secrets and credentials (stored in plain text unless they say
"encrypted"):

- `users`, `humans`, `pending_humans`, `pending_trials`: `auth_code` holds the
  current plain-text passwordless login code. While a code is valid, anyone
  who reads it can sign in as that person, including backoffice admins and
  superadmins.
- `popups`, `sales_flows`: `simplefi_api_key` (payment provider API key) and
  `open_checkout_signing_secret`, both in plain text.
- `tenants`: `smtp_password_encrypted`, `meta_capi_access_token_encrypted`,
  `ga_mp_api_secret_encrypted`, `smtp_user`.
- `tenant_credentials`: `db_password_encrypted`, the password of every tenant
  database user.
- `outbound_webhooks`: `url_encrypted`, `signing_secret_encrypted`.
- Links or tokens that work as access: `invites.token`,
  `humans.public_profile_token`, `attendee_products.check_in_code`,
  `coupons.code`.
- Hashes only: `api_keys`, `popup_publishable_keys`, `third_party_apps`
  (`key_hash`), `third_party_authorization_codes`, `third_party_refresh_tokens`.

Encrypted values use the backend's `SECRET_KEY`, which the role cannot read.

Personal data:

- People and profiles: `humans`, `human_enrichment_facts`,
  `human_telegram_links`, `human_directory_settings`, `attendees`, `users`.
- Application content: `applications` (`custom_fields`, `scholarship_*`),
  `application_snapshots`, `application_comments`, `human_comments`,
  `applicationreviews`.
- Payment data: `payments` (`buyer_snapshot`, `meta_client_ip`,
  `meta_client_user_agent`, coupon code), `payment_recipients` (name, email,
  `profile_snapshot`), `payment_products`, `payment_installments`,
  `payment_form_response_changes`.
- Emails in other tables: `email_logs`, `audit_logs`, `accommodation_bookings`,
  `group_whitelisted_emails`, `invites`, `badge_issuer_policies`,
  `event_settings`, `task_comments`.
- Assistant data: `ai_conversations`, `ai_executions`.

There is no raw card data: card payments go through SimpleFi, and no table
stores a PAN or CVV.

To keep some of these out of reach, the role would have to switch from
table-level `SELECT` to column-level grants (or curated views) for those
tables. A column cannot be excluded while the table-level grant exists.
