# 44 Auto Spa — Recovery of the 39 payment sync conflicts

## Cause

`Payment.visit` is a Django `OneToOneField`. The previous sync serializer and deserializer only handled `many_to_one` relations, so it exported the local integer visit ID (for example `39`) and tried to assign that integer to `Payment.visit` on Railway. Django requires a `WashVisit` model instance. This caused the payment events to be stored as sync conflicts instead of creating the cloud payments.

## Safe recovery order

1. Keep the shop sync worker stopped while updating code.
2. Push/deploy this corrected project to Railway first. No database migration is required for this code fix.
3. Update the shop computer's project code with this same release. Preserve its `db.sqlite3`, `backups` folder, and `server_settings.bat`.
4. Activate the local virtual environment and load the existing local sync environment variables as usual.
5. Preview the repair:

   ```powershell
   python manage.py repair_payment_sync --dry-run
   ```

6. If it reports the expected missing payment count (the 39 conflicted payments), queue corrected events:

   ```powershell
   python manage.py repair_payment_sync
   ```

7. Start the sync worker:

   ```powershell
   python manage.py run_sync
   ```

8. Keep it running. The Railway endpoint retries its stored failed conflict payloads on each exchange. Corrected payment events are uploaded first; the old failed events then become stale/idempotent and their conflict entries should resolve on a subsequent exchange.

## Verification

- In local Django Admin, inspect Sync Conflicts and confirm the 39 `wash.payment` conflicts are resolved.
- In Railway Django Admin, inspect Sync Conflicts and confirm the 39 payment conflicts are resolved.
- Check the Railway Payments list and compare its payment count with the local `Payment` count.
- Also verify that each cloud payment points to the correct wash visit and that payment totals match the local records.

Do not delete or reset either database, do not run `sync_backfill` again for this recovery, and do not manually mark conflicts resolved. This repair creates new, correctly serialized payment events and leaves the original local business records unchanged.
