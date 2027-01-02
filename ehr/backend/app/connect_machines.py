"""A key for the program that brings in pictures from eye machines (ehr/bridge). Run by a person on the server, in ehr/backend, with the owner's OWNER_DATABASE_URL:

  python -m app.connect_machines new "Eye Clinic" "Testing room" machine.key     writes the key into that file, once; only its hash is kept here
  python -m app.connect_machines new "Eye Clinic" "Fax line" fax.key fax         the same for the made-up fax line: this key takes in papers and can do nothing else
  python -m app.connect_machines list                                            which keys there are, and when each was last used
  python -m app.connect_machines off 1f2e...                                      switches one off at once

Made-up patients only: in production this refuses, and the routes do not exist, until connecting a real machine was decided."""
import hashlib
import os
import secrets
import sys

import psycopg

from . import config


def main(args: list[str], say=print, url=None) -> int:
    if config.mode() == "production":
        say("Real machines are not connected yet: that is a decision of its own (ehr/bridge/README.md). Nothing was changed.")
        return 1
    with psycopg.connect(url or config.OWNER_DATABASE_URL) as conn:
        if args[:1] == ["list"]:
            for k in conn.execute("SELECT k.key_id, c.name, k.label, k.created_at::date, k.last_used_at, k.disabled_at FROM machine_keys k JOIN clinics c USING (clinic_id) ORDER BY c.name, k.created_at"):
                say(f"{k[0]}  {k[1]}, {k[2]}: made {k[3]}, {'switched off' if k[5] else f'last used {k[4]:%Y-%m-%d %H:%M}' if k[4] else 'never used'}")
            return 0
        if args[:1] == ["off"] and len(args) == 2:
            row = conn.execute("UPDATE machine_keys SET disabled_at = now() WHERE key_id::text = %s AND disabled_at IS NULL RETURNING clinic_id, key_id", (args[1],)).fetchone()
            say("Switched off." if row else "No such key that is still on. Nothing was changed.")
            if row:
                conn.execute("INSERT INTO audit_logs (clinic_id, action, table_name, record_id, detail) VALUES (%s, 'ADMIN', 'machine_keys', %s, '{\"switched_off\": true}')", row)
            return 0 if row else 1
        if args[:1] == ["new"] and (len(args) == 4 or args[4:] == ["fax"]):
            clinics = conn.execute("SELECT clinic_id FROM clinics WHERE name = %s", (args[1],)).fetchall()
            if len(clinics) != 1:
                say("No clinic (or more than one) has exactly this name. Nothing was changed.")
                return 1
            key = "aem_" + secrets.token_urlsafe(32)
            try:
                with os.fdopen(os.open(args[3], os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as f:
                    f.write(key + "\n")
            except OSError as exc:
                say(f"{args[3]} could not be written ({exc.strerror}). Nothing was changed.")
                return 1
            row = conn.execute("INSERT INTO machine_keys (clinic_id, label, key_hash, opens) VALUES (%s, %s, %s, %s) RETURNING clinic_id, key_id", (clinics[0][0], args[2], hashlib.sha256(key.encode()).digest(), args[4] if args[4:] else "pictures")).fetchone()
            conn.execute("INSERT INTO audit_logs (clinic_id, action, table_name, record_id, detail) VALUES (%s, 'ADMIN', 'machine_keys', %s, '{\"made\": true}')", row)
            say(f"The key is in {args[3]}. {'Give it to the fax line' if args[4:] else 'Put it beside ehr/bridge/bridge.json'} and delete every other copy.")
            return 0
    say(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
