"""Re-encrypt every stored provider credential under a new master key (R4.2).

    OLD=... NEW=... python manage.py rotate_credential_key --old "$OLD" --new "$NEW"
    python manage.py rotate_credential_key --old-env SCHED_KEY_OLD --new-env SCHED_KEY_NEW

Then set `SCHED_CREDENTIAL_KEY` to the new value and restart. Keys given with `--old/--new`
are visible in `ps`; prefer the `--*-env` form. The whole run is one transaction: either every
row moves or none does. Idempotent: a row the new key already opens is left alone, so a re-run
after a partial deploy is safe. Fingerprints are re-keyed too (they are HMACs under the master).
"""
from __future__ import annotations

import os

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from scheduler import crypto
from scheduler.models_llm import LLMCredential


class Command(BaseCommand):
    help = "Re-encrypt LLMCredential rows from the old master key to a new one."

    def add_arguments(self, parser):
        parser.add_argument("--old")
        parser.add_argument("--new")
        parser.add_argument("--old-env", help="name of an env var holding the old key")
        parser.add_argument("--new-env", help="name of an env var holding the new key")

    def handle(self, *args, **opts):
        old = opts["old"] or os.environ.get(opts["old_env"] or "", "")
        new = opts["new"] or os.environ.get(opts["new_env"] or "", "")
        if not old or not new:
            raise CommandError("give both keys: --old/--new or --old-env/--new-env")
        if old == new:
            raise CommandError("old and new keys are identical")
        try:
            crypto.master_key(old), crypto.master_key(new)  # length check, fail early
        except crypto.CredentialCryptoError as exc:
            raise CommandError(str(exc))

        rotated = skipped = 0
        with transaction.atomic():
            for cred in LLMCredential.objects.exclude(api_key=""):
                try:
                    plaintext = crypto.decrypt(cred.api_key, master=old)
                except crypto.AuthenticationFailed:
                    try:
                        crypto.decrypt(cred.api_key, master=new)
                    except crypto.CredentialCryptoError:
                        raise CommandError(
                            f"credential {cred.pk} opens with neither key; nothing was changed")
                    skipped += 1  # already on the new key
                    continue
                except crypto.CredentialCryptoError as exc:
                    raise CommandError(f"credential {cred.pk}: {exc}; nothing was changed")
                cred.api_key = crypto.encrypt(plaintext, master=new)
                cred.key_fingerprint = crypto.fingerprint(plaintext, master=new)
                cred.save(update_fields=["api_key", "key_fingerprint"])
                rotated += 1
        self.stdout.write(f"rotated {rotated}, already on new key {skipped}")
