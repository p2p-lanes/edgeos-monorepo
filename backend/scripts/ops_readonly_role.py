"""Manage the read-only Postgres login role used by the EdgeOS Ops assistant.

Connects with the backend's own POSTGRES_* settings (the migrations user).
Runbook: backend/docs/ops-readonly-role.md

Usage (from backend/):
  uv run python scripts/ops_readonly_role.py apply [--password-stdin] [--rls-mode auto|bypassrls|policies] [--valid-until 2027-06-30]
  uv run python scripts/ops_readonly_role.py check
  uv run python scripts/ops_readonly_role.py disable
  uv run python scripts/ops_readonly_role.py revoke --yes

The password for ``apply`` comes from OPS_DB_PASSWORD or, with
--password-stdin, from the first line of stdin. The role name defaults to
OPS_DB_ROLE or edgeos_ops_readonly.
"""

import argparse
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import psycopg  # noqa: E402
from loguru import logger  # noqa: E402

from app.core.ops_readonly_role import (  # noqa: E402
    DEFAULT_ROLE_NAME,
    OpsRoleError,
    RlsMode,
    VerifyReport,
    apply_role,
    disable_role,
    revoke_role,
    verify_role,
)


def _connect() -> psycopg.Connection:
    from app.core.config import settings

    dsn = str(settings.SQLALCHEMY_DATABASE_URI).replace(
        "postgresql+psycopg://", "postgresql://", 1
    )
    return psycopg.connect(dsn, autocommit=True, application_name="ops_readonly_role")


def _read_password(from_stdin: bool) -> str:
    if from_stdin:
        password = sys.stdin.readline().rstrip("\r\n")
    else:
        password = os.environ.get("OPS_DB_PASSWORD", "")
    if not password:
        raise OpsRoleError(
            "Set OPS_DB_PASSWORD or pass the password with --password-stdin"
        )
    return password


def _log_report(role: str, report: VerifyReport) -> None:
    for warning in report.warnings:
        logger.warning(warning)
    for problem in report.problems:
        logger.error(problem)
    logger.info(
        "{}: {} readable tables, RLS mode {}, {}",
        role,
        report.readable_tables,
        report.rls_mode,
        "OK" if report.ok else f"{len(report.problems)} problem(s)",
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument(
        "--role", default=os.environ.get("OPS_DB_ROLE", DEFAULT_ROLE_NAME)
    )
    sub = parser.add_subparsers(dest="command", required=True)

    apply_p = sub.add_parser("apply", help="Create, converge or rotate the password")
    apply_p.add_argument("--password-stdin", action="store_true")
    apply_p.add_argument(
        "--rls-mode", type=RlsMode, choices=list(RlsMode), default=RlsMode.AUTO
    )
    apply_p.add_argument(
        "--valid-until", help="Password expiry, e.g. 2027-06-30 (default: none)"
    )
    sub.add_parser("check", help="Audit the role's privileges (read-only)")
    sub.add_parser("disable", help="NOLOGIN and terminate open sessions")
    revoke_p = sub.add_parser("revoke", help="Revoke everything and drop the role")
    revoke_p.add_argument("--yes", action="store_true", help="Confirm the drop")

    args = parser.parse_args()
    role: str = args.role

    try:
        if args.command == "revoke" and not args.yes:
            raise OpsRoleError("revoke drops the role; rerun with --yes to confirm")
        password = (
            _read_password(args.password_stdin) if args.command == "apply" else None
        )
        with _connect() as conn:
            if args.command == "apply":
                assert password is not None
                report = apply_role(
                    conn,
                    role,
                    password,
                    rls_mode=args.rls_mode,
                    valid_until=args.valid_until,
                )
                _log_report(role, report)
                logger.info("Applied {}", role)
            elif args.command == "check":
                report = verify_role(conn, role)
                _log_report(role, report)
                return 0 if report.ok else 1
            elif args.command == "disable":
                terminated = disable_role(conn, role)
                logger.info("Disabled {} (terminated sessions: {})", role, terminated)
            else:
                terminated = revoke_role(conn, role)
                logger.info("Dropped {} (terminated sessions: {})", role, terminated)
    except (OpsRoleError, psycopg.Error) as exc:
        logger.error("{}", exc)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
