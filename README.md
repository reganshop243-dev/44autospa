# 44 Auto Spa — local Django/PWA system

Branded with the supplied 44 Auto Spa artwork (black, red, white and silver). This recovery build starts with a fresh empty SQLite database; it does not contain the old computer's business records.

## Windows setup
Open PowerShell in the folder containing `manage.py` and `requirements.txt`:

```powershell
py -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python manage.py migrate
python manage.py createsuperuser
python manage.py seed_services
python serve.py   # or double-click start_server.bat (see SECURITY.md)
```
Open http://127.0.0.1:8000/ and sign in. Use `/admin/` (on the server computer) for Django administration. The seed command creates starter service prices; verify and change every price to the business's approved price list before taking payments.

## PWA
The app includes a web manifest, generated app icons, service worker, install prompt, and offline fallback. The service worker caches only the static app shell; it does **not** cache authenticated pages, tickets, payments or customer data. Transactions require a connection to the shop computer running Django; they do not require internet when staff are connected to the shop LAN. See **RAILWAY_SETUP.md** for the separate cloud-sync worker.

On the same computer, install from `http://127.0.0.1:8000/` using a supported browser. For Android phones on the LAN, a normal `http://192.168.x.x:8000/` address generally is not a secure context for PWA installation. Use HTTPS with a trusted certificate or a secure local reverse proxy; keep Django's development server off the public internet.

## Backups
Run after migrations and while the application is stopped for the safest SQLite copy:

```powershell
python manage.py backup_database
```
By default it writes timestamped files to `backups/`. Copy that folder to a USB drive or cloud-synced folder regularly. A backup on the same computer is not protection against computer loss.

## Important operational controls
- Cashier payments require a completed visit and the exact ticket total.
- Status changes and payment creation use POST requests.
- Manager access is restricted to superusers or users in the `Owner` / `Manager` groups; `is_staff` alone is not enough.
- This recovery build includes core check-in, vehicle history, wash queue, services, expenses, reports, audit logs and camera-device/detection foundations. It is not yet a production ANPR integration: the DVR stream and plate-recognition engine must be configured and tested against the actual camera/DVR.


## Improvements in this build
- Employee register for adding active/inactive wash workers.
- Cashier check-in supports assigning multiple workers to one wash visit. A visit can have one, several, or no assigned workers.
- Worker names are shown on the wash ticket, cashier queue, management reports, and printed receipt.
- Management reports filter by date range, plate, status, service, and worker; they show paid revenue, date-range expenses, and net after expenses.
- Expense register filters by date range, category, and user who recorded the expense.
- Completed / Released vehicle register filters by plate, stage, worker, and completion/release date.
- Receipt print stylesheet targets 80 mm thermal paper. Select the 80 mm paper size in the printer driver if it is not detected automatically.

After extracting this updated ZIP over a clean project folder, run `python manage.py migrate` to create the employee table and visit-worker relation. Then add workers from **Workers** in the management navigation. Existing visits remain valid and simply have no assigned worker until new assignments are made.


## Registration and vehicle release records
Every wash visit records its registration timestamp (`created_at`). The workflow also records wash start, wash completion, payment and vehicle release timestamps. When a staff member releases a paid vehicle, the system records the releasing user. The visit detail and Completed & Released register display these timestamps. A separate 80mm Vehicle Release Receipt is available from a released visit and from the Completed & Released register.

After updating, run `python manage.py migrate` to add the release-user field. Existing visits retain their registration and release timestamps where already recorded; the new releasing-user field will be blank for releases made before this update.


