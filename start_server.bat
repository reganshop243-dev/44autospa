# Two databases, always in step: shop server <-> online server

There are two complete copies of the system:

| | Shop server | Online server (Railway) |
|---|---|---|
| Where | the computer in the shop | the internet |
| Database | SQLite file (`db.sqlite3`) | PostgreSQL |
| Needs internet? | **No** | — |
| Used for | daily work: cashier, yard, payments | looking at reports from anywhere (and a safe off-site copy) |

Every change on one is copied to the other: **within about a second from shop to online, and within about 5-8 seconds from online to shop**. If the internet is down the shop keeps working normally; the changes wait in a queue and are sent automatically, in order, when the internet returns. The menu bar shows the state: **SHOP · Synced**, **Syncing – 12 waiting**, or **Offline – 12 change(s) waiting to sync**.

## What is copied
Customers, vehicles, services and prices, workers, tickets (with their service lines and workers), payments, commissions and commission payouts, expenses, and the audit log. **Logins** are copied one way, shop → online (so create, disable or change passwords on the shop server).
Not copied: camera detections, sign-in attempt records, and the sync bookkeeping itself.

## What happens when both sides changed the same thing
You do not have to do anything for the system to stay consistent; it always ends with both copies identical.
- **Same record edited on both sides:** the version with more changes wins; if equal, the later one. Because a car moves forward step by step (Waiting → Washing → Completed → Paid → Released), the furthest-along version normally wins.
- **Same car or service created on both sides** (same plate, same service name): merged into one.
- **Both sides took a payment for the same ticket:** only one payment can exist per ticket, so one is kept — **and you are told**: open **Sync** in the menu and look at *Conflicts*. Check which one is right and correct the books/cash if needed.
- **A ticket deleted on one side but already paid on the other:** the ticket is kept.
- Every such case is listed on the **Sync** page (managers only) with plain wording; press *Mark all reviewed* when you have looked.

**Best practice:** do payments and commission payouts in one place at a time — normally the shop. Use the online copy mainly to look at reports. Then conflicts almost never happen.

## Commands (use `manage.bat` on the shop computer so your settings are applied)
| Command | Use |
|---|---|
| `manage.bat sync_status` | show last sync, how many changes wait, conflicts |
| `manage.bat sync_now` | send/receive right now and report |
| `manage.bat sync_bootstrap` | after the *online* database was emptied or replaced: queue everything again, then run `sync_now` |
| `manage.bat sync_restore` | after the *shop computer* was replaced: on the new, empty system (settings + `migrate` done) this copies everything back from online |

## Replacing a broken shop computer
1. Install the system on the new computer (README), copy `server_settings.bat` (same token and address).
2. `manage.bat migrate`
3. `manage.bat sync_restore` — everything, including logins, comes back from Railway.
4. Start the server.
Anything done on the dead computer while offline and **never synced** cannot be recovered from Railway — another reason to keep the shop computer connected most of the time and keep USB backups (`manage.bat backup_database`).

## Settings (all optional; in `server_settings.bat` on the shop, Variables on Railway)
| Name | Meaning |
|---|---|
| `SPA_SYNC_PEER_URL` | (shop) the Railway address |
| `SPA_SYNC_TOKEN` | (both) the shared secret, 24+ characters, identical on both |
| `SPA_SYNC_INTERVAL` | (shop) seconds between "any news online?" checks; default 5 |
| `SPA_SYNC_USERS` | `0` on either side stops logins being copied online |
| `SPA_NODE_NAME` | the label in the menu bar (SHOP / ONLINE) |

## Security of the sync
- The online server accepts sync requests only with the shared secret; wrong secrets are refused and, after repeated attempts, the sender is blocked for 10 minutes.
- Everything travels over HTTPS (Railway provides the certificate).
- Password *hashes* (not passwords) of your staff are stored online. Turn that off with `SPA_SYNC_USERS=0` if you prefer, but then people sign in online only if you create their login there.
- Treat the secret like a password. If it leaks, change it on Railway and in `server_settings.bat`, and restart both.

## Limits (honest)
- This is built for a small shop with one shop server plus the online copy. It is not meant for several shop servers.
- If the shop computer's clock is badly wrong, "later wins" ties can pick the wrong version; keep Windows time automatic.
- Edits made to the database by hand (for example with the admin page *and* raw database tools) are tracked; direct SQL outside the system is not.
- If a server is offline for many months, run `sync_bootstrap` on the side that has the newer data before reconnecting.
