"""
Re-wrap every data key from an old master key to a new one (master key rotation).

Each record/file has its own data key (DEK), stored wrapped (encrypted) by the
master key. Rotating the master key only needs every wrapped DEK to be
unwrapped with the old master and re-wrapped with the new one; the encrypted
records themselves are untouched.

Safe by design:
  - keys already wrapped by the NEW master are skipped, so it can be re-run
    (e.g. for records created while the server was still on the old key)
  - every key is verified before anything is written, and all changes are
    committed in one transaction; if any key can't be unwrapped, nothing changes

Usage (from backend/):
    python rotate_master_key.py --old-env .env.oldmaster --new-env .env.master --db-env .env.tidb --dry-run
    python rotate_master_key.py --old-env .env.oldmaster --new-env .env.master --db-env .env.tidb

The old/new env files must contain OLD_MASTER_ENCRYPTION_KEY / MASTER_ENCRYPTION_KEY.
"""
import argparse
import os
import sys

sys.path.append(os.path.dirname(os.path.abspath(__file__)))


def read_key(path: str, var: str) -> bytes:
    from dotenv import dotenv_values
    value = (dotenv_values(path).get(var) or "").strip()
    if len(value) != 64:
        sys.exit(f"[ERROR] {var} in {path} must be 64 hex characters")
    try:
        return bytes.fromhex(value)
    except ValueError:
        sys.exit(f"[ERROR] {var} in {path} is not valid hex")


def main():
    parser = argparse.ArgumentParser(description="Rotate the master key that wraps all data keys")
    parser.add_argument("--old-env", required=True, help="File with OLD_MASTER_ENCRYPTION_KEY")
    parser.add_argument("--new-env", required=True, help="File with MASTER_ENCRYPTION_KEY (the new key)")
    parser.add_argument("--db-env", help="File with MYSQL_* settings (e.g. .env.tidb for production)")
    parser.add_argument("--dry-run", action="store_true", help="Check every key but write nothing")
    args = parser.parse_args()

    old_master = read_key(args.old_env, "OLD_MASTER_ENCRYPTION_KEY")
    new_master = read_key(args.new_env, "MASTER_ENCRYPTION_KEY")
    if old_master == new_master:
        sys.exit("[ERROR] old and new master keys are identical")

    from dotenv import load_dotenv
    if args.db_env:
        load_dotenv(args.db_env, override=True)
    load_dotenv()

    from db.session import KeysSessionLocal
    from db.key_db import FieldKey
    from utils.key_management import wrap_key, unwrap_key

    db = KeysSessionLocal()
    try:
        keys = db.query(FieldKey).all()
        to_rotate, already_new, failed = [], 0, []
        for fk in keys:
            wrapped = bytes.fromhex(fk.wrapped_key)
            try:
                unwrap_key(wrapped, new_master)
                already_new += 1
                continue
            except Exception:
                pass
            try:
                dek = unwrap_key(wrapped, old_master)
            except Exception:
                failed.append(fk.key_id)
                continue
            rewrapped = wrap_key(dek, new_master)
            # Verify the round trip before accepting it
            if unwrap_key(rewrapped, new_master) != dek:
                failed.append(fk.key_id)
                continue
            to_rotate.append((fk, rewrapped.hex()))

        print(f"keys total: {len(keys)} | to rotate: {len(to_rotate)} | already on new key: {already_new} | "
              f"unreadable with either key: {len(failed)}")
        if failed:
            sys.exit(f"[ABORT] {len(failed)} key(s) could not be unwrapped with the old or new master key. "
                     f"Nothing was changed. Check that the OLD key is the one the server used.")
        if args.dry_run:
            print("[DRY RUN] no changes written")
            return

        for fk, new_hex in to_rotate:
            fk.wrapped_key = new_hex
            fk.master_key_version = "2.0"
        db.commit()
        print(f"[OK] rotated {len(to_rotate)} key(s) to the new master key")
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


if __name__ == "__main__":
    main()
