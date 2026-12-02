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

# The instance registry lives in the container's ephemeral home directory, so it is
# rebuilt on every boot. Only metadata is rewritten; the data path itself is untouched.
kaxbot-setup --no-prompt \
    --instance-name "$instance" \
    --data-path "$data_path" \
    --backend "$backend" \
    --overwrite-existing-instance

set -- "$instance" --no-prompt --prefix "${KAXBOT_PREFIX:-!}" "$@"

if [ -n "${KAXBOT_OWNER:-}" ]; then
    set -- "$@" --owner "$KAXBOT_OWNER"
fi

exec kaxbot "$@"
