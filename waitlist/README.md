# REINS Edu waiting list

Some lecturers can't install REINS Edu: they have no computer that stays on
during class, no permission to install software, or they don't want a
terminal. The project page has a short form for them, so they hear when a
hosted version is ready. This folder is the small Cloudflare Worker behind
that form, with a D1 database.

| Address | What it does |
|---|---|
| `POST /api/waitlist` | A sign-up from the project page (JSON). |
| `GET /admin` | The list, newest first, with a delete button per row. Password protected. |
| `GET /admin/export.csv` | The list as a CSV file that opens correctly in Excel, Hebrew included. |
| `POST /admin/delete` | Deletes one row (the admin page's button). |

## What is stored, and what isn't

Each row holds exactly what the form asks for, plus the day it was sent:

- name, email, institution, course (optional), estimated number of students (optional);
- the reason the install doesn't suit them (no computer that stays on during
  class, no permission to install software, not comfortable with a terminal,
  or other, with their own words);
- the consent tick (always true: without it nothing is stored);
- the page's language (`en` or `he`);
- the date, as `YYYY-MM-DD` in UTC. No time of day.

Nothing else is stored. The Worker never writes down the client's IP address,
user agent, referrer, location or any other request metadata. Persistent
Workers Logs and traces are turned off in `wrangler.jsonc` for the same
reason: they would keep each request's metadata for days. An email address
that is already on the list keeps its first row, and the form answers the same
either way, so it doesn't reveal who signed up.

The form has a hidden field that people don't see and bots fill in. A
sign-up with that field filled gets the normal "thank you" answer, and
nothing is stored.

### The rate limit

