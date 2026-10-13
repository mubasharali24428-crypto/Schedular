"""Print a one-time token that unlocks the first-run wizard (/setup/).

fix #39. `setup_wizard` used to create a superuser for ANY anonymous visitor while
no superuser existed, so on a fresh deployment whoever reached /setup/ first owned
the installation — an unauthenticated race with a prize. This command closes it
without introducing a secret anyone has to store: the token exists only in the
terminal of whoever ran this, is valid for `SETUP_TOKEN_TTL` seconds, and is spent
atomically on the first accepted POST.

    python manage.py createsuperuser_token             # mint a token (15 min)
    python manage.py createsuperuser_token --ttl 3600   # ... valid for an hour
    python manage.py createsuperuser_token --status    # is one pending?
    python manage.py createsuperuser_token --revoke    # drop a pending one

Then open `/setup/`, paste the username, a password and the token.

Two things this deliberately does NOT do:

* it does not accept the username or password. A token printed to stdout is a
  bearer value; pairing it with a password in the same shell history entry would
  make the leak larger than it needs to be. `manage.py createsuperuser` remains the
  non-interactive path for a deploy that should never serve /setup/ at all, and
  this command points at it.
* it does not store the token in plaintext. Only the SHA-256 digest goes into the
  project cache, so a cache file cannot be replayed into the wizard.

Only a digest is written under one key, and the spent-marker is an exclusive
create (`cache.add`), so issuing a second token retires the first and two callers
presenting the same token cannot both win. The cache is the file-backed one
(config/settings.py) on purpose: the token has to be visible to the web workers,
not just to this process.
"""

from django.contrib.auth.models import User
from django.core.management.base import BaseCommand

from scheduler import services


class Command(BaseCommand):
    help = "Print a one-time token that lets /setup/ create the first superuser."

    def add_arguments(self, parser):
        parser.add_argument(
            "--ttl", type=int, default=None,
            help=f"seconds the token stays valid (default {services.SETUP_TOKEN_TTL})")
        parser.add_argument(
            "--status", action="store_true",
            help="report whether a token is pending; mint nothing")
        parser.add_argument(
            "--revoke", action="store_true",
            help="drop a pending token without spending it; mint nothing")

    def handle(self, *args, **options):
        if options["status"]:
            pending = services.pending_setup_token()
            self.stdout.write(
                "a setup token is pending" if pending else
                "no setup token is pending — run: python manage.py createsuperuser_token")
            return

        if options["revoke"]:
            services.revoke_setup_token()
            self.stdout.write("pending setup token dropped.")
            return

        token = services.issue_setup_token(options["ttl"])
        exists = User.objects.filter(is_superuser=True).exists()
        self.stdout.write("")
        self.stdout.write(f"  Setup token: {token}")
        self.stdout.write("")
        self.stdout.write(f"  Valid for {options['ttl'] or services.SETUP_TOKEN_TTL} seconds, single use.")
        self.stdout.write("  Open /setup/ and paste this token with the admin username and password.")
        if exists:
            self.stdout.write("")
            self.stdout.write("  NOTE: a superuser already exists, so /setup/ will refuse this token anyway.")
            self.stdout.write("  For an interactive deploy use: python manage.py createsuperuser")
