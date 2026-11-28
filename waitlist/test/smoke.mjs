// Smoke test for the waiting-list Worker, against `wrangler dev --local` (see README.md).
//
//   npm run dev            # in one terminal
//   npm test               # in another; WAITLIST_URL=... to test another address
//
// The admin password comes from WAITLIST_PASSWORD, or else from .dev.vars.
// Locally, CF-Connecting-IP passes through, so each group of checks uses its own made-up
// client address and the per-client rate limit doesn't spill from one group into the next.
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

const BASE = (process.env.WAITLIST_URL || "http://127.0.0.1:8797").replace(/\/$/, "");
const API = `${BASE}/api/waitlist`;
const PAGE = "http://localhost:8053";
const RUN = Date.now().toString(36);

function devPassword() {
  if (process.env.WAITLIST_PASSWORD) return process.env.WAITLIST_PASSWORD;
  try {
    const vars = readFileSync(fileURLToPath(new URL("../.dev.vars", import.meta.url)), "utf8");
    const m = /^WAITLIST_PASSWORD\s*=\s*"?([^"\n]*)"?\s*$/m.exec(vars);
    return m ? m[1] : "";
  } catch {
    return "";
  }
}
const PASSWORD = devPassword();

let passed = 0;
let failed = 0;
function check(name, ok, detail = "") {
  if (ok) { passed++; console.log(`  ok    ${name}`); }
  else { failed++; console.log(`  FAIL  ${name}${detail ? `: ${detail}` : ""}`); }
}

let ipCounter = 0;
const newIp = () => `198.51.100.${++ipCounter}`;

function signup(fields, { origin = PAGE, ip = newIp(), type = "application/json", body } = {}) {
  const headers = { "CF-Connecting-IP": ip };
  if (origin) headers.Origin = origin;
  if (type) headers["Content-Type"] = type;
  return fetch(API, { method: "POST", headers, body: body ?? JSON.stringify(fields) });
}

const valid = (over = {}) => ({
  name: "דנה כהן",
  email: `dana.${RUN}@example.ac.il`,
  institution: "Azrieli College of Engineering Jerusalem",
  course: "מבוא לתכנות",
  students: 40,
  reason: "no_install",
  reason_other: "",
  consent: true,
  lang: "he",
  website: "",
  ...over,
});

const basic = (password, user = "admin") => "Basic " + Buffer.from(`${user}:${password}`, "utf8").toString("base64");
function adminGet(path, auth, ip = newIp()) {
  const headers = { "CF-Connecting-IP": ip };
  if (auth) headers.Authorization = auth;
  return fetch(`${BASE}${path}`, { headers, redirect: "manual" });
}

