"""The EdgeOS Ops read-only role can read every app table and write nothing."""

import uuid
from collections.abc import Generator
from urllib.parse import urlsplit, urlunsplit

import psycopg
import pytest

from app.api.tenant.models import Tenants
from app.core.ops_readonly_role import (
    ROLE_SETTINGS,
    OpsRoleError,
    RlsMode,
    apply_role,
    disable_role,
    policy_name,
    revoke_role,
    verify_role,
)

PASSWORD = "correct-horse-battery-staple-0001"


def _plain_dsn(url: str) -> str:
    return url.replace("postgresql+psycopg://", "postgresql://", 1)


def _role_dsn(url: str, role: str, password: str) -> str:
    parts = urlsplit(_plain_dsn(url))
    host = parts.hostname
    netloc = f"{role}:{password}@{host}:{parts.port}"
    return urlunsplit(parts._replace(netloc=netloc))


@pytest.fixture(autouse=True)
def _release_shared_session(db, tenant_a: Tenants, tenant_b: Tenants) -> None:
    """End the shared session's transaction so CREATE POLICY gets its lock."""
    del tenant_a, tenant_b  # seeded so there are rows in two tenants
    db.rollback()


@pytest.fixture
def admin_conn(test_engine, test_connection_url) -> Generator[psycopg.Connection]:
    del test_engine  # runs the migrations
    with psycopg.connect(_plain_dsn(test_connection_url), autocommit=True) as conn:
        yield conn


@pytest.fixture
def role(db, admin_conn: psycopg.Connection) -> Generator[str]:
    name = f"ops_ro_{uuid.uuid4().hex[:8]}"
    yield name
    db.rollback()  # reading expired ORM attributes reopened a transaction
    exists = admin_conn.execute(
        "SELECT 1 FROM pg_roles WHERE rolname = %s", (name,)
    ).fetchone()
    if exists:
        revoke_role(admin_conn, name)


def _count(conn: psycopg.Connection, table: str) -> int:
    return conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0]


def _assert_cannot_write(ops: psycopg.Connection) -> None:
    statements = [
        "INSERT INTO tenants (id, name, slug, deleted) VALUES (gen_random_uuid(), 'x', 'x', false)",
        "UPDATE tenants SET name = name",
        "DELETE FROM applications",
        "TRUNCATE payments",
        "CREATE TABLE ops_should_not_exist (id int)",
        "CREATE SCHEMA ops_should_not_exist",
    ]
    # Even with the session-level read-only default switched off, privileges
    # alone must block every write.
    ops.execute("SET default_transaction_read_only = off")
    for statement in statements:
        with pytest.raises(psycopg.Error):
            with ops.transaction():
                ops.execute(statement)


@pytest.mark.parametrize("mode", [RlsMode.BYPASSRLS, RlsMode.POLICIES])
def test_role_reads_all_tenants_and_cannot_write(
    admin_conn, role, test_connection_url, tenant_a: Tenants, tenant_b: Tenants, mode
):
    report = apply_role(admin_conn, role, PASSWORD, rls_mode=mode)
    assert report.ok, report.problems
    assert report.rls_mode == mode.value
    assert report.readable_tables > 50

    with psycopg.connect(
        _role_dsn(test_connection_url, role, PASSWORD), autocommit=True
    ) as ops:
        # RLS tables return every tenant's rows, not zero.
        for table in ("tenants", "popups", "humans", "tenant_credentials"):
            assert _count(ops, table) == _count(admin_conn, table), table
        slugs = {row[0] for row in ops.execute("SELECT slug FROM tenants")}
        assert {tenant_a.slug, tenant_b.slug} <= slugs

        for name, value in ROLE_SETTINGS.items():
            assert ops.execute(f"SHOW {name}").fetchone()[0] == value
        _assert_cannot_write(ops)


def test_policies_mode_creates_policies_and_bypass_mode_removes_them(admin_conn, role):
    apply_role(admin_conn, role, PASSWORD, rls_mode=RlsMode.POLICIES)
    count_policies = "SELECT count(*) FROM pg_policies WHERE policyname = %s"
    assert admin_conn.execute(count_policies, (policy_name(role),)).fetchone()[0] > 10

    apply_role(admin_conn, role, PASSWORD, rls_mode=RlsMode.BYPASSRLS)
    assert admin_conn.execute(count_policies, (policy_name(role),)).fetchone()[0] == 0


def test_rerun_converges_and_check_flags_out_of_band_grants(admin_conn, role):
    apply_role(admin_conn, role, PASSWORD, rls_mode=RlsMode.BYPASSRLS)
    admin_conn.execute(f"GRANT INSERT ON popups TO {role}")
    admin_conn.execute(f"GRANT tenant_role TO {role}")

    report = verify_role(admin_conn, role)
    assert any("write privilege on public.popups" in p for p in report.problems)
    assert any("member of tenant_role" in p for p in report.problems)

    assert apply_role(admin_conn, role, PASSWORD, rls_mode=RlsMode.BYPASSRLS).ok
    assert verify_role(admin_conn, role).ok


def test_apply_rolls_back_when_verification_fails(admin_conn, role):
    admin_conn.execute("GRANT INSERT ON popups TO PUBLIC")
    try:
        with pytest.raises(OpsRoleError, match="Verification failed"):
            apply_role(admin_conn, role, PASSWORD, rls_mode=RlsMode.BYPASSRLS)
        assert (
            admin_conn.execute(
                "SELECT 1 FROM pg_roles WHERE rolname = %s", (role,)
            ).fetchone()
            is None
        )
    finally:
        admin_conn.execute("REVOKE INSERT ON popups FROM PUBLIC")


def test_future_tables_are_readable(admin_conn, role, test_connection_url):
    apply_role(admin_conn, role, PASSWORD, rls_mode=RlsMode.BYPASSRLS)
    table = f"ops_future_{uuid.uuid4().hex[:8]}"
    admin_conn.execute(f"CREATE TABLE {table} (id int)")
    try:
        with psycopg.connect(
            _role_dsn(test_connection_url, role, PASSWORD), autocommit=True
        ) as ops:
            assert _count(ops, table) == 0
    finally:
        admin_conn.execute(f"DROP TABLE {table}")


def test_password_rotation_disable_and_revoke(admin_conn, role, test_connection_url):
    apply_role(admin_conn, role, PASSWORD, rls_mode=RlsMode.BYPASSRLS)
    new_password = "rotated-password-xxxxxxxxxxxxxxxx"
    apply_role(admin_conn, role, new_password, rls_mode=RlsMode.BYPASSRLS)

    with pytest.raises(psycopg.OperationalError):
        psycopg.connect(_role_dsn(test_connection_url, role, PASSWORD)).close()
    psycopg.connect(_role_dsn(test_connection_url, role, new_password)).close()

    disable_role(admin_conn, role)
    with pytest.raises(psycopg.OperationalError):
        psycopg.connect(_role_dsn(test_connection_url, role, new_password)).close()

    revoke_role(admin_conn, role)
    assert (
        admin_conn.execute(
            "SELECT 1 FROM pg_roles WHERE rolname = %s", (role,)
        ).fetchone()
        is None
    )


@pytest.mark.parametrize(
    ("name", "password"),
    [("usr_deadbeef", PASSWORD), ("Bad-Name", PASSWORD), ("ops_ok", "short")],
)
def test_rejects_unsafe_input(admin_conn, name, password):
    with pytest.raises(OpsRoleError):
        apply_role(admin_conn, name, password)
