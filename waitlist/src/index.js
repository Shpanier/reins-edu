// The waiting list for a hosted REINS Edu: a Cloudflare Worker with a D1 database.
//
//   POST /api/waitlist        a sign-up from the project page (JSON, CORS)
//   GET  /admin               the list, newest first (HTTP Basic, WAITLIST_PASSWORD)
//   GET  /admin/export.csv    the list as CSV for Excel (UTF-8 with a BOM)
//   POST /admin/delete        remove one row (same-origin form)
//
// Privacy: a row holds the form's fields and the day it was sent, nothing else.
// The client's address is used only, hashed, as the rate limiter's key; it is never
// written anywhere, and neither is the user agent or any other request metadata.

const ALLOWED_ORIGINS = new Set([
  "https://shpanier.github.io",
  "https://reins-edu.org",
  "https://www.reins-edu.org",
]);
// Local testing: http://localhost or http://127.0.0.1, on any port.
const LOCAL_ORIGIN = /^http:\/\/(localhost|127\.0\.0\.1)(:\d{1,5})?$/;

const REASONS = {
  no_computer: "No computer that stays on during class",
  no_install: "No permission to install software",
  no_terminal: "Not comfortable with a terminal",
  other: "Other",
};

const LIMITS = { name: 100, email: 254, institution: 150, course: 150, reason_other: 300 };
const MAX_STUDENTS = 10000;
const MAX_BODY_BYTES = 8 * 1024;

// A sane check, not RFC 5322: something@domain.tld, no spaces, a letters-only top-level domain.
const EMAIL = /^[^\s@"(),:;<>[\]\\]{1,64}@(?=.{4,253}$)(?:[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?\.)+[A-Za-z]{2,63}$/;
// Control characters and the bidi embedding, override and isolate characters, which could make
// a row on the admin page read differently from what it holds.
const STRIP = /[\u0000-\u001f\u007f-\u009f‪-‮⁦-⁩]/g;

const SECURITY_HEADERS = {
  "X-Content-Type-Options": "nosniff",
  "X-Frame-Options": "DENY",
  "Referrer-Policy": "no-referrer",
  "Cache-Control": "no-store",
};
const API_CSP = "default-src 'none'; frame-ancestors 'none'; base-uri 'none'";

export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    try {
      if (url.pathname === "/api/waitlist") return await waitlist(request, env);
      if (url.pathname === "/admin" || url.pathname === "/admin/") return await admin(request, env, adminPage);
      if (url.pathname === "/admin/export.csv") return await admin(request, env, exportCsv);
      if (url.pathname === "/admin/delete") return await admin(request, env, deleteRow);
      return json({ ok: false, error: "not_found" }, 404);
    } catch (err) {
      // Only the error and the path: no request metadata.
      console.error(JSON.stringify({ message: "unhandled error", path: url.pathname,
        error: err instanceof Error ? err.message : String(err) }));
      return json({ ok: false, error: "server" }, 500);
    }
  },
};

// --- POST /api/waitlist ----------------------------------------------------------------------

