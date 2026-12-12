# What changed: mobile screens, yard washer assignment, queue filters, sync fix

## Wash queue (`/queue/`)
- Opens on **today's cars**. Filters: dates, plate/ticket, worker, stage. Stage chips show counts. A note appears when cars from earlier days are still not released.
- Buttons by stage: Waiting → **Start washing**; Washing → **Finish washing**; Finished → **Take payment**; Paid → **Release** (asks to confirm). You return to the same filtered list after each action.

## Yard (`/yard/`, phone first)
- Four stage tabs with counts (Waiting / Washing / Finished / Release), big buttons, plate search, refreshes itself (never while someone is choosing washers).
- **Assign washers**: the yard controller ticks the washers for a car. No money is shown or typed. Each new washer gets their *usual commission* (set it on **Workers → Edit**); amounts the cashier already entered are kept. A finished car that already has washers can only be changed by the cashier/manager.

## Phones: lists no longer disappear
The layout hid every table on screens under 760 px, so Wash Queue, Reports, Expenses, Commissions and others looked empty. Tables now become labelled cards, filters fold into a **Filters** box, money is shown as 3,150,000, and Expenses has Today / This week / This month / All time chips plus a **＋ Expense** button.

## Staff logins (`More → Staff logins`, managers)
Logins are per server and are not copied by the sync. Create the yard controller's login **on the online server** (that is where the yard phone signs in): username, password (10+ characters), role *Yard controller*. Roles: Owner, Manager, Cashier, Yard.

## Sync fix (important)
Actions that update several rows at once (move a car to Washing/Completed/Released, link a commission to a payout, add service lines to a ticket) skipped Django's save signals, so **no sync event was created** and they never reached the other server. They now create events like any other change. Verified end to end with the existing `run_sync` worker: registered at the shop → assigned/started/finished from the online yard → paid at the shop → released from the online yard → shop shows Released, online and shop identical.
No database migration is needed. Deploy to Railway first, then update the shop computer.
