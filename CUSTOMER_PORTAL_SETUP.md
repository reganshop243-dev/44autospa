# 44 Auto Spa Customer Portal

## Features
- Private customer accounts are tied to an existing `Customer` record.
- Customers can see only vehicles and wash visits linked to their own customer record.
- Visit status refreshes every 15 seconds; the page refreshes periodically to discover newly checked-in visits.
- Customers can submit a vehicle collection/pickup request with address, contact number, vehicle and instructions.
- Staff can review and update requests from **Customer pickups** on the staff dashboard.
- A separate customer PWA manifest and service worker keep the customer install experience separate from the staff PWA.
- Staff can open **Customer QR sticker** to print or download a QR PNG for `/customer/install/`.

## Customer account activation
1. Register the customer's name and phone against the vehicle during cashier check-in.
2. Open the new wash ticket. If the customer has no portal account, a one-time 8-digit activation code appears in the staff ticket page.
3. Give the customer the code and their ticket number.
4. Customer scans the sticker QR, chooses **Open customer portal**, then **Activate your customer account**.
5. Customer enters the same phone number, ticket number, activation code and creates a password of at least 10 characters.
6. The activation code is stored as a password hash, expires after seven days and can be used once. The portal account is stored separately from staff logins.

The code is shown once in the staff browser session. If it is lost or expires, staff can generate a fresh code from the same wash ticket, provided the customer has not activated an account yet.

## Deployment
- Install dependencies from `requirements.txt`; `qrcode[pil]` is required to render downloadable QR images.
- Run `python manage.py migrate` on Railway and the local installation.
- Deploy over HTTPS. Customer login uses Django sessions and CSRF protection; do not expose the portal over plain HTTP on public networks.
- Ensure the existing sync worker is running continuously. Customer portal reads from the online database. Local ticket/status changes are emitted through the existing event sync; the status transition path now explicitly saves the updated visit through `SyncTrackedModel`.
- Print the QR sticker only after deploying to the final public domain. The QR encodes the current host's `/customer/install/` URL, so a local-development QR would point to the local server.
- Confirm Railway and the local node run the same migration before enabling the customer portal.

## Security boundaries
- Customer endpoints use a separate customer account session; they do not use staff authentication.
- Customer history and status APIs filter by the authenticated account's `Customer` foreign key.
- Pickup requests validate that a selected vehicle belongs to the authenticated customer.
- Login and claim attempts are rate-limited by IP using the existing login-attempt table; portal pages are marked no-cache.
- The 8-digit claim code is handed to the customer by staff. This project does not currently have an SMS OTP provider configured, so it does not claim to verify phone ownership by SMS.