Sign-ups are limited per client with the
[Workers Rate Limiting binding](https://developers.cloudflare.com/workers/runtime-apis/bindings/rate-limit/):
3 tries a minute (`SIGNUP_LIMITER`), and 20 admin requests a minute
(`ADMIN_LIMITER`, against password guessing). The key is a SHA-256 hash of the
client's address. Cloudflare's rate limiter holds the count for one period;
the Worker writes it nowhere.

The binding's period can only be 10 or 60 seconds, so it can't count per hour.
A true hourly count per client would mean keeping something that identifies
the client for an hour, which this Worker doesn't do. Instead:

- 3 tries a minute per client stops a script from one address quickly;
- `DAILY_CAP` (a var, 200 by default) caps new sign-ups per day for the whole
  list. It counts rows by their date, so it needs no data about anyone. When
  it is reached, the form says so and shows the email address instead;
- the honeypot catches the simple bots before they reach the database.

The limiter is approximate and counts per Cloudflare location, which is fine
for a form like this. `namespace_id` in `wrangler.jsonc` must be unique within
the Cloudflare account; change it if another Worker there already uses 48101
or 48102.

## One-time setup

You need Node.js 22.12 or later. Run everything in this folder (`waitlist/`).
Wrangler is pinned in `package.json`; `npm ci` installs exactly that version.

```bash
cd waitlist
npm ci

# 1. Sign in to Cloudflare (opens the browser).
npx wrangler login

# 2. Create the database, then paste the database_id it prints into
#    wrangler.jsonc, in place of REPLACE-ME-WITH-THE-ID-FROM-wrangler-d1-create.
#    If it offers to add the database to the config file, answer no: the
#    binding (DB) is already there and only needs the id.
npx wrangler d1 create reins-waitlist

# 3. Create the table in the real database.
npx wrangler d1 migrations apply reins-waitlist --remote

# 4. Deploy. Wrangler prints the address, https://reins-waitlist.<your-subdomain>.workers.dev
npx wrangler deploy

# 5. Set the admin password. It is typed at the prompt, never on the command line.
#    Use a long random one, e.g. the output of: openssl rand -base64 24
npx wrangler secret put WAITLIST_PASSWORD
```

Until step 5, the admin pages refuse everyone. `wrangler secret put` deploys a
new version by itself, so no second deploy is needed.

Then point the form at the Worker. Both project pages read the address from
one attribute on the form, `data-endpoint`, in `site/index.html` and
`site/he/index.html`:

```html
<form id="waitlist-form" data-endpoint="https://reins-waitlist.REPLACE-ME.workers.dev/api/waitlist">
```

Put in your real `workers.dev` address (keep `/api/waitlist` at the end).

## Reading and exporting the list

- Open `https://reins-waitlist.<your-subdomain>.workers.dev/admin`. The browser
  asks for a user name and password: the user name can be anything (`admin`),
  the password is `WAITLIST_PASSWORD`.
- **Download CSV** on that page (or `/admin/export.csv`) saves the whole list.
  The file is UTF-8 with a byte order mark, so Excel shows Hebrew names
  correctly. Cells that start like a formula (`=`, `+`, `-`, `@`) get a `'` in
  front, so Excel never runs them.
- From the terminal, without the browser:

  ```bash
  npx wrangler d1 execute reins-waitlist --remote \
    --command "SELECT id, created, name, email, institution, reason FROM signups ORDER BY id DESC"
  ```

## Deleting a row

When someone asks to be removed, open `/admin` and click **Delete** on their
row. The button only works from the admin page itself (the Worker checks that
the request comes from its own origin), so another site can't delete rows
through your signed-in browser. The admin pages allow 20 requests a minute,
so after many deletions in a row, wait a minute. From the terminal:

```bash
npx wrangler d1 execute reins-waitlist --remote --command "DELETE FROM signups WHERE email = 'name@example.com'"
```

To change the password: `npx wrangler secret put WAITLIST_PASSWORD` again. To
turn the admin pages off: `npx wrangler secret delete WAITLIST_PASSWORD`.

## Local development and the smoke test

Nothing here needs a Cloudflare login. The local database lives in
`.wrangler/` (git-ignored).

```bash
npm ci
# A local admin password, in .dev.vars (git-ignored, never committed):
umask 077 && printf 'WAITLIST_PASSWORD="%s"\n' "$(openssl rand -hex 16)" > .dev.vars
npx wrangler d1 migrations apply reins-waitlist --local
npx wrangler dev --local --port 8797 --ip 127.0.0.1

# In another terminal:
npm test        # node test/smoke.mjs, against http://127.0.0.1:8797
```

The smoke test covers a valid sign-up, the validation errors, the honeypot,
CORS for allowed and other origins, the admin password (401 without it or
with a wrong one, 200 with the right one), the CSV, deleting, and the rate
limit (the local runtime simulates the binding). It uses made-up client
addresses, so its rows stay in the local database only.

The pages accept requests from `https://shpanier.github.io`,
`https://reins-edu.org`, `https://www.reins-edu.org`, and `http://localhost` or
`http://127.0.0.1` on any port, for testing the project page locally.

`compatibility_date` is the newest date the pinned Wrangler's local runtime
supports, so `wrangler dev` runs what production runs. Move it forward
together with Wrangler, then run the smoke test.

## Once reins-edu.org exists

The project page will move to `reins-edu.org` on GitHub Pages, with its DNS
records at Cloudflare set to **DNS only** (grey cloud), as GitHub Pages needs
for its own HTTPS certificate. That decides how the Worker gets an address on
the domain.

**Recommended: a subdomain of its own.** A Workers Custom Domain creates its
DNS record and certificate by itself and leaves the GitHub Pages records
alone. Add to `wrangler.jsonc`:

```jsonc
"routes": [
  { "pattern": "waitlist.reins-edu.org", "custom_domain": true }
]
```

then `npx wrangler deploy`, and set the form's `data-endpoint` to
`https://waitlist.reins-edu.org/api/waitlist`. The admin page is then at
`https://waitlist.reins-edu.org/admin`.

**The path on the main domain, `reins-edu.org/api/waitlist`.** A Worker route
runs only on a hostname whose DNS record is **proxied** (orange cloud), so
this works only if `reins-edu.org` itself goes through Cloudflare's proxy,
not DNS only. If you choose that:

```jsonc
"routes": [
  { "pattern": "reins-edu.org/api/waitlist", "zone_name": "reins-edu.org" }
]
```

then `npx wrangler deploy`, and set `data-endpoint` to `/api/waitlist` (the
same site). Only that path reaches the Worker; the admin pages stay at the
`workers.dev` address. With the proxy on, set SSL/TLS to **Full** in
Cloudflare (Flexible makes GitHub's HTTPS redirect loop), and note that
GitHub may then fail to issue or renew its own certificate for the domain,
because the domain no longer points at GitHub's addresses. That is why the
subdomain is the recommended way.

Either way, both `https://reins-edu.org` and `https://www.reins-edu.org` are
already allowed origins.
