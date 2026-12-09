# Routine recovery

If a domain command conflicts, inspect the current version and the failed command's response before retrying. Reuse the same idempotency key only for an identical request. Do not rerun a historical publication with a different payload and the same key.

If a background health check fails, inspect the service logs and available volume space. Keep the last known good snapshot before restarting the storage process. Compose removal without the volume flag preserves SQLite state between runs.