async function waitlist(request, env) {
  const origin = request.headers.get("Origin") || "";
  const allowed = isAllowedOrigin(origin);
  const cors = allowed ? corsHeaders(origin) : { Vary: "Origin" };

  if (request.method === "OPTIONS") {
    if (!allowed) return json({ ok: false, error: "origin" }, 403, { Vary: "Origin" });
    return new Response(null, {
      status: 204,
      headers: {
        ...SECURITY_HEADERS,
        ...cors,
        "Access-Control-Allow-Methods": "POST, OPTIONS",
        "Access-Control-Allow-Headers": "Content-Type",
        "Access-Control-Max-Age": "86400",
      },
    });
  }
  if (request.method !== "POST") {
    return json({ ok: false, error: "method" }, 405, { ...cors, Allow: "POST, OPTIONS" });
  }
  // Every browser sends Origin with a POST. Without an allowed one, the request isn't from the page.
  if (!allowed) return json({ ok: false, error: "origin" }, 403, cors);

  if (!(await underLimit(env.SIGNUP_LIMITER, "signup", request))) {
    return json({ ok: false, error: "rate_limited" }, 429, { ...cors, "Retry-After": "60" });
  }

  const type = request.headers.get("Content-Type") || "";
  if (!/^application\/json\s*(;|$)/i.test(type)) return json({ ok: false, error: "content_type" }, 415, cors);

  let body;
  try {
    body = JSON.parse(await readCapped(request, MAX_BODY_BYTES));
  } catch (err) {
    const tooBig = err instanceof RangeError;
    return json({ ok: false, error: tooBig ? "too_large" : "bad_json" }, tooBig ? 413 : 400, cors);
  }
  if (!body || typeof body !== "object" || Array.isArray(body)) {
    return json({ ok: false, error: "bad_json" }, 400, cors);
  }

  // The hidden field only bots fill in: the same answer as a real sign-up, and nothing is kept.
  if (body.website !== undefined && body.website !== null && body.website !== "") {
    return json({ ok: true }, 200, cors);
  }

  const { row, errors } = validate(body);
  if (errors) return json({ ok: false, error: "invalid", fields: errors }, 400, cors);

  const created = new Date().toISOString().slice(0, 10);
  const cap = Number.parseInt(env.DAILY_CAP || "200", 10) || 200;
  const today = await env.DB.prepare("SELECT COUNT(*) AS n FROM signups WHERE created = ?")
    .bind(created).first("n");
  if (today >= cap) return json({ ok: false, error: "daily_cap" }, 429, cors);

  // An address already on the list keeps its first row. The answer is the same either way,
  // so the form doesn't tell anyone whether an address is on the list.
  await env.DB.prepare(
    `INSERT INTO signups (created, name, email, institution, course, students, reason, reason_other, consent, lang)
     VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1, ?)
     ON CONFLICT DO NOTHING`,
  ).bind(created, row.name, row.email, row.institution, row.course, row.students, row.reason,
    row.reason_other, row.lang).run();

  return json({ ok: true }, 200, cors);
}

function validate(body) {
  const errors = {};
  const row = {};
  const text = (field, required) => {
    const v = body[field];
    if (v === undefined || v === null || v === "") {
      if (required) errors[field] = "required";
      return "";
    }
    if (typeof v !== "string") { errors[field] = "type"; return ""; }
    const clean = v.replace(STRIP, " ").replace(/\s+/g, " ").trim();
    if (!clean) { if (required) errors[field] = "required"; return ""; }
    if (clean.length > LIMITS[field]) { errors[field] = "too_long"; return ""; }
    return clean;
  };

  row.name = text("name", true);
  row.email = text("email", true);
  if (row.email && !EMAIL.test(row.email)) errors.email = "format";
  row.institution = text("institution", true);
  row.course = text("course", false);

  const s = body.students;
  if (s === undefined || s === null || s === "") row.students = null;
  else if (typeof s !== "number" || !Number.isInteger(s)) errors.students = "type";
  else if (s < 1 || s > MAX_STUDENTS) errors.students = "range";
  else row.students = s;

  if (typeof body.reason !== "string" || !Object.hasOwn(REASONS, body.reason)) {
    errors.reason = body.reason === undefined || body.reason === "" ? "required" : "choice";
  } else row.reason = body.reason;
  row.reason_other = text("reason_other", row.reason === "other");
  if (row.reason !== "other") row.reason_other = "";

  if (body.consent !== true) errors.consent = "required";
  if (body.lang !== "en" && body.lang !== "he") errors.lang = "choice";
  else row.lang = body.lang;

  return Object.keys(errors).length ? { errors } : { row };
}

// --- admin -----------------------------------------------------------------------------------

async function admin(request, env, handler) {
  const password = env.WAITLIST_PASSWORD;
  if (typeof password !== "string" || password === "") {
    return text("Admin access is off until the WAITLIST_PASSWORD secret is set.", 403);
  }
  if (!(await underLimit(env.ADMIN_LIMITER, "admin", request))) {
    return text("Too many requests. Wait a minute.", 429, { "Retry-After": "60" });
  }
  if (!(await passwordMatches(request.headers.get("Authorization"), password))) {
    return text("Sign in with the waiting list's admin password.", 401,
      { "WWW-Authenticate": 'Basic realm="REINS Edu waiting list", charset="UTF-8"' });
  }
  return handler(request, env);
}

async function passwordMatches(header, expected) {
  const m = /^Basic\s+([A-Za-z0-9+/=]+)\s*$/i.exec(header || "");
  let given = "";
  if (m) {
    try {
      const bytes = Uint8Array.from(atob(m[1]), (c) => c.charCodeAt(0));
      const pair = new TextDecoder().decode(bytes);
      const colon = pair.indexOf(":");
      given = colon >= 0 ? pair.slice(colon + 1) : "";
    } catch {
      given = "";
    }
  }
  // Hash both to the same length first, so the comparison takes the same time whatever was typed.
  const enc = new TextEncoder();
  const [a, b] = await Promise.all([
    crypto.subtle.digest("SHA-256", enc.encode(given)),
    crypto.subtle.digest("SHA-256", enc.encode(expected)),
  ]);
  return crypto.subtle.timingSafeEqual(a, b) && m !== null;
}

