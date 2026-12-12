// Pemeriksa tata letak di browser (r23, audit 12/12/2026): dijalankan lewat page.evaluate(layoutProbe, opsi).
// Mengembalikan: gulir horizontal, elemen interaktif keluar layar, tombol terpotong, elemen tertutup menu bawah/header,
// dan teks dengan kontras rendah (WCAG AA: 4.5 teks biasa, 3 teks besar). Murni baca DOM, tidak mengubah halaman.
export function layoutProbe(opt = {}) {
  const vw = document.documentElement.clientWidth, vh = window.innerHeight;
  const lab = el => (el.id ? "#" + el.id : el.tagName.toLowerCase() + (el.className && typeof el.className === "string" ? "." + el.className.trim().split(/\s+/).slice(0, 2).join(".") : "")) + " '" + (el.innerText || el.value || el.placeholder || el.getAttribute("aria-label") || "").trim().replace(/\s+/g, " ").slice(0, 40) + "'";
  const shown = el => { if (el.closest("[hidden]")) return false; const d = el.closest("details:not([open])"); if (d && !el.closest("summary") && el !== d) return false; const s = getComputedStyle(el); if (s.display === "none" || s.visibility === "hidden" || +s.opacity === 0) return false; const r = el.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
  const inScroller = el => { for (let a = el.parentElement; a && a !== document.body; a = a.parentElement) { const o = getComputedStyle(a).overflowX; if (o === "auto" || o === "scroll") return true; } return false; };
  const fixedAnc = el => { for (let a = el; a && a !== document.body; a = a.parentElement) { const p = getComputedStyle(a).position; if (p === "fixed" || p === "sticky") return a; } return null; };
  const out = { vw, vh, hscroll: document.documentElement.scrollWidth - vw, offscreen: [], clipped: [], underNav: [], lowContrast: [] };
  const nav = [...document.querySelectorAll(opt.navSel || ".bnav")].find(shown);
  const navTop = nav ? nav.getBoundingClientRect().top : vh;
  const head = [...document.querySelectorAll(opt.headSel || "header")].find(e => shown(e) && /fixed|sticky/.test(getComputedStyle(e).position));
  const headBottom = head ? head.getBoundingClientRect().bottom : 0;
  const ctrls = [...document.querySelectorAll("button,a[href],input:not([type=hidden]),select,textarea,[role=tab],summary")].filter(shown);
  for (const el of ctrls) {
    const r = el.getBoundingClientRect();
    if (!inScroller(el) && !fixedAnc(el) && (r.right > vw + 1 || r.left < -1)) out.offscreen.push(lab(el) + ` [${Math.round(r.left)}..${Math.round(r.right)} / ${vw}]`);
    if ((el.tagName === "BUTTON" || el.tagName === "A") && el.scrollWidth > el.clientWidth + 2 && getComputedStyle(el).overflow !== "visible" && getComputedStyle(el).textOverflow !== "ellipsis") out.clipped.push(lab(el));
  }
  // setelah digulir ke dasar halaman: kontrol yang masih menempel di bawah menu bawah = tidak bisa dijangkau
  if (opt.atBottom && nav) for (const el of ctrls) { if (nav.contains(el) || fixedAnc(el)) continue; const r = el.getBoundingClientRect(); if (r.bottom > navTop + 2 && r.top < vh) out.underNav.push(lab(el)); }
  if (opt.atTop && head) for (const el of ctrls) { if (head.contains(el) || fixedAnc(el)) continue; const r = el.getBoundingClientRect(); if (r.top < headBottom - 2 && r.bottom > 0 && r.top >= -2) out.underNav.push("di bawah header: " + lab(el)); }
  // kontras
  const parse = c => { const m = c.match(/rgba?\(([^)]+)\)/); if (!m) return null; const p = m[1].split(/[ ,/]+/).filter(Boolean).map(Number); return { r: p[0], g: p[1], b: p[2], a: p.length > 3 ? p[3] : 1 }; };
  const lum = ({ r, g, b }) => { const f = v => { v /= 255; return v <= .03928 ? v / 12.92 : ((v + .055) / 1.055) ** 2.4; }; return .2126 * f(r) + .7152 * f(g) + .0722 * f(b); };
  const bgOf = el => { let layers = []; for (let a = el; a; a = a.parentElement) { const s = getComputedStyle(a); if (s.backgroundImage && s.backgroundImage !== "none") return null; const c = parse(s.backgroundColor); if (c && c.a > 0) { layers.push(c); if (c.a >= 1) break; } }
    let base = { r: 255, g: 255, b: 255 }; const bodyBg = parse(getComputedStyle(document.body).backgroundColor); if (bodyBg && bodyBg.a >= 1) base = bodyBg;
    for (const l of layers.reverse()) base = { r: l.r * l.a + base.r * (1 - l.a), g: l.g * l.a + base.g * (1 - l.a), b: l.b * l.a + base.b * (1 - l.a) }; return base; };
  const seen = new Set();
  for (const el of document.querySelectorAll("body *")) {
    if (!shown(el) || ["SCRIPT", "STYLE", "SVG", "IMG", "VIDEO", "CANVAS"].includes(el.tagName)) continue;
    const txt = [...el.childNodes].filter(n => n.nodeType === 3).map(n => n.textContent).join("").trim(); if (!txt || !/[A-Za-z0-9]/.test(txt)) continue;
    const r = el.getBoundingClientRect(); if (r.bottom < 0 || r.top > vh * 3) continue;
    const s = getComputedStyle(el), fg = parse(s.color), bg = bgOf(el); if (!fg || !bg) continue;
    const L1 = lum(fg), L2 = lum(bg), ratio = (Math.max(L1, L2) + .05) / (Math.min(L1, L2) + .05);
    const px = parseFloat(s.fontSize), bold = +s.fontWeight >= 700, large = px >= 24 || (bold && px >= 18.66);
    if (ratio < (large ? 3 : 4.5) * (fg.a < 1 ? 1 : 1)) { const k = lab(el) + " " + ratio.toFixed(2); if (!seen.has(k)) { seen.add(k); out.lowContrast.push(k + ` (${s.color} on rgb(${Math.round(bg.r)},${Math.round(bg.g)},${Math.round(bg.b)}))`); } }
  }
  return out;
}
