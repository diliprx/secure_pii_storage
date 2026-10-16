"""
Keep deployment secrets in Windows Credential Manager instead of plain-text files.

Credential Manager encrypts each secret with your Windows login (DPAPI), so it
is unreadable to other users and survives reboots. It stays on this PC only,
so also keep an off-device copy (e.g. Google Password Manager).

Usage (from backend/):
    python secret_store.py save MASTER_ENCRYPTION_KEY --from .env.master
    python secret_store.py show MASTER_ENCRYPTION_KEY
    python secret_store.py list

Saved entries appear in Control Panel > Credential Manager > Windows
Credentials as "PiiVault:<NAME>".
"""
import argparse
import ctypes
import ctypes.wintypes as wt
import sys

PREFIX = "PiiVault:"
CRED_TYPE_GENERIC = 1
CRED_PERSIST_LOCAL_MACHINE = 2


class CREDENTIAL(ctypes.Structure):
    _fields_ = [
        ("Flags", wt.DWORD), ("Type", wt.DWORD), ("TargetName", wt.LPWSTR), ("Comment", wt.LPWSTR),
        ("LastWritten", wt.FILETIME), ("CredentialBlobSize", wt.DWORD),
        ("CredentialBlob", ctypes.POINTER(ctypes.c_ubyte)), ("Persist", wt.DWORD),
        ("AttributeCount", wt.DWORD), ("Attributes", ctypes.c_void_p),
        ("TargetAlias", wt.LPWSTR), ("UserName", wt.LPWSTR),
    ]


def _advapi():
    if sys.platform != "win32":
        sys.exit("[ERROR] Windows Credential Manager is only available on Windows")
    return ctypes.WinDLL("advapi32", use_last_error=True)


def save(name: str, value: str):
    blob = value.encode("utf-8")
    buf = (ctypes.c_ubyte * len(blob)).from_buffer_copy(blob)
    cred = CREDENTIAL(Type=CRED_TYPE_GENERIC, TargetName=PREFIX + name, UserName="piivault",
                      Comment="PiiVault Guard deployment secret", CredentialBlobSize=len(blob),
                      CredentialBlob=ctypes.cast(buf, ctypes.POINTER(ctypes.c_ubyte)),
                      Persist=CRED_PERSIST_LOCAL_MACHINE)
    if not _advapi().CredWriteW(ctypes.byref(cred), 0):
        sys.exit(f"[ERROR] CredWrite failed ({ctypes.get_last_error()})")


def read(name: str):
    adv = _advapi()
    pcred = ctypes.POINTER(CREDENTIAL)()
    if not adv.CredReadW(PREFIX + name, CRED_TYPE_GENERIC, 0, ctypes.byref(pcred)):
        return None
    try:
        c = pcred.contents
        return bytes(c.CredentialBlob[:c.CredentialBlobSize]).decode("utf-8")
    finally:
        adv.CredFree(pcred)


def list_names():
    adv = _advapi()
    count, pcreds = wt.DWORD(), ctypes.POINTER(ctypes.POINTER(CREDENTIAL))()
    if not adv.CredEnumerateW(PREFIX + "*", 0, ctypes.byref(count), ctypes.byref(pcreds)):
        return []
    try:
        return sorted(pcreds[i].contents.TargetName[len(PREFIX):] for i in range(count.value))
    finally:
        adv.CredFree(pcreds)


def main():
    parser = argparse.ArgumentParser(description="PiiVault secrets in Windows Credential Manager")
    sub = parser.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("save", help="Save a secret (read from an env file, never from the command line)")
    p.add_argument("name")
    p.add_argument("--from", dest="src", required=True, help="Env file containing NAME=value")
    p = sub.add_parser("show", help="Print a saved secret")
    p.add_argument("name")
    sub.add_parser("list", help="List saved secret names")
    args = parser.parse_args()

    if args.cmd == "save":
        from dotenv import dotenv_values
        value = (dotenv_values(args.src).get(args.name) or "").strip()
        if not value:
            sys.exit(f"[ERROR] {args.name} not found in {args.src}")
        save(args.name, value)
        if read(args.name) != value:
            sys.exit("[ERROR] verification failed - secret not saved correctly")
        print(f"[OK] {args.name} saved to Windows Credential Manager as {PREFIX}{args.name} (verified)")
    elif args.cmd == "show":
        value = read(args.name)
        if value is None:
            sys.exit(f"[ERROR] {PREFIX}{args.name} not found")
        print(value)
    else:
        names = list_names()
        print("\n".join(names) if names else "No PiiVault secrets saved.")


if __name__ == "__main__":
    main()
