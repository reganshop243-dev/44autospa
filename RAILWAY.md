# Putting 44 Auto Spa online on Railway

The **shop computer keeps working exactly as now** (even with no internet). Railway holds a second copy that you can open from anywhere. The two copies keep each other up to date automatically (see **SYNC.md**).

You need: a Railway account, a (private) GitHub account, and about 30 minutes.

## 1. Put the project on GitHub
1. Create a **private** repository on GitHub.
2. Upload the project folder to it. The included `.gitignore` already keeps your database, `.secret_key` and `.venv` out. **Never upload `db.sqlite3` or `.secret_key`.**

## 2. Create the project on Railway
1. railway.com → **New Project → Deploy from GitHub repo** → choose your repository. Railway finds the `Dockerfile` and builds it.
2. In the same project press **+ New → Database → Add PostgreSQL**.

## 3. Set the variables (app service → *Variables*)
| Variable | Value |
|---|---|
| `DATABASE_URL` | `${{Postgres.DATABASE_URL}}` (use Railway's "Add reference" so the name of your database service is filled in) |
| `SPA_SECRET_KEY` | a long random text (make one with the command below) |
| `SPA_SYNC_TOKEN` | another long random text. **You will paste the same text on the shop computer.** Keep it private: it is the key that lets the shop server send data. |

Make a random value on the shop computer (PowerShell):

    .\.venv\Scripts\python.exe -c "import secrets; print(secrets.token_urlsafe(48))"

Do not set `PORT`, `RAILWAY_PUBLIC_DOMAIN` or `SPA_HTTPS`: Railway provides what is needed and the system turns on HTTPS-only cookies by itself.

## 4. Give it an address
App service → **Settings → Networking → Generate Domain**. You get something like `https://spa-production.up.railway.app`. (Optionally set the health check path to `/health/`.)

When the deployment finishes, open `https://<your address>/health/` — it must say `ok`. The login page is at `/login/`.

## 5. Connect the shop computer
1. Copy `server_settings.example.bat` to `server_settings.bat` and add (use your own address and token):

        set SPA_SYNC_PEER_URL=https://spa-production.up.railway.app
        set SPA_SYNC_TOKEN=the-same-long-secret-you-put-on-railway

2. Update the files, then in PowerShell in the project folder:

        .\.venv\Scripts\python.exe -m pip install -r requirements.txt
        .\manage.bat migrate

   `migrate` marks all your existing cars, payments, workers, etc. to be copied online.
3. Restart the server (or the computer, if auto-start is installed). The menu bar now shows **SHOP · Synced**. The first copy of your existing data takes a minute or two.
4. Open your Railway address and sign in with **the same username and password you use in the shop**: your logins are copied online too.

Check anytime with `.\manage.bat sync_status`, or the **Sync** page in the menu.

## Things to know
- **Admin page:** the Django `/admin/` page is switched off online (it simply does not exist there). Create or disable logins **on the shop server**; they copy online automatically.
- **Cost:** Railway charges for what you use. A small system like this is usually a few dollars a month, but check Railway's current pricing. The shop server contacts it every few seconds, so the online server stays awake (that is intended).
- **Changing code later:** push to GitHub and Railway redeploys. The online database tables update themselves on start.
- **Yard phone:** on the shop Wi-Fi use the shop server; away from the shop (or if you prefer) the Railway address works too, and because it has a real HTTPS certificate the phone can install the Yard app from it with no extra certificate steps.
- **Railway's own docs** (variables, domains, databases): docs.railway.com.

## Customer SMS (Yoola)

Set these variables on the 44 Auto Spa Railway service (Railway variables are service-specific):

- `YOOLA_API_KEY` = the same Yoola API key used by Dora's Dental Gem
- `YOOLA_SENDER_ID` = `YoolaSMS` (or the approved sender ID on your Yoola account)
- `YOOLA_API_URL` = `https://yoolasms.com/api/v1/send`

The app sends a registration SMS when a wash ticket is created and a release SMS when the vehicle is released. New tickets use unique six-digit numeric ticket numbers; the ticket number is also the one-time customer account activation code. Existing customer accounts continue to sign in with their phone number and existing password.

