# Disk full on a host
keywords: disk, space, full, volume, enospc, device, storage, rotation

## Symptoms
- "No space left on device" errors; writes fail and requests return 500.

## Steps
1. Find the largest directories with `du -xh / | sort -h | tail`.
2. Delete or compress rotated logs older than 7 days; never delete active database files.
3. Fix log rotation (logrotate config or logging driver max-size).
4. If the volume is still above 85%, expand it and file a capacity ticket.
