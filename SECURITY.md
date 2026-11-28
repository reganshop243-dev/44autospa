# 44 Auto Spa — securing the system on your LAN

## What the system now does by itself
| Protection | Detail |
|---|---|
| Roles | **Yard** users can open only the Yard Control screen. Every other page and action is refused, even if they type the address. Managers/Owners keep full access; users with no group behave as cashiers (as before). |
| Sign-in lock-out | 5 wrong passwords for one username from one device (or 20 for any username) locks that device for 10 minutes. Every attempt is shown on **Audit → Recent sign-in attempts**. |
| Admin hidden | `/admin/` only works from the server computer. Other devices get "not found". Change the address with `SPA_ADMIN_URL`, or allow the LAN with `SPA_ADMIN_FROM_LAN=1` (not recommended). |
| Secret key | Generated randomly on first start and kept in `.secret_key` (not in the code). **Never copy that file anywhere.** |
| Debug off | Errors no longer show source code and settings to anyone on the network. |
| Allowed addresses | Only addresses listed in `SPA_ALLOWED_HOSTS` work (default: `127.0.0.1`, `localhost`, `192.168.1.30`). |
| Sessions | HttpOnly, SameSite cookies; sessions last 14 hours (a shift). Passwords need 10+ characters. |
| Browser protections | Content-Security-Policy, no framing (clickjacking), no-sniff, and business pages are marked no-store so they are not kept in browser caches. |
| Safe status changes | Two people pressing the same button at once cannot corrupt a car's status. |

## The most important step: HTTPS
On plain `http://` anyone connected to your Wi-Fi/LAN can read passwords and data as they travel. Only HTTPS fixes that. It is also **required for phones to install the Yard app as a real PWA**.

1. Install Caddy on the server computer. Copy `Caddyfile.example` to `Caddyfile`, put your server's LAN address in it, run `caddy run`.
2. Start the app with: `SPA_BEHIND_PROXY=1`, `SPA_HTTPS=1`, `SPA_ALLOWED_HOSTS=192.168.1.30`, `SPA_CSRF_TRUSTED_ORIGINS=https://192.168.1.30`, then `python serve.py`. (PowerShell: `$env:SPA_HTTPS="1"`.)
3. Caddy makes its own certificate authority. Install Caddy's root certificate (`root.crt`, in Caddy's data folder) on each phone/computer once, so the browser trusts the address. Without this the browser shows a warning.
4. Open `https://192.168.1.30/`. On the yard phone open `/yard/` and choose **Install app / Add to Home screen**.

Give the server a fixed LAN address (reserve it in the router) so the certificate keeps matching.

## Running the server
Use `start_server.bat` (or `python serve.py`) instead of `manage.py runserver`. Run `python manage.py setup_roles` once, then create logins:

    python manage.py create_staff_user kato --role yard
    python manage.py create_staff_user grace --role cashier
    python manage.py create_staff_user owner2 --role manager

## Checklist for the server computer (the part software cannot do)
- Windows Firewall: allow only the one port (8000, or 443 with Caddy) and only on the **Private** network profile.
- Wi-Fi: WPA2/WPA3 with a strong password; change the router admin password; turn off WPS; keep guest devices on a separate guest network.
- The `.secret_key` file and `db.sqlite3` must not be shared or placed in a shared folder.
- Back up daily (`python manage.py backup_database`) to a USB drive kept elsewhere.
- Give each person their own login. Never share the owner login. Disable (untick *Active*) the login of anyone who leaves.
- Keep Windows, Python and `pip install -r requirements.txt --upgrade` up to date.
- Camera/DVR: keep it on its own network or at least with a changed default password.

## Honest limits
This makes the system hard to attack from other devices on the LAN. It cannot protect against someone who can sit at the server computer, who knows a staff password, or who has the router password. Physical access and good passwords matter most.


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


## Online server (Railway)
The online copy has its own protections: HTTPS only (HSTS), secure cookies, the Django admin page switched off, sign-in lock-out by the visitor's real address, and a sync door that opens only with the shared secret. See RAILWAY.md and SYNC.md. Keep `SPA_SYNC_TOKEN` and `SPA_SECRET_KEY` private (never in GitHub).
