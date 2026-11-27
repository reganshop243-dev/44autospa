# 44 Auto Spa — Railway + Offline Shop Setup

## Architecture

- **Shop computer:** Django runs on the shop PC and uses its local `db.sqlite3` file. Cashiers and yard staff connect over the shop LAN. Loss of internet does not stop local operations while the shop PC and LAN remain powered.
- **Railway:** The deployed Django app uses Railway PostgreSQL when `DATABASE_URL` is supplied. Managers can sign in remotely and create/edit the same business records.
- **Sync:** The shop PC runs `manage.py run_sync` every 8 seconds. It pushes local changes to Railway and downloads cloud changes. Changes are queued in SQLite, so a lost internet connection only delays synchronization. The worker retries when connectivity returns.
- **Conflict handling:** Records have stable UUIDs and version timestamps. Newer edits win for the same record. Unique-key collisions and other unmergeable changes are saved under Django Admin → Sync Conflicts instead of being silently discarded. Review/fix the conflict, then the worker retries it.

The cloud and shop are separate databases, not a shared database connection. Do not point the local shop app directly at Railway PostgreSQL; doing so would make the cashier dependent on internet.

## 1. Deploy to Railway

1. Push this project to a GitHub repository.
2. Create a Railway project and deploy the repository.
3. Add a **PostgreSQL** service. In the web service variables, add `DATABASE_URL` as a reference to the PostgreSQL service's `DATABASE_URL` variable.
4. Generate a long random shared sync secret. Use the exact same value on Railway and the shop PC. For example, generate one in PowerShell with:

   ```powershell
   python -c "import secrets; print(secrets.token_urlsafe(48))"
   ```

5. Add these Railway web-service variables:

   | Variable | Value |
   |---|---|
   | `SPA_SECRET_KEY` | A separate long random Django secret key |
   | `SPA_SYNC_SHARED_SECRET` | The shared sync secret generated above |
   | `SPA_SYNC_NODE_ID` | `44-auto-spa-railway-cloud` |
   | `SPA_ALLOWED_HOSTS` | Your Railway public domain, e.g. `44-auto-spa.up.railway.app` |
   | `SPA_DEBUG` | `0` |
   | `SPA_HTTPS` | `1` |
   | `SPA_BEHIND_PROXY` | `1` |

   Railway supplies `PORT`, and the PostgreSQL plugin supplies `DATABASE_URL`. `CSRF_TRUSTED_ORIGINS` is inferred from `RAILWAY_PUBLIC_DOMAIN`; if your domain is custom, set it explicitly to `https://your-domain`.

6. The included `Procfile` / `railway.json` runs migrations, queues any pre-existing cloud records for synchronization, collects static files, and starts Gunicorn.
7. For the initial transfer, use the existing shop SQLite database as the source of truth. Do not independently seed duplicate services/vehicles/tickets in Railway before the first sync.
8. Open the Railway service shell and create the first cloud administrator:

   ```bash
   python manage.py createsuperuser
   ```

9. Open the Railway URL and sign in. The Django admin is at `/admin/` unless `SPA_ADMIN_URL` is changed.

## 2. Configure the shop computer

1. Back up the shop computer's current `db.sqlite3` before upgrading. The source ZIP intentionally does not replace your database; extract the code over your existing project folder and keep the existing `db.sqlite3` in the project root. If extracting into a new folder, copy your backed-up `db.sqlite3` into that folder before running migrations.
2. Create `server_settings.bat` beside `manage.py` by copying `server_settings.example.bat`.
3. Add the following lines to `server_settings.bat`, replacing the domain and secret with your real values:

   ```bat
   set SPA_ALLOWED_HOSTS=127.0.0.1,localhost,192.168.1.30
   set SPA_SYNC_REMOTE_URL=https://YOUR-RAILWAY-DOMAIN/sync/exchange/
   set SPA_SYNC_SHARED_SECRET=PASTE_THE_SAME_SHARED_SECRET_HERE
   set SPA_SYNC_NODE_ID=44-auto-spa-shop-main
   ```

   Keep the shared secret private. Do not commit `server_settings.bat` to GitHub.

4. Install dependencies and migrate the local SQLite database:

   ```powershell
   .venv\Scripts\Activate.ps1
   python -m pip install -r requirements.txt
   python manage.py migrate
   python manage.py sync_backfill
   ```

5. Start the app using `start_server.bat`. It starts the local web server and the sync worker. The local URL remains `http://192.168.1.30:8000/` (use the shop PC's actual LAN IP if different).
6. Sign in using a local staff account. Local and Railway Django login accounts are separate; create the required staff/superuser accounts on each side. Employee/worker records, services, vehicles, tickets, payments, expenses, commissions and audit records are synchronized.

## 3. Automatic start after Windows reboot

Run PowerShell as Administrator in the project folder:

```powershell
powershell -ExecutionPolicy Bypass -File .\install_autostart.ps1
```

This registers both the local web server and the cloud sync worker as Windows scheduled tasks. The sync worker checks every 8 seconds and retries after network failures. To remove the tasks, run `uninstall_autostart.ps1` as Administrator.

If you add or change the sync settings after registering the tasks, restart the **44 Auto Spa Sync** scheduled task.

## 4. What happens during outages

- **Internet down, shop PC/LAN working:** cashier, yard, payments, receipts and local reports continue using SQLite. Pending changes wait in the sync queue.
- **Internet restored:** the worker sends queued changes and downloads remote changes.
- **Shop PC off:** Railway remains available to remote users. The shop catches up when its PC and internet are back.
- **Shop LAN down or shop PC off:** other devices cannot reach the local shop server; offline-first does not make the shop PC or Wi-Fi unnecessary.
- **Remote user has no internet:** they cannot reach Railway until their connection returns.

## 5. Important operating rules

- Do not edit the exact same ticket or service simultaneously on the shop and cloud. The newer version normally wins, but a payment or unique-key collision may require manual review.
- Never delete `db.sqlite3`, `.sync_node_id`, or the `logs` folder as a routine fix. Back up `db.sqlite3` before upgrades.
- The sync endpoint is protected by a shared secret and must be accessed over HTTPS on Railway.
- A staff login/password is not synchronized. Create accounts on both installations; business employee records are synchronized.
- Camera snapshot/image files are not copied by the record sync engine. The database record and stored relative file name are synchronized; if cloud copies of snapshots are needed, configure shared/object media storage separately.
- Check **Django Admin → Sync Conflicts** if the navigation indicator reports conflicts. Fix the conflicting unique record, then the worker retries unresolved events automatically.
