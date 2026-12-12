# Admin panel

URL: `/admin`. Sign in with `ADMIN_USERNAME` and the password whose hash is in
`ADMIN_PASSWORD_HASH`.

## Signing in

- On the main page, click the **lock icon** in the header or **Admin login** in
  the footer. A sign-in popup opens over the page (a bottom sheet on phones).
- A wrong password shows the error in the popup; a correct one opens the
  dashboard. If you are already signed in, the links go straight to `/admin`.
- Close the popup with **×**, Esc, or a click outside it.
- Without JavaScript, the same links open the plain `/admin` sign-in page.

How it works: the popup reads its CSRF token from `GET /admin/session`, which
only answers this site's own pages (`Sec-Fetch-Site: same-origin`, otherwise
403) and is never cached. It then posts to `/admin/login` asking for JSON
(`{"ok": true, "redirect": "/admin"}`, or 401/429 with an error). The plain form
posts to the same endpoint and gets HTML.

## Navigation and mobile

Every admin page has a sticky bar with **← Back** and **Home**. Home opens the
main page. Back returns to the page you came from on this site, or the main
page if you opened `/admin` directly or came from another admin page (for
example after an upload).

On phones the header stacks, inputs and buttons are full width with 16px text
(so iOS doesn't zoom in), and the message table, chat log and certificate forms
wrap to the screen width.

## Password

Change the password with:

```powershell
uv run python -m scripts.set_admin_password --username you@example.com
```

Access requires the admin role and a login younger than 8 hours (ABAC). Login
locks after 5 failures. Every form carries a CSRF token.

## Messages

Every contact-form submission is stored in Postgres and listed here. The form
has a honeypot field and a limit of 3 messages per session. Set the `SMTP_*`
settings and `CONTACT_NOTIFY_TO` to also receive messages by email. You can also
list them from a terminal:

```powershell
uv run python -m scripts.list_contacts
```

The command prints messages to the terminal (stdout), not to the logs.

## Visitor chats (live)

The **Visitor chats** section shows what visitors asked and what the assistant
answered, newest conversation first. It refreshes itself every 5 seconds (a
pulsing **● live** marker shows it is connected), so new questions appear
without reloading the page. Polling pauses while the tab is hidden.

- Click a conversation to expand it. It stays open across refreshes.
- Each turn shows the time in IST, the outcome (`answered`, `cached:semantic`,
  `out of scope`, `blocked`, ...) and the cited resume pages.
- Only the newest **50 conversations** are kept (`CHAT_LOG_MAX_CONVERSATIONS`;
  `0` turns the history off). Older ones are deleted on every new chat.

What is stored, and what isn't:

| Stored | Not stored |
| --- | --- |
| The question **after** the input guardrails (card numbers already redacted; emails and phone numbers are kept) | The raw question |
| The answer, outcome, cited pages, time | Blocked prompt-injection text (shown as `[blocked by input guardrails]`) |
| A one-way SHA-256 hash of the session ID, to group turns | The session ID, IP address, or anything linking a chat to a contact message |

The page fetches `/admin/chats` (JSON, `Cache-Control: no-store`), which
requires a signed-in admin (`admin:read_chats` permission). If the admin
session expires, the page reloads to the sign-in form. Visitor text is rendered
with `textContent`, never as HTML.

## Replace the resume

Upload a PDF (max 10 MB, text-based, not encrypted). The app:

1. checks the type: the browser must send it as `application/pdf` (or
   `application/x-pdf`) with a `.pdf` name, and the content must start with
   `%PDF-`; anything else is refused with "Only PDF files can be uploaded";
2. validates it, swaps it in atomically, and keeps the old one as a backup;
3. saves it to object storage with its SHA-256 before anything else happens. If
   storage fails, the old PDF is put back and the page says the new resume "couldn't
   be saved to storage, so it was not published", because storage is the only copy
   that survives a restart;
4. shows visitors a "new resume coming soon within 10 minutes" page with contact
   details and re-indexes in the background;
5. sends any new certificates in the PDF to the review queue;
6. if indexing fails, restores the backup on disk and in storage.

## Certificates

Certificates are extracted from the resume's CERTIFICATIONS section as validated
Pydantic v2 models and stored as **pending**. They appear on the site only after
you approve them. You can also add a certificate by URL, which publishes it
straight away. Icons come from the certificate site's favicon through an
SSRF-safe proxy, with a letter badge as the fallback.

On the site, approved certificates are shown as cards: the icon, the name, the
issuer and a link to verify it with the issuer. Above them, Vera, the certificate
agent, explains the flow to visitors: she reads the certifications in the resume
and sends each new one for your review, and only approved ones appear. The icon
comes from the certificate's URL, so a certificate hosted on Credly shows
Credly's icon; edit the URL in the admin panel to change it.
