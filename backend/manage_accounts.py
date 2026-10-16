"""
Developer-only tool for privileged accounts (admin / auditor).

Admin and auditor accounts cannot be created through the app: registration only
makes normal users, and the API refuses to grant privileged roles. This script,
run by the developer with direct database access, is the only way to create
them or reset their passwords. Passwords are typed at a hidden prompt and are
never printed or written to disk.

Usage (from the backend/ folder):
    python manage_accounts.py list
    python manage_accounts.py set-admin   admin@vault.com
    python manage_accounts.py set-auditor auditor@vault.com
    python manage_accounts.py set-admin   admin@vault.com --env-file .env.tidb   # production DB

`set-*` creates the account if it doesn't exist, otherwise resets its password
(and role), unlocks it and clears failed login attempts.
"""
import argparse
import getpass
import os
import sys

sys.path.append(os.path.dirname(os.path.abspath(__file__)))


def load_env(env_file):
    from dotenv import load_dotenv
    if env_file:
        if not os.path.exists(env_file):
            sys.exit(f"[ERROR] env file not found: {env_file}")
        # Explicit file wins over backend/.env for the DB connection
        load_dotenv(env_file, override=True)
    load_dotenv()


def prompt_password() -> str:
    from utils.validation import validate_password_strength
    while True:
        pw = getpass.getpass("New password (hidden): ")
        ok, msg = validate_password_strength(pw)
        if not ok:
            print(f"  {msg}. Try again.")
            continue
        if len(pw) < 12:
            print("  Use at least 12 characters for privileged accounts. Try again.")
            continue
        if getpass.getpass("Repeat password: ") != pw:
            print("  Passwords don't match. Try again.")
            continue
        return pw


def cmd_list(_args):
    from db.session import PIISessionLocal
    from db.pii_db import User, UserRole
    db = PIISessionLocal()
    try:
        users = db.query(User).filter(User.role.in_([UserRole.ADMIN, UserRole.AUDITOR])).order_by(User.role).all()
        if not users:
            print("No admin or auditor accounts.")
        for u in users:
            state = "active" if u.is_active else "inactive"
            print(f"{u.role.value:8} {u.email:35} {state}")
    finally:
        db.close()


def cmd_set(args, role_name: str):
    from db.session import PIISessionLocal
    from db.pii_db import User, UserRole
    from utils.jwt_handler import get_password_hash
    from utils.validation import validate_email_format

    role = UserRole(role_name)
    email = args.email.strip().lower()
    if not validate_email_format(email):
        sys.exit(f"[ERROR] invalid email: {email}")

    db = PIISessionLocal()
    try:
        user = db.query(User).filter(User.email == email).first()
        if user and user.role == UserRole.USER and not args.promote:
            sys.exit(
                f"[ERROR] {email} is an existing normal user. Re-run with --promote "
                f"if you really want to make it {role_name}."
            )

        print(f"{'Resetting' if user else 'Creating'} {role_name} account {email}")
        password = prompt_password()

        if not user:
            user = User(email=email, username=args.name or role_name.capitalize(), role=role)
            db.add(user)
        user.role = role
        user.hashed_password = get_password_hash(password)
        user.is_active = True
        user.is_locked = False
        user.failed_login_attempts = 0
        user.locked_until = None
        db.commit()
        print(f"[OK] {role_name} {email} is ready. Share the password only through a secure channel.")
    finally:
        db.close()


def main():
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--env-file", help="Load DB settings from this file (e.g. .env.tidb for production)")

    parser = argparse.ArgumentParser(description="Developer-only admin/auditor account management")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("list", parents=[common], help="List admin and auditor accounts")
    for role_name in ("admin", "auditor"):
        p = sub.add_parser(f"set-{role_name}", parents=[common], help=f"Create or reset an {role_name} account")
        p.add_argument("email")
        p.add_argument("--name", help="Display name for a new account")
        p.add_argument("--promote", action="store_true", help="Allow converting an existing normal user")

    args = parser.parse_args()
    load_env(args.env_file)

    if args.command == "list":
        cmd_list(args)
    else:
        cmd_set(args, args.command.split("-", 1)[1])


if __name__ == "__main__":
    main()