## Worker commissions (new)
- **Entering commission:** at **Cashier** check-in and on **+ New Wash**, every active worker is listed with a tick box and a *Commission (UGX)* box. Tick the workers who wash the car and enter what each earns for that car. An empty box uses the worker's *usual commission* (set under **Workers → Edit**).
- **Changing it later:** the ticket page has a *Worker commission* card with **Edit workers / commission**. Cashiers can edit until the wash is completed; managers can edit any time. A line that has already been paid out is locked.
- **Evening payout page:** **Commissions** (managers). Defaults to today. Filters: dates, worker, owed/paid/all, customer paid/not paid, plate. Shows earned / paid / still owed per worker, every commission line, and the payments made. **Pay** opens a screen where you tick the cars to settle, choose Cash / MTN / Airtel, and record the payment; an 80 mm signed slip is printed. A car's commission becomes payable once the wash is **Completed**. CSV download is available.
- **Reports:** show commission earned, still owed and paid out, a per-worker summary, the commission on every wash line, and collections by payment method. **Net = revenue − expenses − commission paid.** Reports can be downloaded as CSV.

## Other additions in this build
- Cancel a ticket with a recorded reason (managers; unpaid tickets only; blocked if commission was already paid on it).
- Workers can now be edited / deactivated from the **Workers** page (previously only via /admin).
- Dashboard shows commission earned today, paid today and owed.
- Navigation shows the manager links only to Owner/Manager users (it previously showed them to any staff user whose clicks were then refused).
- Automated tests: `python manage.py test wash`.

Run `python manage.py migrate` after copying these files over your project (it adds commission tables only; no existing data is changed). Cars registered before this update have workers but no commission lines; open the ticket and use **Edit workers / commission** if you want to back-fill them.


## Yard controller (new) and security
- **Yard Control** (`/yard/`): a phone-friendly screen for the person who controls the yard. Four stages — *Waiting*, *Being washed*, *Finished (waiting for payment)*, *Paid (ready to release)* — with one big button per car: **Start washing**, **Finished washing**, **Release vehicle**. It shows no prices or payments, and a finished-but-unpaid car cannot be released. It refreshes itself every 20 seconds. It installs as its own app ("44 Yard") from that page.
- Give that person a login with the **Yard** role: `python manage.py setup_roles` then `python manage.py create_staff_user NAME --role yard`. A Yard user cannot open any other page.
- Security hardening for the LAN is described in **SECURITY.md** — please read it, especially the HTTPS section.


## Start automatically when the computer turns on
Run **once**, as administrator, in the project folder:

    powershell -ExecutionPolicy Bypass -File .\install_autostart.ps1

It asks for the Windows password of the account that runs the server (the account must have a password), then:
- creates a scheduled task that starts the server 30 seconds after boot — nobody has to sign in or click anything;
- restarts it within a minute if it ever stops;
- opens the firewall port on the **Private** network profile only;
- starts it right away. Progress and errors are in `logs\server.log`.

Add `-WithCaddy` to also start Caddy (HTTPS) at boot. Put settings such as `SPA_ALLOWED_HOSTS` in `server_settings.bat` (copy `server_settings.example.bat`); both start scripts read it. To stop auto-start run `uninstall_autostart.ps1`. After updating the system files, restart the task (or reboot) so the new version runs: `Restart-Computer`, or `Stop-ScheduledTask '44 Auto Spa Server'; Start-ScheduledTask '44 Auto Spa Server'` (this leaves the old python.exe running unless it is ended in Task Manager — a reboot is simplest).

Also set the computer's BIOS/power option "Restore on AC power loss" to **Power On**, and Windows Update's active hours, so a power cut or an update restart does not leave the shop without a server.

## Offline shop + Railway cloud synchronization

This build supports a dual-database setup. The shop computer continues to use local SQLite and serves the cashier over the LAN, so a loss of internet does not stop shop operations while the PC and local network remain available. Railway uses PostgreSQL. The local background worker exchanges durable changes with Railway approximately every 8 seconds and retries after internet returns. Both sides can edit business records; the shop worker pushes local changes and pulls remote changes.

Follow **RAILWAY_SETUP.md** for the Railway PostgreSQL variables, local `server_settings.bat`, initial backfill, and Windows auto-start tasks. The sync endpoint requires the same long random `SPA_SYNC_SHARED_SECRET` on both sides. Do not point the local shop app at Railway's `DATABASE_URL`.
#   4 4 a u t o s p a  
 