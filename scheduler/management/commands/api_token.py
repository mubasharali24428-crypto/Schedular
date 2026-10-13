"""Issue, list and revoke per-caller API tokens (R1.4, F-12).

    python manage.py api_token issue --label erp-sync [--user NAME] [--scopes read] [--days 90]
    python manage.py api_token list
    python manage.py api_token revoke <id>

`issue` prints the plaintext ONCE; the database keeps only its sha256. Rotation = issue a new
token, switch the caller, revoke the old id. The legacy shared `SCHED_API_TOKEN` rotates by
changing the env var and restarting; prefer per-caller tokens.
"""
from __future__ import annotations

from datetime import timedelta

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from scheduler.models_token import ApiToken


class Command(BaseCommand):
    help = "Issue, list or revoke API tokens."

    def add_arguments(self, parser):
        sub = parser.add_subparsers(dest="action", required=True)
        issue = sub.add_parser("issue")
        issue.add_argument("--label", required=True)
        issue.add_argument("--user", help="username to attribute the token to")
        issue.add_argument("--scopes", default="read", help="comma list, default: read")
        issue.add_argument("--days", type=int, help="expire after N days (default: never)")
        sub.add_parser("list")
        revoke = sub.add_parser("revoke")
        revoke.add_argument("token_id", type=int)

    def handle(self, *args, action, **opts):
        if action == "issue":
            user = None
            if opts["user"]:
                try:
                    user = get_user_model().objects.get(username=opts["user"])
                except get_user_model().DoesNotExist:
                    raise CommandError(f"no such user: {opts['user']}")
            expires = timezone.now() + timedelta(days=opts["days"]) if opts["days"] else None
            try:
                row, plaintext = ApiToken.generate(
                    label=opts["label"], user=user,
                    scopes=[s.strip() for s in opts["scopes"].split(",") if s.strip()],
                    expires_at=expires)
            except ValueError as exc:
                raise CommandError(str(exc))
            self.stdout.write(f"id={row.id} label={row.label} scopes={','.join(row.scopes)}")
            self.stdout.write(f"token (shown once): {plaintext}")
        elif action == "list":
            for row in ApiToken.objects.all():
                state = "revoked" if row.is_revoked() else "expired" if row.is_expired() else "live"
                self.stdout.write(
                    f"{row.id}\t{row.label}\t{state}\t{','.join(row.scopes)}\t{row.masked_token()}"
                    f"\tlast_used={row.last_used_at or '-'}")
        else:
            try:
                row = ApiToken.objects.get(pk=opts["token_id"])
            except ApiToken.DoesNotExist:
                raise CommandError(f"no such token id: {opts['token_id']}")
            row.revoke()
            self.stdout.write(f"revoked id={row.id} label={row.label}")