async function adminPage(request, env) {
  if (request.method !== "GET" && request.method !== "HEAD") return text("Method not allowed.", 405, { Allow: "GET" });
  const { results } = await env.DB.prepare(
    "SELECT id, created, name, email, institution, course, students, reason, reason_other, lang FROM signups ORDER BY id DESC",
  ).all();
  const nonce = randomToken();
  const deleted = new URL(request.url).searchParams.get("deleted") === "1";
  const rows = results.map((r) => `
      <tr>
        <td>${r.id}</td>
        <td>${esc(r.created)}</td>
        <td dir="auto">${esc(r.name)}</td>
        <td dir="ltr">${esc(r.email)}</td>
        <td dir="auto">${esc(r.institution)}</td>
        <td dir="auto">${esc(r.course)}</td>
        <td>${r.students ?? ""}</td>
        <td>${esc(REASONS[r.reason] || r.reason)}</td>
        <td dir="auto">${esc(r.reason_other)}</td>
        <td>${esc(r.lang)}</td>
        <td><form class="del" method="post" action="/admin/delete">
          <input type="hidden" name="id" value="${r.id}">
          <button type="submit">Delete</button></form></td>
      </tr>`).join("");
  const html = `<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex">
<title>REINS Edu waiting list</title>
<style nonce="${nonce}">
  body { font: 15px/1.5 -apple-system, "Segoe UI", Arial, sans-serif; margin: 24px; color: #1b1f23; background: #fff; }
  h1 { font-size: 22px; margin: 0 0 6px; }
  p { margin: 0 0 14px; color: #59616a; }
  .ok { color: #0b6a88; font-weight: 600; }
  .scroll { overflow-x: auto; }
  table { border-collapse: collapse; min-width: 900px; }
  th, td { border: 1px solid #d9dee3; padding: 6px 8px; text-align: start; vertical-align: top; }
  th { background: #eef1f3; }
  button { font: inherit; cursor: pointer; }
</style>
</head>
<body>
<h1>REINS Edu waiting list</h1>
<p>${results.length} sign-up${results.length === 1 ? "" : "s"}, newest first.
  <a href="/admin/export.csv">Download CSV</a> (UTF-8 for Excel).</p>
${deleted ? '<p class="ok" role="status">The row was deleted.</p>' : ""}
<div class="scroll"><table>
  <thead><tr><th>#</th><th>Date</th><th>Name</th><th>Email</th><th>Institution</th><th>Course</th>
    <th>Students</th><th>Reason</th><th>Other reason</th><th>Lang</th><th></th></tr></thead>
  <tbody>${rows || '<tr><td colspan="11">No sign-ups yet.</td></tr>'}</tbody>
</table></div>
<script nonce="${nonce}">
  document.querySelectorAll("form.del").forEach(function (f) {
    f.addEventListener("submit", function (e) {
      if (!confirm("Delete row " + f.elements.id.value + "? This can't be undone.")) e.preventDefault();
    });
  });
</script>
</body>
</html>`;
  return new Response(html, {
    headers: {
      ...SECURITY_HEADERS,
      "Content-Type": "text/html; charset=utf-8",
      "Content-Security-Policy": `default-src 'none'; style-src 'nonce-${nonce}'; script-src 'nonce-${nonce}'; ` +
        "form-action 'self'; frame-ancestors 'none'; base-uri 'none'",
    },
  });
}

async function exportCsv(request, env) {
  if (request.method !== "GET" && request.method !== "HEAD") return text("Method not allowed.", 405, { Allow: "GET" });
  const { results } = await env.DB.prepare(
    "SELECT id, created, name, email, institution, course, students, reason, reason_other, lang FROM signups ORDER BY id DESC",
  ).all();
  const header = ["id", "date", "name", "email", "institution", "course", "students", "reason", "other reason", "lang"];
  const lines = [header, ...results.map((r) => [r.id, r.created, r.name, r.email, r.institution, r.course,
    r.students ?? "", REASONS[r.reason] || r.reason, r.reason_other, r.lang])].map((cells) => cells.map(csvCell).join(","));
  // The byte order mark tells Excel the file is UTF-8, so Hebrew names open correctly.
  const csv = "﻿" + lines.join("\r\n") + "\r\n";
  const day = new Date().toISOString().slice(0, 10);
  return new Response(csv, {
    headers: {
      ...SECURITY_HEADERS,
      "Content-Type": "text/csv; charset=utf-8",
      "Content-Disposition": `attachment; filename="reins-waitlist-${day}.csv"`,
      "Content-Security-Policy": API_CSP,
    },
  });
}

