// Audit browser Website Info (arahan pemilik + auditor 12/12/2026 11:04): uji PERILAKU NYATA di Chromium, sumber = pohon kerja repo
// (bukan situs live). Halaman: beranda, partners (id/en/others/embed), vsa (+embed), panduan, visa, events, les, blog.
// mocktest/ TIDAK disentuh di sini (milik tugas TTC; temuan dilaporkan di issue #19).
// Perangkat: Pixel 7, iPhone 14, iPad, desktop 1366 x potret/lanskap -> tanpa gulir horizontal, kontrol tidak keluar layar/terpotong,
// kontras WCAG AA, 0 error JS. Fungsi partners: filter negara/kota = jumlah data; cari per kata (dulu frasa: "college australian" = 0).
// Data partners = fixture sintetis (tanpa jaringan). Jalankan: node tests/info_ui_browser_test.mjs
import fs from "node:fs"; import http from "node:http"; import path from "node:path"; import { createRequire } from "node:module";
import { layoutProbe } from "./lib/layout-probe.mjs";
const require = createRequire(import.meta.url); const { chromium, devices } = require("playwright");
const ROOT = path.resolve(new URL("..", import.meta.url).pathname);
const R = []; const t = (n, ok, ev = "") => { R.push(!!ok); console.log((ok ? "PASS " : "FAIL ") + n + (ok || !ev ? "" : "  -> " + String(ev).slice(0, 500))); };
const TY = { ".html": "text/html; charset=utf-8", ".js": "text/javascript", ".css": "text/css", ".json": "application/json", ".png": "image/png", ".jpg": "image/jpeg", ".webmanifest": "application/manifest+json" };
const PNG = Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==", "base64");
const PARTNERS = { items: [
  { name: "Australian College of Uji", country: "Australia", cities: ["Sydney", "Melbourne"], url: "https://uji.example/a" },
  { name: "College of Business Australian Uji", country: "Australia", cities: ["Sydney"], url: "https://uji.example/b" },
  { name: "Brisbane Institute Uji", country: "Australia", cities: ["Brisbane"], url: "" },
  { name: "Auckland Académie Uji", country: "New Zealand", cities: ["Auckland"], url: "https://uji.example/c" },
  { name: "Toronto College Uji", country: "Canada", cities: ["Toronto"], url: "https://uji.example/d" },
] };
const VSA = { vsa: {} };
const srv = http.createServer((q, rs) => { let p = decodeURIComponent(q.url.split("?")[0]); if (p.endsWith("/")) p += "index.html"; const f = path.join(ROOT, p);
  if (f.startsWith(ROOT) && fs.existsSync(f) && fs.statSync(f).isFile()) { rs.writeHead(200, { "content-type": TY[path.extname(f)] || "application/octet-stream" }); fs.createReadStream(f).pipe(rs); } else { rs.writeHead(404); rs.end("nf"); } });
await new Promise(r => srv.listen(0, "127.0.0.1", r)); const base = "http://127.0.0.1:" + srv.address().port;
const b = await chromium.launch();
const ctxFor = async o => { const ctx = await b.newContext({ serviceWorkers: "block", ...o });
  await ctx.route("**/*", rt => { const u = new URL(rt.request().url());
    if (u.origin === base) return rt.continue();
    if (u.pathname === "/partners/partners.json" || u.pathname === "/partners/others.json") return rt.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(PARTNERS) });
    if (u.pathname === "/partners/vsa.json") return rt.fulfill({ status: 503, body: "" }); // jalur gagal muat harus tetap rapi
    if (/\.(png|jpe?g|webp|svg)$/i.test(u.pathname)) return rt.fulfill({ status: 200, contentType: "image/png", body: PNG });
    return rt.fulfill({ status: 404, body: "" }); });
  return ctx; };
try {
  const PAGES = ["/", "/partners/", "/partners/?lang=en", "/partners/?list=others", "/partners/?embed=1&country=Australia&city=Sydney", "/vsa/", "/vsa/?embed=1", "/panduan/", "/visa/", "/events/", "/les/", "/blog/"];
  const DEV = { "Pixel 7": devices["Pixel 7"], "iPhone 14": devices["iPhone 14"], "iPad": devices["iPad (gen 7)"], "desktop 1366": { viewport: { width: 1366, height: 768 } } };
  for (const [dn, d] of Object.entries(DEV)) for (const orient of ["potret", "lanskap"]) {
    if (dn === "desktop 1366" && orient === "lanskap") continue;
    const ctx = await ctxFor({ ...d, viewport: orient === "lanskap" ? { width: d.viewport.height, height: d.viewport.width } : d.viewport });
    const bad = [], errs = [];
    for (const pg of PAGES) {
      const page = await ctx.newPage(); page.on("pageerror", e => errs.push(pg + ": " + e.message));
      await page.goto(base + pg, { waitUntil: "domcontentloaded" }); await page.waitForTimeout(700);
      const a = await page.evaluate(layoutProbe, { navSel: "nav.tidak-ada" }); await page.evaluate(() => scrollTo(0, 1e7)); await page.waitForTimeout(100); const z = await page.evaluate(layoutProbe, { navSel: "nav.tidak-ada" });
      const f = [a.hscroll > 0 || z.hscroll > 0 ? "gulir-horizontal" : "", ...a.offscreen, ...z.offscreen, ...a.clipped, ...a.lowContrast, ...z.lowContrast].filter(Boolean);
      if (f.length) bad.push(pg + ": " + [...new Set(f)].slice(0, 3).join(" ; "));
      await page.close();
    }
    t(`${dn} ${orient}: ${PAGES.length} halaman tanpa gulir horizontal/terpotong/keluar layar/kontras rendah`, !bad.length, bad.join(" | "));
    t(`${dn} ${orient}: 0 error JS`, !errs.length, errs.join(" | "));
    await ctx.close();
  }
  // fungsi partners
  const ctx = await ctxFor({ viewport: { width: 412, height: 915 }, isMobile: true, hasTouch: true }); const page = await ctx.newPage();
  await page.goto(base + "/partners/?group=0"); await page.waitForTimeout(600);
  const n = async () => +(await page.textContent("#n")).split(" ")[0];
  t("partners: semua sekolah dihitung (5)", await n() === 5);
  const salah = [];
  for (const c of await page.$$eval("#c option", o => o.map(x => x.value).filter(Boolean))) {
    await page.selectOption("#c", c); await page.waitForTimeout(80); const e = PARTNERS.items.filter(x => x.country === c).length; if (await n() !== e) salah.push(c);
    for (const k of await page.$$eval("#k option", o => o.map(x => x.value).filter(Boolean))) { await page.selectOption("#k", k); await page.waitForTimeout(60); if (await n() !== PARTNERS.items.filter(x => x.country === c && x.cities.includes(k)).length) salah.push(c + "/" + k); }
    await page.selectOption("#k", "");
  }
  t("partners: setiap filter negara & kota = jumlah data", !salah.length, salah.join(","));
  await page.selectOption("#c", "");
  for (const [q, e] of [["college australian", 2], ["australian college", 2], ["academie", 1], ["  uji   toronto ", 1], ["tidak ada", 0], ["", 5]]) { await page.fill("#q", q); await page.waitForTimeout(80); t(`partners: cari '${q}' = ${e}`, await n() === e, String(await n())); }
  await ctx.close();
} finally { await b.close(); srv.close(); }
const ok = R.every(Boolean); console.log(`\n${R.filter(Boolean).length}/${R.length} ${ok ? "LULUS" : "GAGAL"}`); process.exit(ok ? 0 : 1);
