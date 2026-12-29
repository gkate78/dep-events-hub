# Recovery runbook

Use this runbook when the dashboard is unhealthy, data is corrupted, or a deployment needs to be rolled back.

## Routine backup

Run daily from an environment where the database paths in `FEEDBACK_DATA_PATH`, `SPEAKER_OVERRIDES_PATH`, `EVENT_BOOKINGS_PATH` and `SNAPSHOT_PATH` point at the production files. In production these are single files bind-mounted under `/data/sqlite/meetup/` (see the README's Dokploy section). Only mounted paths survive a deploy, so write the archive to a mounted directory (on Dokploy, see the README's [Daily backup](../README.md#daily-backup)):

```bash
python backup_runtime_data.py create --backup-dir /safe-backup-location
```

For production, configure `BACKUP_S3_BUCKET` and AWS credentials scoped to a backup prefix. The same command then uploads an encrypted off-site copy:

```bash
BACKUP_S3_BUCKET=your-backup-bucket \
BACKUP_S3_PREFIX=meetup-dashboard/production \
python backup_runtime_data.py create --backup-dir /safe-backup-location
```

Schedule this from the production host/platform—not GitHub Actions—because the job must access the real mounted data volume. A cron entry can run it daily at 02:15 local server time:

```cron
15 2 * * * cd /app && /usr/local/bin/python backup_runtime_data.py create --backup-dir /safe-backup-location >> /var/log/meetup-backup.log 2>&1
```

The backup contains feedback, speaker overrides/aliases, bookings, and the snapshot. SQLite databases are copied through SQLite's backup API, then archived with SHA-256 checksums. Keep the archive outside the application volume; configure encrypted off-site storage for production.

## Restore a known-good state

1. Prevent new writes: stop the app if you can run the restore without it. On Dokploy the command runs inside the app's container, so the app has to stay up; pick a quiet moment, because anything saved after the backup is lost.
2. Deploy the last known-good Git revision or container image.
3. Restore the selected backup against the same mounted data paths:

   ```bash
   python backup_runtime_data.py restore --archive /safe-backup-location/meetup-dashboard-YYYYMMDDTHHMMSSZ.tar.gz
   ```

   The archive is checked first; if any file fails its checksum, nothing is written. Each database is then overwritten in place, so this also works with production's single-file bind mounts.

4. Restart the app, because it keeps some data in memory, and check `/_stcore/health`.
5. Confirm the dashboard loads, the snapshot fallback is available, a booking can be read, and the speaker leaderboard appears.
6. Record the incident, archive used, and data-loss window.

## Restore test

At least monthly, restore a recent backup into a non-production environment and perform the verification in step 5. A backup that has not been restored successfully is not yet a reliable recovery mechanism.
