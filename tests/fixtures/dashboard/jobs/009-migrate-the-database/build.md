STATUS: BLOCKED (round 2)

# Build: Migrate the database

## Summary
- The rollback test fails on the test database, which has no `users_old` table.

## Blocked
The migration's rollback needs a snapshot of `users_old`. Creating it needs a
decision on where the snapshot is kept.
