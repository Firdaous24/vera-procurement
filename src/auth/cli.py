"""Command-line account bootstrap and recovery.

    python -m src.auth.cli create-admin --email you@example.com --name "Your Name"
    python -m src.auth.cli reset-password --email you@example.com

Both commands print a temporary password that must be changed at first sign-in.
"""

from __future__ import annotations

import argparse
import sys

from src.auth.accounts import AccountNotFoundError, AccountService, AccountValidationError
from src.auth.dependencies import get_account_service
from src.auth.models import EVARole
from src.auth.repository import DuplicateUserError


def main(argv: list[str] | None = None, service: AccountService | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m src.auth.cli")
    commands = parser.add_subparsers(dest="command", required=True)
    create = commands.add_parser("create-admin", help="create the first administrator")
    create.add_argument("--email", required=True)
    create.add_argument("--name", required=True)
    reset = commands.add_parser("reset-password", help="recover an existing account")
    reset.add_argument("--email", required=True)
    arguments = parser.parse_args(argv)
    accounts = service or get_account_service()

    try:
        if arguments.command == "create-admin":
            if accounts.has_active_admin():
                print(
                    "An active administrator already exists. Create other accounts "
                    "from the Users page.",
                    file=sys.stderr,
                )
                return 1
            user, password = accounts.create_user(
                email=arguments.email,
                display_name=arguments.name,
                roles=[EVARole.ADMIN.value],
                actor_user_id=None,
            )
        else:
            user = accounts.get_user_by_email(arguments.email)
            password = accounts.reset_password(user.user_id, actor_user_id=None)
    except AccountNotFoundError:
        print("No account uses this email.", file=sys.stderr)
        return 1
    except (AccountValidationError, DuplicateUserError) as exc:
        print(str(exc), file=sys.stderr)
        return 1

    print(f"Account: {user.email}")
    print(f"Temporary password (shown once): {password}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
