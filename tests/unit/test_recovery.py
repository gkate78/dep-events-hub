import io
import os
import sqlite3
import tarfile
from contextlib import closing
from datetime import UTC, datetime

import pytest

from dep_events_hub.recovery import create_backup, restore_backup, upload_backup_to_s3


def test_runtime_backup_and_restore_preserves_sqlite_and_csv_data(tmp_path):
    feedback_path = tmp_path / "feedback.db"
    bookings_path = tmp_path / "bookings.db"
    aliases_path = tmp_path / "aliases.db"
    snapshot_path = tmp_path / "snapshot.json"
    runtime_files = {
        "feedback": feedback_path,
        "event_bookings": bookings_path,
        "speaker_overrides": aliases_path,
        "snapshot": snapshot_path,
    }

    with sqlite3.connect(feedback_path) as conn:
        conn.execute("CREATE TABLE feedback (comment TEXT)")
        conn.execute("INSERT INTO feedback VALUES ('original feedback')")
    with sqlite3.connect(bookings_path) as conn:
        conn.execute("CREATE TABLE event_bookings (title TEXT)")
        conn.execute("INSERT INTO event_bookings VALUES ('original booking')")
    snapshot_path.write_text('{"source": "original"}', encoding="utf-8")

    archive = create_backup(runtime_files, tmp_path / "backups", retain=2)

    with sqlite3.connect(feedback_path) as conn:
        conn.execute("UPDATE feedback SET comment = 'changed'")
    snapshot_path.write_text('{"source": "changed"}', encoding="utf-8")

    restored = restore_backup(archive, runtime_files)

    assert set(restored) == {feedback_path, bookings_path, snapshot_path}
    with sqlite3.connect(feedback_path) as conn:
        assert conn.execute("SELECT comment FROM feedback").fetchone()[0] == "original feedback"
    assert snapshot_path.read_text(encoding="utf-8") == '{"source": "original"}'


def test_backup_retention_keeps_the_requested_number_of_archives(tmp_path, monkeypatch):
    runtime_files = {"snapshot": tmp_path / "snapshot.json"}
    runtime_files["snapshot"].write_text("one", encoding="utf-8")
    backup_dir = tmp_path / "backups"

    first = create_backup(runtime_files, backup_dir, retain=1)

    class FixedDateTime:
        @staticmethod
        def now(_tz):
            return datetime(2099, 1, 2, tzinfo=UTC)

    monkeypatch.setattr(
        "dep_events_hub.recovery.datetime",
        FixedDateTime,
    )
    second = create_backup(runtime_files, backup_dir, retain=1)

    assert second.exists()
    assert not first.exists()


def test_backup_upload_uses_encrypted_s3_storage(tmp_path):
    archive = tmp_path / "backup.tar.gz"
    archive.write_bytes(b"backup")

    class FakeS3:
        def __init__(self):
            self.call = None

        def upload_file(self, *args, **kwargs):
            self.call = args, kwargs

    client = FakeS3()
    key = upload_backup_to_s3(archive, "backup-bucket", "daily", client)

    assert key == "daily/backup.tar.gz"
    assert client.call == (
        (str(archive), "backup-bucket", "daily/backup.tar.gz"),
        {"ExtraArgs": {"ServerSideEncryption": "AES256"}},
    )


def write_note(path, text):
    with closing(sqlite3.connect(path)) as conn, conn:
        conn.execute("CREATE TABLE IF NOT EXISTS notes (text TEXT)")
        conn.execute("DELETE FROM notes")
        conn.execute("INSERT INTO notes VALUES (?)", (text,))


def read_note(path):
    with closing(sqlite3.connect(path)) as conn:
        return conn.execute("SELECT text FROM notes").fetchone()[0]


@pytest.fixture
def backed_up(tmp_path):
    """Two databases and a JSON snapshot, backed up and then changed."""
    files = {
        "feedback": tmp_path / "feedback.db",
        "event_bookings": tmp_path / "bookings.db",
        "snapshot": tmp_path / "snapshot.json",
    }
    write_note(files["feedback"], "original")
    write_note(files["event_bookings"], "original")
    files["snapshot"].write_text("original", encoding="utf-8")
    archive = create_backup(files, tmp_path / "backups")
    write_note(files["feedback"], "changed")
    write_note(files["event_bookings"], "changed")
    files["snapshot"].write_text("changed", encoding="utf-8")
    return files, archive


def test_restore_keeps_the_same_files_so_single_file_mounts_work(backed_up):
    files, archive = backed_up
    before = {path: os.stat(path).st_ino for path in files.values()}

    restore_backup(archive, files)

    assert {path: os.stat(path).st_ino for path in files.values()} == before
    assert read_note(files["feedback"]) == "original"
    assert files["snapshot"].read_text(encoding="utf-8") == "original"


def test_restore_replaces_a_database_too_damaged_to_open(backed_up):
    files, archive = backed_up
    files["feedback"].write_bytes(b"not a database" * 1000)

    restore_backup(archive, files)

    assert read_note(files["feedback"]) == "original"


def test_restore_creates_a_missing_database(backed_up):
    files, archive = backed_up
    files["feedback"].unlink()

    restore_backup(archive, files)

    assert read_note(files["feedback"]) == "original"


def test_a_bad_file_in_the_archive_leaves_every_database_untouched(backed_up, tmp_path):
    files, archive = backed_up
    tampered = tmp_path / "tampered.tar.gz"
    with tarfile.open(archive) as original, tarfile.open(tampered, "w:gz") as changed:
        for member in original.getmembers():
            content = original.extractfile(member).read()
            if member.name == "event_bookings.db":  # feedback.db comes first and is fine
                content += b"x"
                member.size = len(content)
            changed.addfile(member, io.BytesIO(content))

    with pytest.raises(ValueError, match="integrity"):
        restore_backup(tampered, files)

    assert read_note(files["feedback"]) == "changed"
    assert read_note(files["event_bookings"]) == "changed"
