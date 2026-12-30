"""Operator commands for administrator accounts.

    uv run python -m app.cli <command> --operator NAME

Everything else is typed at prompts, so no password or phone number appears in
process arguments or shell history. Passwords are read with getpass. A grant is
printed once, to the terminal only.
"""

import argparse
import getpass
import sys
import warnings

from pydantic import ValidationError
from sqlalchemy.exc import SQLAlchemyError

from app.core.database import SessionLocal
from app.modules.users import admin_ops
from app.modules.users.phone import normalize_phone_number
from app.modules.users.schemas import UserRegister

COMMANDS = {
    "create-admin": "Create a new administrator account.",
    "issue-enrollment-grant": "Issue a 15-minute MFA enrollment grant.",
    "reset-admin-mfa": "Remove MFA, revoke all access and issue a new grant.",
    "reset-admin-password": "Set a new password and revoke all access.",
}


class _Parser(argparse.ArgumentParser):
    def error(self, message: str):
        # argparse would repeat rejected arguments, which may include a secret.
        self.print_usage(sys.stderr)
        self.exit(2, "Invalid arguments. Do not pass secrets on the command line.\n")


def _build_parser() -> argparse.ArgumentParser:
    parser = _Parser(prog="python -m app.cli", allow_abbrev=False)
    subparsers = parser.add_subparsers(
        dest="command", required=True, parser_class=_Parser
    )
    for name, description in COMMANDS.items():
        command = subparsers.add_parser(name, help=description, allow_abbrev=False)
        command.add_argument(
            "--operator", required=True, help="your name, for the audit log"
        )
    return parser


def _read_password() -> str:
    with warnings.catch_warnings():
        # Fail instead of falling back to visible input.
        warnings.simplefilter("error", getpass.GetPassWarning)
        password = getpass.getpass("Password: ")
        if password != getpass.getpass("Repeat password: "):
            raise admin_ops.AdminOperationError("The passwords do not match.")
    return password


def _read_phone() -> str:
    try:
        return normalize_phone_number(input("Phone number: ").strip())
    except ValueError as exc:
        raise admin_ops.AdminOperationError(str(exc)) from None


def _confirm(question: str) -> None:
    if input(f"{question} Type yes to continue: ").strip() != "yes":
        raise admin_ops.AdminOperationError("Cancelled. Nothing was changed.")


def _show_grant(token: str) -> None:
    print("Enrollment grant (shown once, valid for 15 minutes):")
    print(token)


def _run(command: str, operator: str) -> None:
    with SessionLocal() as db:
        if command == "create-admin":
            full_name = input("Full name: ")
            phone_number = _read_phone()
            admin_data = UserRegister(
                full_name=full_name,
                phone_number=phone_number,
                password=_read_password(),
            )
            admin_ops.create_admin(db, admin_data=admin_data, operator=operator)
            print("Administrator created. MFA is not yet enrolled.")
            return

        phone_number = _read_phone()

        if command == "issue-enrollment-grant":
            _confirm("This replaces any earlier grant.")
            _show_grant(
                admin_ops.issue_enrollment_grant(
                    db, phone_number=phone_number, operator=operator
                )
            )
        elif command == "reset-admin-mfa":
            _confirm("This removes MFA and signs the administrator out.")
            token = admin_ops.reset_admin_mfa(
                db, phone_number=phone_number, operator=operator
            )
            print("MFA reset.")
            if token is None:
                print("The account is not active, so no grant was issued.")
            else:
                _show_grant(token)
        else:
            new_password = _read_password()
            _confirm("This signs the administrator out everywhere.")
            admin_ops.reset_admin_password(
                db,
                phone_number=phone_number,
                new_password=new_password,
                operator=operator,
            )
            print("Password reset.")


def main(argv: list[str] | None = None) -> int:
    arguments = _build_parser().parse_args(argv)

    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        print("Run this in an interactive terminal.", file=sys.stderr)
        return 2

    try:
        _run(arguments.command, arguments.operator)
    except admin_ops.AdminOperationError as exc:
        print(exc, file=sys.stderr)
        return 1
    except ValidationError as exc:
        # Messages only: the full error text includes the submitted values.
        for error in exc.errors():
            print(f"{error['loc'][-1]}: {error['msg']}", file=sys.stderr)
        return 1
    except SQLAlchemyError as exc:
        # The traceback would include statement parameters such as hashes.
        print(
            f"Database error ({type(exc).__name__}). Check before retrying.",
            file=sys.stderr,
        )
        return 1
    except getpass.GetPassWarning:
        print("Cannot read a password without echoing it.", file=sys.stderr)
        return 2
    except (KeyboardInterrupt, EOFError):
        print("\nCancelled.", file=sys.stderr)
        return 1

    return 0


if __name__ == "__main__":
    sys.exit(main())
