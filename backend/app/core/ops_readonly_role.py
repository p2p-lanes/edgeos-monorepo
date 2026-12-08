"""Read-only Postgres login role for the EdgeOS Ops assistant.

The role gets SELECT on every table and view in the app schemas and nothing
else: no INSERT/UPDATE/DELETE/TRUNCATE, no DDL, no role attributes beyond
LOGIN. Run it through ``backend/scripts/ops_readonly_role.py``; see
``backend/docs/ops-readonly-role.md`` for the runbook.

Design notes:

- Privileges are granted directly to the login role, which is NOINHERIT and is
  stripped of every role membership, so nothing can leak in through a group.
- Every apply re-runs ``verify_role`` inside the same transaction, and any
  violation (a write privilege, CREATE on a schema, a role attribute, a
  membership...) rolls the whole apply back.
- Tenant tables use Row Level Security. ``bypassrls`` mode gives the role the
  BYPASSRLS attribute (needs a superuser, or on PG16+ a role that has
  BYPASSRLS itself, e.g. the RDS master user). ``policies`` mode instead adds a
  permissive ``FOR SELECT ... USING (true)`` policy for this role only on each
  RLS table; new RLS tables then need another apply.
- The password never reaches the server in clear text: it is hashed to a
  SCRAM-SHA-256 verifier client-side, so it cannot land in server logs.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from enum import StrEnum

import psycopg
from psycopg.sql import SQL, Composable, Identifier, Literal

DEFAULT_ROLE_NAME = "edgeos_ops_readonly"
APP_SCHEMAS: tuple[str, ...] = ("public",)
CONNECTION_LIMIT = 5
# CREATE/DROP POLICY take an ACCESS EXCLUSIVE lock on each RLS table. Waiting
# for it would queue every app query behind this script, so give up quickly
# and let the operator retry instead.
APPLY_LOCK_TIMEOUT = "3s"
MIN_PASSWORD_LENGTH = 24

# Applied with ALTER ROLE ... SET, so they are the defaults of every session.
# default_transaction_read_only is defense in depth only: a session can turn it
# off, which is why the real guarantee is the privilege set.
ROLE_SETTINGS: dict[str, str] = {
    "default_transaction_read_only": "on",
    "statement_timeout": "30s",
    "lock_timeout": "2s",
    "idle_in_transaction_session_timeout": "1min",
}

# SECURITY DEFINER functions the role may execute. The tenant isolation
# policies call app_effective_tenant_id(), so in ``policies`` mode the role
# must be able to evaluate it; it only returns a tenant id (NULL for this role).
ALLOWED_SECURITY_DEFINER_FUNCTIONS = frozenset({"public.app_effective_tenant_id"})

_ROLE_NAME_RE = re.compile(r"^[a-z][a-z0-9_]{2,47}$")
_SYSTEM_SCHEMA_FILTER = "n.nspname !~ '^pg_' AND n.nspname <> 'information_schema'"
_FORBIDDEN_TABLE_PRIVILEGES = (
    "INSERT",
    "UPDATE",
    "DELETE",
    "TRUNCATE",
    "REFERENCES",
    "TRIGGER",
)


class RlsMode(StrEnum):
    AUTO = "auto"
    BYPASSRLS = "bypassrls"
    POLICIES = "policies"


class OpsRoleError(RuntimeError):
    """Raised when the role cannot be applied safely; the transaction is rolled back."""


@dataclass
class VerifyReport:
    problems: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    readable_tables: int = 0
    rls_mode: str = ""

    @property
    def ok(self) -> bool:
        return not self.problems


def validate_role_name(role: str) -> None:
    if not _ROLE_NAME_RE.fullmatch(role):
        raise OpsRoleError(
            f"Invalid role name {role!r}: use 3-48 chars of [a-z0-9_], starting with a letter"
        )
    if role.startswith("usr_") or role in {"tenant_role", "tenant_viewer_role"}:
        raise OpsRoleError(f"Role name {role!r} collides with tenant roles")


def validate_password(password: str) -> None:
    if len(password) < MIN_PASSWORD_LENGTH:
        raise OpsRoleError(
            f"Password must be at least {MIN_PASSWORD_LENGTH} characters"
        )


def policy_name(role: str) -> str:
    return f"{role}_select"


def _exec(conn: psycopg.Connection, query: Composable | str, params=None) -> None:
    conn.execute(query, params)


def _rows(conn: psycopg.Connection, query: str, params=None) -> list[tuple]:
    return conn.execute(query, params).fetchall()


def _role_attrs(conn: psycopg.Connection, role: str) -> dict | None:
    row = conn.execute(
        """
        SELECT rolsuper, rolinherit, rolcreaterole, rolcreatedb, rolcanlogin,
               rolreplication, rolbypassrls, rolconnlimit, rolconfig, oid
        FROM pg_roles WHERE rolname = %s
        """,
        (role,),
    ).fetchone()
    if row is None:
        return None
    keys = (
        "super",
        "inherit",
        "createrole",
        "createdb",
        "login",
        "replication",
        "bypassrls",
        "connlimit",
        "config",
        "oid",
    )
    return dict(zip(keys, row, strict=True))


def resolve_rls_mode(conn: psycopg.Connection, mode: RlsMode) -> RlsMode:
    """``auto`` picks BYPASSRLS when the connected user is allowed to grant it."""
    if mode is not RlsMode.AUTO:
        return mode
    is_super, has_bypass = conn.execute(
        "SELECT rolsuper, rolbypassrls FROM pg_roles WHERE rolname = current_user"
    ).fetchone()
    if is_super or (conn.info.server_version >= 160000 and has_bypass):
        return RlsMode.BYPASSRLS
    return RlsMode.POLICIES


def _scram_verifier(conn: psycopg.Connection, role: str, password: str) -> str:
    return conn.pgconn.encrypt_password(
        password.encode(), role.encode(), b"scram-sha-256"
    ).decode()


def _rls_tables(conn: psycopg.Connection) -> list[tuple[str, str]]:
    return _rows(
        conn,
        """
        SELECT n.nspname, c.relname
        FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
        WHERE c.relkind IN ('r', 'p') AND c.relrowsecurity
          AND n.nspname = ANY(%s)
        ORDER BY 1, 2
        """,
        (list(APP_SCHEMAS),),
    )


@contextmanager
def _transaction(conn: psycopg.Connection) -> Iterator[None]:
    """Transaction that fails fast instead of blocking app traffic on locks."""
    with conn.transaction():
        conn.execute(
            SQL("SET LOCAL lock_timeout = {}").format(Literal(APPLY_LOCK_TIMEOUT))
        )
        yield


def _drop_role_policies(conn: psycopg.Connection, role: str) -> None:
    for schema, table in _rows(
        conn,
        """
        SELECT schemaname, tablename FROM pg_policies
        WHERE policyname = %s AND schemaname = ANY(%s)
        """,
        (policy_name(role), list(APP_SCHEMAS)),
    ):
        _exec(
            conn,
            SQL("DROP POLICY IF EXISTS {} ON {}.{}").format(
                Identifier(policy_name(role)), Identifier(schema), Identifier(table)
            ),
        )


def _revoke_memberships(conn: psycopg.Connection, role: str) -> None:
    for (granted,) in _rows(
        conn,
        """
        SELECT g.rolname FROM pg_auth_members m
        JOIN pg_roles g ON g.oid = m.roleid
        JOIN pg_roles u ON u.oid = m.member
        WHERE u.rolname = %s
        """,
        (role,),
    ):
        _exec(
            conn,
            SQL("REVOKE {} FROM {}").format(Identifier(granted), Identifier(role)),
        )


def _revoke_schema_privileges(conn: psycopg.Connection, role: str) -> None:
    r = Identifier(role)
    for schema in APP_SCHEMAS:
        s = Identifier(schema)
        _exec(conn, SQL("REVOKE ALL ON ALL TABLES IN SCHEMA {} FROM {}").format(s, r))
        _exec(
            conn, SQL("REVOKE ALL ON ALL SEQUENCES IN SCHEMA {} FROM {}").format(s, r)
        )
        _exec(
            conn, SQL("REVOKE ALL ON ALL FUNCTIONS IN SCHEMA {} FROM {}").format(s, r)
        )
        _exec(conn, SQL("REVOKE ALL ON SCHEMA {} FROM {}").format(s, r))
        _exec(
            conn,
            SQL(
                "ALTER DEFAULT PRIVILEGES IN SCHEMA {} REVOKE ALL ON TABLES FROM {}"
            ).format(s, r),
        )


def apply_role(
    conn: psycopg.Connection,
    role: str,
    password: str,
    *,
    rls_mode: RlsMode = RlsMode.AUTO,
    valid_until: str | None = None,
) -> VerifyReport:
    """Create the role or converge an existing one (also rotates the password).

    Runs in a single transaction and verifies the result before committing.
    """
    validate_role_name(role)
    validate_password(password)
    r = Identifier(role)

    with _transaction(conn):
        mode = resolve_rls_mode(conn, rls_mode)
        bypass = mode is RlsMode.BYPASSRLS
        verifier = Literal(_scram_verifier(conn, role, password))
        attrs = _role_attrs(conn, role)

        if attrs is None:
            _exec(
                conn,
                SQL(
                    "CREATE ROLE {} WITH LOGIN NOINHERIT NOSUPERUSER NOCREATEDB "
                    "NOCREATEROLE NOREPLICATION {} CONNECTION LIMIT {} PASSWORD {}"
                ).format(
                    r,
                    SQL("BYPASSRLS" if bypass else "NOBYPASSRLS"),
                    Literal(CONNECTION_LIMIT),
                    verifier,
                ),
            )
        else:
            is_tenant_user = (
                conn.execute(
                    "SELECT to_regclass('public.tenant_credentials') IS NOT NULL"
                ).fetchone()[0]
                and conn.execute(
                    "SELECT 1 FROM public.tenant_credentials WHERE db_username = %s",
                    (role,),
                ).fetchone()
            )
            if is_tenant_user:
                raise OpsRoleError(
                    f"{role!r} is a tenant credential, refusing to alter it"
                )
            if role == conn.info.user:
                raise OpsRoleError("Refusing to alter the role this script connects as")
            if attrs["super"] or attrs["createrole"] or attrs["createdb"]:
                raise OpsRoleError(
                    f"{role!r} already exists with elevated attributes; "
                    "drop or fix it manually before running apply"
                )
            # Only attributes a non-superuser CREATEROLE holder may set; the
            # rest are asserted by verify_role.
            _exec(
                conn,
                SQL(
                    "ALTER ROLE {} WITH LOGIN NOINHERIT CONNECTION LIMIT {} PASSWORD {}"
                ).format(r, Literal(CONNECTION_LIMIT), verifier),
            )
            if attrs["bypassrls"] != bypass:
                _exec(
                    conn,
                    SQL("ALTER ROLE {} WITH {}").format(
                        r, SQL("BYPASSRLS" if bypass else "NOBYPASSRLS")
                    ),
                )

        _exec(
            conn,
            SQL("ALTER ROLE {} VALID UNTIL {}").format(
                r, Literal(valid_until or "infinity")
            ),
        )
        for name, value in ROLE_SETTINGS.items():
            _exec(
                conn,
                SQL("ALTER ROLE {} SET {} = {}").format(
                    r, Identifier(name), Literal(value)
                ),
            )

        # Start from a clean slate so reruns converge to exactly this set.
        _revoke_memberships(conn, role)
        _revoke_schema_privileges(conn, role)

        database = Identifier(conn.info.dbname)
        _exec(conn, SQL("REVOKE ALL ON DATABASE {} FROM {}").format(database, r))
        _exec(conn, SQL("GRANT CONNECT ON DATABASE {} TO {}").format(database, r))

        for schema in APP_SCHEMAS:
            s = Identifier(schema)
            _exec(conn, SQL("GRANT USAGE ON SCHEMA {} TO {}").format(s, r))
            # Tables, views, materialized views and foreign tables.
            _exec(
                conn, SQL("GRANT SELECT ON ALL TABLES IN SCHEMA {} TO {}").format(s, r)
            )
            # Future tables created by the role running this script (the
            # migrations user) are readable without another apply.
            _exec(
                conn,
                SQL(
                    "ALTER DEFAULT PRIVILEGES IN SCHEMA {} GRANT SELECT ON TABLES TO {}"
                ).format(s, r),
            )

        if bypass:
            _drop_role_policies(conn, role)
        else:
            # Only add missing policies: each CREATE POLICY locks its table, so
            # a rerun (e.g. a password rotation) should not touch the others.
            existing = set(
                _rows(
                    conn,
                    "SELECT schemaname, tablename FROM pg_policies WHERE policyname = %s",
                    (policy_name(role),),
                )
            )
            for schema, table in _rls_tables(conn):
                if (schema, table) in existing:
                    continue
                _exec(
                    conn,
                    SQL(
                        "CREATE POLICY {} ON {}.{} AS PERMISSIVE FOR SELECT TO {} USING (true)"
                    ).format(
                        Identifier(policy_name(role)),
                        Identifier(schema),
                        Identifier(table),
                        r,
                    ),
                )
            has_fn = conn.execute(
                "SELECT to_regprocedure('public.app_effective_tenant_id()') IS NOT NULL"
            ).fetchone()[0]
            if has_fn:
                _exec(
                    conn,
                    SQL(
                        "GRANT EXECUTE ON FUNCTION public.app_effective_tenant_id() TO {}"
                    ).format(r),
                )

        report = verify_role(conn, role)
        if not report.ok:
            raise OpsRoleError(
                "Verification failed, nothing was changed:\n- "
                + "\n- ".join(report.problems)
            )
        return report


def verify_role(conn: psycopg.Connection, role: str) -> VerifyReport:
    """Read-only audit of what the role can do. Problems block an apply."""
    validate_role_name(role)
    report = VerifyReport()
    attrs = _role_attrs(conn, role)
    if attrs is None:
        report.problems.append(f"Role {role!r} does not exist")
        return report

    for attr in ("super", "createrole", "createdb", "replication", "inherit"):
        if attrs[attr]:
            report.problems.append(f"Role has {attr.upper()}")
    report.rls_mode = (
        RlsMode.BYPASSRLS.value if attrs["bypassrls"] else RlsMode.POLICIES.value
    )
    if not attrs["login"]:
        report.warnings.append("Role is NOLOGIN (disabled)")

    config = dict(item.split("=", 1) for item in (attrs["config"] or []))
    for name, value in ROLE_SETTINGS.items():
        if config.get(name) != value:
            report.problems.append(
                f"Role setting {name} is {config.get(name)!r}, expected {value!r}"
            )

    memberships = _rows(
        conn,
        "SELECT g.rolname FROM pg_auth_members m JOIN pg_roles g ON g.oid = m.roleid "
        "WHERE m.member = %s",
        (attrs["oid"],),
    )
    for (granted,) in memberships:
        report.problems.append(f"Role is a member of {granted}")

    if conn.execute(
        "SELECT has_database_privilege(%s, current_database(), 'CREATE')", (role,)
    ).fetchone()[0]:
        report.problems.append("Role can CREATE schemas in the database")

    for (schema,) in _rows(
        conn,
        f"SELECT n.nspname FROM pg_namespace n WHERE {_SYSTEM_SCHEMA_FILTER} "
        "AND has_schema_privilege(%s, n.oid, 'CREATE')",
        (role,),
    ):
        report.problems.append(
            f"Role can CREATE in schema {schema} (on PG<15 run "
            f"REVOKE CREATE ON SCHEMA {schema} FROM PUBLIC)"
        )

    privilege_checks = " OR ".join(
        f"has_table_privilege(%(role)s, c.oid, '{p}')"
        for p in _FORBIDDEN_TABLE_PRIVILEGES
    )
    if conn.info.server_version >= 170000:
        privilege_checks += " OR has_table_privilege(%(role)s, c.oid, 'MAINTAIN')"
    for schema, table in _rows(
        conn,
        f"""
        SELECT n.nspname, c.relname
        FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
        WHERE c.relkind IN ('r', 'p', 'v', 'm', 'f') AND {_SYSTEM_SCHEMA_FILTER}
          AND ({privilege_checks})
        ORDER BY 1, 2
        """,
        {"role": role},
    ):
        report.problems.append(f"Role has a write privilege on {schema}.{table}")

    for schema, seq in _rows(
        conn,
        f"""
        SELECT n.nspname, c.relname
        FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
        WHERE c.relkind = 'S' AND {_SYSTEM_SCHEMA_FILTER}
          AND (has_sequence_privilege(%(role)s, c.oid, 'USAGE')
               OR has_sequence_privilege(%(role)s, c.oid, 'UPDATE'))
        """,
        {"role": role},
    ):
        report.problems.append(f"Role can advance sequence {schema}.{seq}")

    for (fn,) in _rows(
        conn,
        f"""
        SELECT n.nspname || '.' || p.proname
        FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace
        WHERE p.prosecdef AND {_SYSTEM_SCHEMA_FILTER}
          AND has_function_privilege(%s, p.oid, 'EXECUTE')
        """,
        (role,),
    ):
        if fn not in ALLOWED_SECURITY_DEFINER_FUNCTIONS:
            report.problems.append(f"Role can execute SECURITY DEFINER function {fn}")

    unreadable = _rows(
        conn,
        """
        SELECT n.nspname, c.relname
        FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
        WHERE c.relkind IN ('r', 'p', 'v', 'm', 'f') AND n.nspname = ANY(%s)
          AND NOT has_table_privilege(%s, c.oid, 'SELECT')
        ORDER BY 1, 2
        """,
        (list(APP_SCHEMAS), role),
    )
    for schema, table in unreadable:
        report.warnings.append(
            f"No SELECT on {schema}.{table} (not owned by the user that ran apply?)"
        )
    report.readable_tables = conn.execute(
        """
        SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
        WHERE c.relkind IN ('r', 'p', 'v', 'm', 'f') AND n.nspname = ANY(%s)
          AND has_table_privilege(%s, c.oid, 'SELECT')
        """,
        (list(APP_SCHEMAS), role),
    ).fetchone()[0]

    if not attrs["bypassrls"]:
        covered = {
            (s, t)
            for s, t in _rows(
                conn,
                "SELECT schemaname, tablename FROM pg_policies WHERE policyname = %s",
                (policy_name(role),),
            )
        }
        for schema, table in _rls_tables(conn):
            if (schema, table) not in covered:
                report.warnings.append(
                    f"{schema}.{table} has RLS but no {policy_name(role)} policy: "
                    "queries return no rows until apply runs again"
                )
    return report


def _terminate_sessions(conn: psycopg.Connection, role: str) -> int:
    try:
        with conn.transaction():
            rows = _rows(
                conn,
                "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE usename = %s",
                (role,),
            )
    except psycopg.Error:
        return -1
    return sum(1 for (ok,) in rows if ok)


def disable_role(conn: psycopg.Connection, role: str) -> int:
    """Kill switch: NOLOGIN plus terminating open sessions. Undo with apply.

    Returns the number of terminated sessions, or -1 if terminating failed.
    """
    validate_role_name(role)
    with _transaction(conn):
        if _role_attrs(conn, role) is None:
            raise OpsRoleError(f"Role {role!r} does not exist")
        _exec(conn, SQL("ALTER ROLE {} NOLOGIN").format(Identifier(role)))
    return _terminate_sessions(conn, role)


def revoke_role(conn: psycopg.Connection, role: str) -> int:
    """Disable the role, revoke everything it was granted and drop it."""
    terminated = disable_role(conn, role)
    r = Identifier(role)
    with _transaction(conn):
        _drop_role_policies(conn, role)
        _revoke_memberships(conn, role)
        _revoke_schema_privileges(conn, role)
        _exec(
            conn,
            SQL("REVOKE ALL ON DATABASE {} FROM {}").format(
                Identifier(conn.info.dbname), r
            ),
        )
        _exec(conn, SQL("DROP ROLE {}").format(r))
    return terminated