async function main() {
  console.log(`Waiting-list smoke test against ${BASE}\n`);
  if (!PASSWORD) {
    console.log("No WAITLIST_PASSWORD (env or .dev.vars): the admin checks need it.");
    process.exit(2);
  }

  console.log("CORS");
  for (const origin of ["https://shpanier.github.io", "https://reins-edu.org", "https://www.reins-edu.org",
    "http://localhost:8053", "http://127.0.0.1:5500", "http://localhost"]) {
    const r = await fetch(API, { method: "OPTIONS", headers: { Origin: origin, "Access-Control-Request-Method": "POST",
      "Access-Control-Request-Headers": "content-type" } });
    check(`preflight allowed for ${origin}`, r.status === 204 && r.headers.get("access-control-allow-origin") === origin
      && /POST/.test(r.headers.get("access-control-allow-methods") || "")
      && /content-type/i.test(r.headers.get("access-control-allow-headers") || ""), `status ${r.status}`);
  }
  for (const origin of ["https://evil.example", "https://shpanier.github.io.evil.example", "http://localhost.evil.example",
    "https://localhost:8053", "null"]) {
    const r = await fetch(API, { method: "OPTIONS", headers: { Origin: origin, "Access-Control-Request-Method": "POST" } });
    check(`preflight refused for ${origin}`, r.status === 403 && !r.headers.get("access-control-allow-origin"), `status ${r.status}`);
  }
  {
    const r = await signup(valid({ email: `evil.${RUN}@example.com` }), { origin: "https://evil.example" });
    check("POST from another site is refused (403, no CORS header)", r.status === 403 && !r.headers.get("access-control-allow-origin"));
    const r2 = await signup(valid({ email: `noorigin.${RUN}@example.com` }), { origin: null });
    check("POST without an Origin is refused (403)", r2.status === 403);
  }

  console.log("\nA valid sign-up");
  {
    const r = await signup(valid());
    const j = await r.json();
    check("200 {ok: true}", r.status === 200 && j.ok === true, `status ${r.status} ${JSON.stringify(j)}`);
    check("CORS header for the page's origin", r.headers.get("access-control-allow-origin") === PAGE);
    check("Cache-Control: no-store", r.headers.get("cache-control") === "no-store");
    const again = await signup(valid({ name: "Someone Else" }));
    check("the same address again: the same answer (nothing revealed)", again.status === 200 && (await again.json()).ok === true);
    const en = await signup(valid({ name: "=HYPERLINK(\"http://x\")", email: `formula.${RUN}@example.com`, lang: "en",
      reason: "other", reason_other: "Our IT runs everything", students: undefined, course: undefined }));
    check("an English sign-up with reason other, no course, no student count", en.status === 200);
  }

  console.log("\nValidation");
  const cases = [
    ["missing name", valid({ name: undefined }), "name", "required"],
    ["blank name", valid({ name: "   " }), "name", "required"],
    ["name not a string", valid({ name: 42 }), "name", "type"],
    ["name too long", valid({ name: "א".repeat(101) }), "name", "too_long"],
    ["bad email", valid({ email: "not-an-email" }), "email", "format"],
    ["email with a space", valid({ email: "a b@example.com" }), "email", "format"],
    ["email without a TLD", valid({ email: "a@localhost" }), "email", "format"],
    ["missing institution", valid({ institution: "" }), "institution", "required"],
    ["course too long", valid({ course: "x".repeat(151) }), "course", "too_long"],
    ["students as a string", valid({ students: "40" }), "students", "type"],
    ["students not whole", valid({ students: 4.5 }), "students", "type"],
    ["students out of range", valid({ students: 0 }), "students", "range"],
    ["unknown reason", valid({ reason: "too_expensive" }), "reason", "choice"],
    ["missing reason", valid({ reason: undefined }), "reason", "required"],
    ["other without the text", valid({ reason: "other", reason_other: "" }), "reason_other", "required"],
    ["reason_other too long", valid({ reason: "other", reason_other: "y".repeat(301) }), "reason_other", "too_long"],
    ["consent false", valid({ consent: false }), "consent", "required"],
    ["consent as a string", valid({ consent: "true" }), "consent", "required"],
    ["lang fr", valid({ lang: "fr" }), "lang", "choice"],
  ];
  for (const [name, body, field, code] of cases) {
    // Three tries a minute per client: give each case its own address.
    const r = await signup({ ...body, email: body.email?.startsWith?.("dana.") ? `v.${field}.${RUN}@example.com` : body.email });
    const j = await r.json().catch(() => ({}));
    check(`${name} -> 400 ${field}=${code}`, r.status === 400 && j.error === "invalid" && j.fields?.[field] === code,
      `status ${r.status} ${JSON.stringify(j)}`);
  }
  {
    const r = await signup(null, { body: "{not json" });
    check("broken JSON -> 400", r.status === 400 && (await r.json()).error === "bad_json");
    const r2 = await signup(null, { body: "[1,2]" });
    check("a JSON array -> 400", r2.status === 400);
    const r3 = await signup(valid(), { type: "text/plain" });
    check("text/plain -> 415", r3.status === 415);
    const r4 = await signup(null, { body: JSON.stringify(valid({ course: "z".repeat(9000) })) });
    check("a body over 8 KB -> 413", r4.status === 413);
    const get = await fetch(API, { headers: { Origin: PAGE } });
    check("GET -> 405", get.status === 405);
  }

  console.log("\nHoneypot");
  const trapEmail = `bot.${RUN}@example.com`;
  {
    const r = await signup(valid({ email: trapEmail, website: "http://spam.example" }));
    const j = await r.json();
    check("filled honeypot -> the same 200 {ok: true}", r.status === 200 && j.ok === true && Object.keys(j).length === 1);
    const r2 = await signup(valid({ email: `bot2.${RUN}@example.com`, name: "", website: "x" }));
    check("filled honeypot with invalid fields -> still 200 (no hints)", r2.status === 200);
  }

  console.log("\nAdmin");
  {
    const none = await adminGet("/admin");
    check("no password -> 401 with a Basic challenge", none.status === 401 && /^Basic /.test(none.headers.get("www-authenticate") || ""));
    const wrong = await adminGet("/admin", basic(PASSWORD + "x"));
    check("wrong password -> 401", wrong.status === 401);
    const empty = await adminGet("/admin", basic(""));
    check("empty password -> 401", empty.status === 401);
    const garbage = await adminGet("/admin", "Basic !!!not-base64");
    check("garbage Authorization -> 401", garbage.status === 401);
    const csvNoAuth = await adminGet("/admin/export.csv");
    check("CSV without a password -> 401", csvNoAuth.status === 401);

    const ok = await adminGet("/admin", basic(PASSWORD));
    const html = await ok.text();
    check("right password -> 200 HTML", ok.status === 200 && /text\/html/.test(ok.headers.get("content-type") || ""));
    check("lists the valid sign-up", html.includes(`dana.${RUN}@example.ac.il`) && html.includes("דנה כהן"));
    check("the honeypot sign-up was not stored", !html.includes(trapEmail));
    check("a duplicate address kept one row", html.split(`dana.${RUN}@example.ac.il`).length === 2 && !html.includes("Someone Else"));
    check("HTML is escaped", !html.includes('=HYPERLINK("http://x")') && html.includes("=HYPERLINK(&quot;http://x&quot;)"));
    const csp = ok.headers.get("content-security-policy") || "";
    check("CSP with frame-ancestors 'none' and no unsafe-inline", /frame-ancestors 'none'/.test(csp) && !/unsafe-inline/.test(csp));
    check("X-Frame-Options DENY", ok.headers.get("x-frame-options") === "DENY");
    check("Cache-Control no-store", ok.headers.get("cache-control") === "no-store");
    const newest = [...html.matchAll(/name="id" value="(\d+)"/g)].map((m) => Number(m[1]));
    check("newest first", newest.length > 1 && newest.every((v, i) => i === 0 || newest[i - 1] > v));

    console.log("\nCSV");
    const csv = await adminGet("/admin/export.csv", basic(PASSWORD));
    const buf = new Uint8Array(await csv.arrayBuffer());
    const textCsv = new TextDecoder("utf-8", { ignoreBOM: true }).decode(buf);
    check("200 text/csv; charset=utf-8", csv.status === 200 && /text\/csv;\s*charset=utf-8/i.test(csv.headers.get("content-type") || ""));
    check("starts with the UTF-8 byte order mark", buf[0] === 0xef && buf[1] === 0xbb && buf[2] === 0xbf);
    check("downloads as a file", /attachment; filename="reins-waitlist-\d{4}-\d{2}-\d{2}\.csv"/.test(csv.headers.get("content-disposition") || ""));
    check("header row", textCsv.slice(1).startsWith("id,date,name,email,institution,course,students,reason,other reason,lang\r\n"));
    check("Hebrew name intact", textCsv.includes("דנה כהן"));
    check("a formula-like cell is made plain text", textCsv.includes(`"'=HYPERLINK(""http://x"")"`));
    check("the honeypot address is not in the CSV", !textCsv.includes(trapEmail));
    check("no-store", csv.headers.get("cache-control") === "no-store");

    console.log("\nDelete");
    const id = /name="id" value="(\d+)"[\s\S]*?$/.exec(html.slice(html.indexOf(`formula.${RUN}@example.com`)))?.[1];
    check("found the row to delete", Boolean(id));
    const del = (headers) => fetch(`${BASE}/admin/delete`, { method: "POST", redirect: "manual",
      headers: { "CF-Connecting-IP": newIp(), "Content-Type": "application/x-www-form-urlencoded",
        Authorization: basic(PASSWORD), ...headers }, body: `id=${id}` });
    const cross = await del({ Origin: "https://evil.example" });
    check("delete from another site -> 403", cross.status === 403);
    const blind = await del({});
    check("delete with neither Origin nor Sec-Fetch-Site -> 403", blind.status === 403);
    const crossSite = await del({ "Sec-Fetch-Site": "cross-site" });
    check("delete with Sec-Fetch-Site: cross-site -> 403", crossSite.status === 403);
    const noAuth = await fetch(`${BASE}/admin/delete`, { method: "POST", redirect: "manual",
      headers: { "CF-Connecting-IP": newIp(), Origin: BASE, "Content-Type": "application/x-www-form-urlencoded" }, body: `id=${id}` });
    check("delete without the password -> 401", noAuth.status === 401);
    const viaGet = await adminGet(`/admin/delete?id=${id}`, basic(PASSWORD));
    check("delete by GET -> 405", viaGet.status === 405);
    const still = await (await adminGet("/admin", basic(PASSWORD))).text();
    check("the row is still there after the refused attempts", still.includes(`formula.${RUN}@example.com`));
    const good = await del({ Origin: BASE });
    check("same-origin delete -> 303 to /admin?deleted=1", good.status === 303 && good.headers.get("location") === "/admin?deleted=1");
    const after = await (await adminGet("/admin?deleted=1", basic(PASSWORD))).text();
    check("the row is gone", !after.includes(`formula.${RUN}@example.com`) && after.includes("The row was deleted."));
  }

  console.log("\nRate limit (3 tries a minute per client)");
  {
    const ip = newIp();
    const codes = [];
    for (let i = 0; i < 4; i++) {
      const r = await signup(valid({ email: `rate${i}.${RUN}@example.com` }), { ip });
      codes.push(r.status);
      if (r.status === 429) check("the 429 says when to retry", r.headers.get("retry-after") === "60"
        && r.headers.get("access-control-allow-origin") === PAGE);
    }
    check("tries 1-3 pass, the 4th gets 429", codes.join(",") === "200,200,200,429", codes.join(","));
    const other = await signup(valid({ email: `rate-other.${RUN}@example.com` }));
    check("another client is not affected", other.status === 200);
  }

  console.log(`\n${passed} passed, ${failed} failed`);
  process.exit(failed ? 1 : 0);
}

main().catch((err) => {
  console.error(err);
  process.exit(1);
});
