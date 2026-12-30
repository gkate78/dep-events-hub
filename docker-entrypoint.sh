#!/bin/sh
# Start the app as the limited user "app" instead of root.
#
# The databases are mounted from the host, where they belong to root, so this
# starts as root, hands over only the files the app writes to, and then drops
# every privilege. If the app could not read or write something it needs, it
# stops here with a message instead of failing later when someone saves a booking.
set -eu

if [ "$(id -u)" -ne 0 ]; then
    exec "$@"
fi

as_app() {
    setpriv --reuid=app --regid=app --init-groups \
        --inh-caps=-all --bounding-set=-all --no-new-privs -- "$@"
}

stop() {
    echo "docker-entrypoint: $1" >&2
    exit 1
}

for file in \
    "${FEEDBACK_DATA_PATH:-data/feedback.db}" \
    "${SPEAKER_OVERRIDES_PATH:-data/speaker_overrides.db}" \
    "${EVENT_BOOKINGS_PATH:-data/event_bookings.db}" \
    "${SNAPSHOT_PATH:-cache/meetup_snapshot.db}"
do
    # SQLite also creates a temporary journal file next to each database.
    folder=$(dirname "$file")
    mkdir -p "$folder"
    chown app:app "$folder" || true
    as_app test -w "$folder" || stop "the app user can't write to the folder $folder"
    for path in "$file" "$file-journal" "$file-wal" "$file-shm"; do
        [ -e "$path" ] || continue
        chown app:app "$path" || true
        as_app test -r "$path" -a -w "$path" || stop "the app user can't read and write $path"
    done
done

# Google sign-in settings: the app only needs to read them.
secrets=.streamlit/secrets.toml
if [ -f "$secrets" ] && ! as_app test -r "$secrets"; then
    { chgrp app "$secrets" && chmod g+r "$secrets"; } || true
    as_app test -r "$secrets" || stop "the app user can't read $secrets"
fi

export HOME=/home/app
exec setpriv --reuid=app --regid=app --init-groups \
    --inh-caps=-all --bounding-set=-all --no-new-privs -- "$@"
