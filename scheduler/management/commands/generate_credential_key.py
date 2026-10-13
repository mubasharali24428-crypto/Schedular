"""Generate the BYOK credential master key (fix #43).

`SCHED_CREDENTIAL_KEY` is the key-encryption key for every stored provider
credential. Nothing generates it implicitly, and nothing warns at boot that it
is missing - by design, because `migrate`, `check` and the test suite must all
run without it (see the fail-closed boundary in `scheduler/crypto.py`). That
makes this command the one place the operator learns it is needed.

    python manage.py generate_credential_key          # print a new key
    python manage.py generate_credential_key --check  # report status, print nothing

It only PRINTS. Writing the value into a .env, a compose file or a secret store
is a deployment decision, and doing it here would mean writing a key to disk
from a command whose output usually ends up in a CI log.
"""
from __future__ import annotations

import secrets

from django.core.management.base import BaseCommand, CommandError

from scheduler import crypto

#: 32 bytes of entropy, urlsafe-base64 so it survives an env file unquoted.
KEY_BYTES = 32


class Command(BaseCommand):
    help = "Print a master key for SCHED_CREDENTIAL_KEY, or report its status."

    def add_arguments(self, parser):
        parser.add_argument(
            "--check",
            action="store_true",
            help="Report whether a key and an AEAD backend are available; print no secret.",
        )
        parser.add_argument(
            "--bytes",
            type=int,
            default=KEY_BYTES,
            help=f"Entropy in bytes (default {KEY_BYTES}).",
        )

    def handle(self, *args, **options):
        backend = crypto.backend_name()
        configured = crypto.has_master_key()

        if options["check"]:
            self.stdout.write(f"AEAD backend   : {backend}")
            self.stdout.write(f"{crypto.SETTING} : {'configured' if configured else 'MISSING'}")
            if backend == "none":
                raise CommandError(
                    "No AEAD backend importable. Provider credentials cannot be "
                    "encrypted on this host - see scheduler/crypto.py."
                )
            if not configured:
                raise CommandError(
                    f"{crypto.SETTING} is not set; credential reads and writes fail."
                )
            self.stdout.write(self.style.SUCCESS("credential store ready"))
            return

        if backend == "none":
            # Worth shouting about now rather than at the first provider call:
            # the key would be generated, deployed, and still unusable.
            raise CommandError(
                "No AEAD backend is importable, so a key generated now could not "
                "encrypt anything. Install `cryptography` (or `PyNaCl`) first - "
                "see scheduler/crypto.py for the message this is the short form of."
            )

        nbytes = options["bytes"]
        if nbytes < crypto.MIN_KEY_BYTES:
            raise CommandError(f"--bytes must be at least {crypto.MIN_KEY_BYTES}")
        key = secrets.token_urlsafe(nbytes)

        self.stdout.write(f"# {crypto.SETTING} - master key for BYOK provider credentials")
        self.stdout.write(f"{crypto.SETTING}={key}")
        self.stdout.write("")
        if configured:
            self.stdout.write(self.style.WARNING(
                "WARNING: a key is already configured. Replacing it makes every "
                "stored credential UNREADABLE - rotate with a re-entry window, "
                "not a straight swap."
            ))
        self.stdout.write(
            f"# AEAD in use: {backend}. Losing this key loses every stored "
            f"credential; it cannot be recovered from the database."
        )
