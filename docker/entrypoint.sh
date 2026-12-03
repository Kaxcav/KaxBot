#!/bin/sh
set -eu

if [ -z "${KAXBOT_TOKEN:-}" ]; then
    echo "KAXBOT_TOKEN is not set. Add it as a service variable before deploying." >&2
    exit 78
fi

instance="${KAXBOT_INSTANCE:-kaxbot}"
data_path="${KAXBOT_DATA_PATH:-/data}"
if [ -n "${KAXBOT_STORAGE_TYPE:-}" ]; then
    backend="$KAXBOT_STORAGE_TYPE"
elif [ -n "${DATABASE_URL:-}" ] || [ -n "${POSTGRES_URL:-}" ] || [ -n "${PGHOST:-}" ]; then
    backend="postgres"
else
    backend="json"
fi

mkdir -p "$data_path"

# Switching an existing deploy from JSON to PostgreSQL: copy the JSON data on the
# volume into the database once, before the bot touches it. The import is a no-op
# after it has finished (marker file in the data path), when there is no JSON data,
# and when PostgreSQL already has data; a failed import is rolled back and aborts
# the boot so the restart retries from a clean database.
if [ "$backend" = "postgres" ] && [ "${KAXBOT_SKIP_JSON_IMPORT:-0}" != "1" ]; then
    import_status=0
    force_token="${KAXBOT_FORCE_JSON_IMPORT:-0}"
    if [ -n "$force_token" ] && [ "$force_token" != "0" ]; then
        # Runs once per distinct value, even after an earlier import finished.
        kaxbot-setup import-json "$data_path" --force-token "$force_token" || import_status=$?
    else
        kaxbot-setup import-json "$data_path" || import_status=$?
    fi
    if [ "$import_status" -eq 78 ]; then
        echo "PostgreSQL already has KaxBot data and JSON data in $data_path was never imported." >&2
        echo "Starting on PostgreSQL as-is. Set KAXBOT_FORCE_JSON_IMPORT to a new value (1, 2, ...) to replace it with the JSON data once." >&2
    elif [ "$import_status" -ne 0 ]; then
        echo "JSON to PostgreSQL import failed (exit $import_status); not starting the bot." >&2
        exit "$import_status"
    fi
fi

# The instance registry lives in the container's ephemeral home directory, so it is
# rebuilt on every boot. Only metadata is rewritten; the data path itself is untouched.
kaxbot-setup --no-prompt \
    --instance-name "$instance" \
    --data-path "$data_path" \
    --backend "$backend" \
    --overwrite-existing-instance

set -- "$instance" --no-prompt --prefix "${KAXBOT_PREFIX:-!}" "$@"

# Space-separated cog names to force-load on every boot (e.g. "munay assistant").
if [ -n "${KAXBOT_LOAD_COGS:-}" ]; then
    # shellcheck disable=SC2086 # word splitting is the intent
    set -- "$@" --load-cogs $KAXBOT_LOAD_COGS
fi

if [ -n "${KAXBOT_OWNER:-}" ]; then
    set -- "$@" --owner "$KAXBOT_OWNER"
fi

exec kaxbot "$@"
