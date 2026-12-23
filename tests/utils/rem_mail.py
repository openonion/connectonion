"""Put a mail REM has read into a test notebook, as the first-run archive does."""

from connectonion.rem import mail_store


def save_mail(root, provider, message_id, snapshot=None, **fields):
    saved = {key: value for key, value in {**(snapshot or {}), **fields}.items()
             if key not in ("provider", "source", "id", "type")}
    return mail_store.save(root, provider, message_id, saved, saved.pop("body", None),
                           thread=saved.pop("thread", ""), first_window=True)