function csvCell(value) {
  let s = String(value ?? "");
  // A cell that starts like a formula would run as one in Excel: make it plain text.
  if (/^[=+\-@\t\r]/.test(s)) s = "'" + s;
  return /[",\r\n]/.test(s) || s !== s.trim() ? `"${s.replace(/"/g, '""')}"` : s;
}

async function deleteRow(request, env) {
  if (request.method !== "POST") return text("Method not allowed.", 405, { Allow: "POST" });
  // CSRF: the browser sends the password by itself, so only a form on this admin page may delete.
  if (!sameOrigin(request)) return text("Refused: the request didn't come from the admin page.", 403);
  const type = request.headers.get("Content-Type") || "";
  if (!/^application\/x-www-form-urlencoded\s*(;|$)/i.test(type)) return text("Unsupported form.", 415);
  let id;
  try {
    id = new URLSearchParams(await readCapped(request, 1024)).get("id");
  } catch {
    return text("Bad request.", 400);
  }
  if (!/^\d{1,12}$/.test(id || "")) return text("Bad row number.", 400);
  await env.DB.prepare("DELETE FROM signups WHERE id = ?").bind(Number(id)).run();
  return new Response(null, { status: 303, headers: { ...SECURITY_HEADERS, Location: "/admin?deleted=1" } });
}

function sameOrigin(request) {
  const own = new URL(request.url).origin;
  const origin = request.headers.get("Origin");
  if (origin) return origin === own;
  // Some browsers leave Origin out of a same-origin form post; Sec-Fetch-Site still says where it came from.
  return request.headers.get("Sec-Fetch-Site") === "same-origin";
}

// --- helpers ---------------------------------------------------------------------------------

function isAllowedOrigin(origin) {
  return ALLOWED_ORIGINS.has(origin) || LOCAL_ORIGIN.test(origin);
}

function corsHeaders(origin) {
  return { "Access-Control-Allow-Origin": origin, Vary: "Origin" };
}

// The client's address, hashed, is the key for the rate limiter. Cloudflare keeps the count for
// one period; the Worker writes it nowhere.
async function underLimit(limiter, scope, request) {
  if (!limiter) return true; // no binding configured (e.g. a unit test): no limit
  const ip = request.headers.get("CF-Connecting-IP") || "unknown";
  const digest = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(`${scope}:${ip}`));
  const key = `${scope}:${[...new Uint8Array(digest)].slice(0, 16).map((b) => b.toString(16).padStart(2, "0")).join("")}`;
  const { success } = await limiter.limit({ key });
  return success;
}

async function readCapped(request, max) {
  const declared = Number(request.headers.get("Content-Length") || "0");
  if (declared > max) throw new RangeError("too large");
  if (!request.body) return "";
  const reader = request.body.getReader();
  const chunks = [];
  let total = 0;
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    total += value.byteLength;
    if (total > max) {
      await reader.cancel();
      throw new RangeError("too large");
    }
    chunks.push(value);
  }
  const bytes = new Uint8Array(total);
  let at = 0;
  for (const c of chunks) { bytes.set(c, at); at += c.byteLength; }
  return new TextDecoder("utf-8", { fatal: true }).decode(bytes);
}

function randomToken() {
  const b = new Uint8Array(16);
  crypto.getRandomValues(b);
  return btoa(String.fromCharCode(...b));
}

function esc(s) {
  return String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

function json(data, status = 200, extra = {}) {
  return new Response(JSON.stringify(data), {
    status,
    headers: { ...SECURITY_HEADERS, "Content-Type": "application/json; charset=utf-8", "Content-Security-Policy": API_CSP, ...extra },
  });
}

function text(body, status = 200, extra = {}) {
  return new Response(body, {
    status,
    headers: { ...SECURITY_HEADERS, "Content-Type": "text/plain; charset=utf-8", "Content-Security-Policy": API_CSP, ...extra },
  });
}
