"""fix #43 - stop storing BYOK provider keys in the clear.

Adds the two columns `masked_key()` and `verify_api_key()` read, widens
`api_key` for an envelope, and converts the rows that exist today.

Data conversion, and the reasoning behind its shape
---------------------------------------------------
Three options existed for the pre-existing plaintext rows:

  a. encrypt them here, in the migration;
  b. leave them and re-key on first read;
  c. mark them for the user to re-enter.

(c) is out: it destroys stored value and forces every user to find a key they
saved because we changed a column, which the brief explicitly forbids. (a) and
(b) both preserve the user's data silently, so this does BOTH - the migration
takes the rows it can (a key is configured), and `LLMCredential.get_api_key()`
re-keys anything left over (b). A deploy that configures
`SCHED_CREDENTIAL_KEY` before migrating therefore has an encrypted database
immediately, and one that migrates first still ends up encrypted on first use
instead of leaving a permanent plaintext tail.

The conversion is deliberately skippable: `manage.py migrate` has to work with
no key configured (CI, the Docker build stage, the test suite), so an absent
key is a warning on stderr and a no-op - never a failed migration. A row that
fails to convert for any *other* reason does stop the migration, because a
silent partial conversion is how a credential store ends up half-protected and
believed whole.

Reversible: the reverse function decrypts every envelope back to plaintext
before `api_key` is narrowed and the two columns are dropped, so a rollback
leaves code that predates this change with data it can still read.
"""
from django.db import migrations, models

import scheduler.crypto as crypto

WIDTH = 1024  # must equal models_llm.API_KEY_MAX_LENGTH


def _warn(message: str) -> None:
    # Migrations run before/without the project's logging config in several
    # entrypoints, so this goes to stderr rather than through a logger.
    import sys

    sys.stderr.write(f"0016_encrypt_llm_apikey: {message}\n")


def encrypt_existing(apps, schema_editor):
    """Plaintext `api_key` -> v1 envelope, best effort, loud about what it skipped."""
    LLMCredential = apps.get_model("scheduler", "LLMCredential")
    if not crypto.has_master_key():
        _warn(
            f"{crypto.SETTING} is not set, so existing credentials stay in the "
            f"clear and are re-keyed on first use instead. Set it and re-run "
            f"`migrate` to close the window."
        )
        return
    rows = LLMCredential.objects.values_list("pk", "api_key").iterator()
    converted = 0
    for pk, stored in rows:
        if not stored or crypto.looks_like_envelope(stored):
            continue
        hint = stored[-4:] if len(stored) > 4 else ""
        # Queryset.update, not save(): a migration writes the historical model's
        # columns directly, and it must not run current-model validation or
        # per-instance signals.
        LLMCredential.objects.filter(pk=pk).update(
            api_key=crypto.encrypt(stored),
            key_hint=hint,
            key_fingerprint=crypto.fingerprint(stored),
        )
        converted += 1
    if converted:
        _warn(f"encrypted {converted} pre-existing plaintext credential(s)")


def decrypt_existing(apps, schema_editor):
    """v1 envelope -> plaintext, so a rollback restores pre-0016 readability."""
    LLMCredential = apps.get_model("scheduler", "LLMCredential")
    if not crypto.has_master_key():
        _warn(
            f"{crypto.SETTING} is not set: cannot decrypt, so rolling back to "
            f"0015 leaves every encrypted key UNREADABLE by the old code. Set "
            f"the key and re-run, or restore from a backup taken before 0016."
        )
        return
    rows = LLMCredential.objects.values_list("pk", "api_key").iterator()
    restored = 0
    for pk, stored in rows:
        if not stored or not crypto.looks_like_envelope(stored):
            continue
        LLMCredential.objects.filter(pk=pk).update(api_key=crypto.decrypt(stored))
        restored += 1
    if restored:
        _warn(f"reverted {restored} credential(s) to plaintext for the rollback")


class Migration(migrations.Migration):

    dependencies = [
        ("scheduler", "0014_session_dept"),
    ]

    operations = [
        migrations.AddField(
            model_name="llmcredential",
            name="key_hint",
            field=models.CharField(blank=True, default="", max_length=8),
        ),
        migrations.AddField(
            model_name="llmcredential",
            name="key_fingerprint",
            field=models.CharField(blank=True, default="", max_length=64),
        ),
        migrations.AlterField(
            model_name="llmcredential",
            name="api_key",
            field=models.CharField(max_length=WIDTH),
        ),
        migrations.RunPython(encrypt_existing, decrypt_existing),
    ]
