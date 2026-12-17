// Biletchi admin mini app. Ma'lumot faqat Telegram imzosi (initData) tekshirilgandan keyin keladi.
// Xavfsizlik: foydalanuvchi matnlari (ism, username) hech qachon innerHTML ga qo'yilmaydi — faqat textContent.
(function () {
  "use strict";
  const TG = window.Telegram && window.Telegram.WebApp;
  const KIND = { rail: ["🚆 Poyezd", "var(--series-1)"], air: ["✈️ Samolyot", "var(--series-2)"], bus: ["🚌 Avtobus", "var(--series-3)"] };
  const S = { data: null, tab: "home", range: 30, uq: "", uf: "all", wf: "all", busy: false,
    mt: "inbox", lg: "all", lq: "", log: [], logMore: false, logBusy: false, bcText: "" };
  // Jurnal yozuvlari: belgi, nom
  const EV = {
    join: ["👋", "Yangi foydalanuvchi"], nt: ["🎉", "Bilet xabari yuborildi"], lw: ["⚠️", "\"Joy kam qoldi\" xabari"],
    fb: ["💬", "Taklif / muammo keldi"], rep: ["↩️", "Admin javobi yuborildi"], bc: ["📣", "E'lon yuborildi"],
    wadd: ["➕", "Kuzatuv qo'shildi"], wdel: ["🗑", "Kuzatuv o'chirildi"], wexp: ["⌛", "Kuzatuv muddati tugadi"],
    pay: ["⭐", "To'lov"], rfd: ["💸", "To'lov qaytarildi (refund)"], prem: ["💎", "Premium (admin)"],
    frx: ["🎁", "Do'stlar evaziga Premium"], ref: ["🤝", "Do'st taklif qildi"], pexp: ["⏳", "Premium tugadi"],
    blk: ["🚫", "Botni blokladi"], unblk: ["✅", "Botga qaytdi"],
    rlock: ["🛑", "Poyezd sayti avtomatik so'rovlarni chekladi"], runlock: ["🚆", "Poyezd sayti yana ochildi"], mail: ["📬", "Email javobi keldi"], sdown: ["⚠️", "Sayt javob bermayapti"], sup: ["✅", "Sayt yana ishlayapti"],
  };
  const EVG = [["all", "Hammasi"], ["tk", "🎉 Bilet xabarlari", ["nt", "lw"]], ["ms", "💬 Xabarlar", ["fb", "rep", "bc"]],
    ["mo", "⭐ To'lov / Premium", ["pay", "rfd", "prem", "frx", "pexp"]], ["rf", "🤝 Takliflar", ["ref", "frx"]],
    ["wt", "🔎 Kuzatuvlar", ["wadd", "wdel", "wexp"]], ["sy", "⚙️ Tizim", ["rlock", "runlock", "sdown", "sup", "mail"]], ["us", "👥 Foydalanuvchilar", ["join", "blk", "unblk"]]];
  const $ = (id) => document.getElementById(id);

  // ---------- DOM yordamchilari (faqat textContent)
  function h(tag, attrs, ...kids) {
    const el = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs || {})) {
      if (v == null || v === false) continue;
      if (k === "class") el.className = v;
      else if (k === "style") el.setAttribute("style", v);
      else if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
      else el.setAttribute(k, v === true ? "" : v);
    }
    for (const kid of kids.flat()) {
      if (kid == null || kid === false) continue;
      el.appendChild(typeof kid === "string" || typeof kid === "number" ? document.createTextNode(String(kid)) : kid);
    }
    return el;
  }
  const SVGNS = "http://www.w3.org/2000/svg";
  function s(tag, attrs, ...kids) {
    const el = document.createElementNS(SVGNS, tag);
    for (const [k, v] of Object.entries(attrs || {})) if (v != null) el.setAttribute(k, v);
    for (const kid of kids.flat()) if (kid != null) el.appendChild(typeof kid === "string" || typeof kid === "number" ? document.createTextNode(String(kid)) : kid);
    return el;
  }
  const fmt = (n) => (n == null ? "—" : Number(n).toLocaleString("ru-RU").replace(/,/g, " "));
  const day = (iso) => { const [y, m, d] = iso.split("-"); return `${d}.${m}`; };
  const dt = (ts) => { if (!ts) return "—"; const d = new Date(ts * 1000 + 5 * 3600e3); return d.toISOString().slice(0, 10).split("-").reverse().join("."); };
  const ago = (str) => {
    if (!str) return "—";
    const t = Date.parse(str.replace(" ", "T") + ":00+05:00"); if (isNaN(t)) return str;
    const m = Math.round((Date.now() - t) / 60000);
    if (m < 1) return "hozir"; if (m < 60) return `${m} daq. oldin`; if (m < 1440) return `${Math.round(m / 60)} soat oldin`;
    return `${Math.round(m / 1440)} kun oldin`;
  };
  const dur = (sec) => { const d = Math.floor(sec / 86400), hh = Math.floor(sec % 86400 / 3600), mm = Math.floor(sec % 3600 / 60); return (d ? `${d} kun ` : "") + `${hh} soat ${mm} daq.`; };
  const uname = (u) => u.name || (u.un ? "@" + u.un : String(u.id));

  // ---------- tooltip
  const tip = $("tip");
  function showTip(ev, lines) {
    tip.replaceChildren(...lines.map((l, i) => h("div", i === 0 ? { style: "font-weight:600" } : {}, l)));
    tip.hidden = false;
    const x = Math.min(ev.clientX + 12, window.innerWidth - tip.offsetWidth - 8);
    const y = Math.max(8, ev.clientY - tip.offsetHeight - 12);
    tip.style.left = x + "px"; tip.style.top = y + "px";
  }
  const hideTip = () => { tip.hidden = true; };
  document.addEventListener("scroll", hideTip, { passive: true });

  // ---------- API
  async function api(path, body) {
    const r = await fetch(path, {
      method: "POST", headers: { "Content-Type": "application/json" }, cache: "no-store", credentials: "omit",
      body: JSON.stringify(Object.assign({ initData: TG ? TG.initData : "" }, body || {})),
    });
    if (r.status === 403) throw new Error("denied");
    if (r.status === 429) throw new Error("Juda ko'p urinish — 10 daqiqadan keyin qayta oching");
    if (!r.ok) throw new Error("Server xatosi (" + r.status + ")");
    return r.json();
  }
  async function load() {
    if (S.busy) return; S.busy = true;
    $("sub").textContent = "Yangilanmoqda…";
    try {
      S.data = await api("api/stats");
      $("sub").textContent = `@${S.data.bot} · ${S.data.now}`;
      const open = S.data.fbs.filter((f) => !f.ok).length;
      $("fbcnt").hidden = !open; $("fbcnt").textContent = open;
      render();
      if (S.tab === "log" || (S.tab === "msgs" && S.mt === "sent")) loadLog(true);
    } catch (e) {
      if (e.message === "denied") return denied();
      $("sub").textContent = "⚠️ " + e.message;
    } finally { S.busy = false; }
  }
  function denied() {
    $("tabs").hidden = true; $("reload").hidden = true;
    $("sub").textContent = "";
    $("main").replaceChildren(h("div", { class: "denied" }, h("div", { class: "big" }, "🔒"),
      h("p", {}, "Kirish taqiqlangan."), h("p", { class: "sub" }, "Bu sahifa faqat bot administratori uchun va faqat Telegram ichida ochiladi.")));
  }

  // ---------- grafiklar
  // Vertikal ustunlar: bitta qator, bitta rang, 4px yumaloq uch, 2px oraliq, tooltip.
  function barChart(points, key, opts) {
    const W = 340, H = 140, L = 28, B = 18, T = 8;
    const vals = points.map((p) => p[key] || 0);
    const max = Math.max(1, ...vals);
    const nice = niceMax(max);
    const bw = (W - L) / points.length;
    const g = s("g");
    for (let i = 0; i <= 2; i++) {
      const v = nice * i / 2, y = H - B - (H - B - T) * i / 2;
      g.appendChild(s("line", { x1: L, x2: W, y1: y, y2: y, class: i ? "gridl" : "axis" }));
      g.appendChild(s("text", { x: L - 4, y: y + 3, "text-anchor": "end" }, fmt(v)));
    }
    points.forEach((p, i) => {
      const v = p[key] || 0, bh = (H - B - T) * v / nice, x = L + i * bw + 1, w = Math.max(1, bw - 2);
      const y = H - B - bh;
      const hit = s("rect", { x: L + i * bw, y: T, width: bw, height: H - B - T, class: "hit" });
      const bar = v ? s("path", { d: roundTop(x, y, w, bh, Math.min(4, w / 2)), fill: opts.color || "var(--series-1)", class: "bar" }) : null;
      const show = (ev) => { bar && bar.classList.add("hl"); showTip(ev, [day(p.d), `${opts.label}: ${fmt(v)}${opts.unit || ""}`]); };
      hit.addEventListener("pointermove", show); hit.addEventListener("pointerdown", show);
      hit.addEventListener("pointerleave", () => { bar && bar.classList.remove("hl"); hideTip(); });
      g.appendChild(hit); if (bar) g.appendChild(bar);
      const every = points.length > 14 ? 7 : points.length > 7 ? 2 : 1;
      if ((points.length - 1 - i) % every === 0) g.appendChild(s("text", { x: L + i * bw + bw / 2, y: H - 4, "text-anchor": "middle" }, day(p.d)));
    });
    return h("div", { class: "chart" }, s("svg", { viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": opts.label }, g));
  }
  function roundTop(x, y, w, hgt, r) {
    if (hgt < r) r = Math.max(0, hgt);
    return `M${x},${y + hgt}V${y + r}Q${x},${y} ${x + r},${y}H${x + w - r}Q${x + w},${y} ${x + w},${y + r}V${y + hgt}Z`;
  }
  function niceMax(m) { const p = Math.pow(10, Math.floor(Math.log10(m))); for (const k of [1, 2, 2.5, 5, 10]) if (k * p >= m) return k * p; return 10 * p; }
  // Gorizontal ustunlar: nom — ustun — qiymat (rang: toifa yoki bitta qator).
  function hbars(rows, opts) {
    const max = Math.max(1, ...rows.map((r) => r.v));
    return h("div", {}, rows.map((r) => {
      const el = h("div", { class: "hbar" }, h("div", { class: "lab", title: r.label }, r.label),
        h("div", { class: "track" }, h("div", { class: "fill", style: `width:${(r.v / max) * 100}%;background:${r.color || "var(--series-1)"}` })),
        h("div", { class: "val" }, fmt(r.v) + (opts && opts.unit || "")));
      el.addEventListener("pointermove", (ev) => showTip(ev, [r.label, `${fmt(r.v)}${opts && opts.unit || ""}` + (r.extra ? ` · ${r.extra}` : "")]));
      el.addEventListener("pointerleave", hideTip);
      return el;
    }));
  }
  function table(points, cols) {
    return h("details", {}, h("summary", {}, "Jadval ko'rinishi"),
      h("table", { class: "tbl" }, h("tr", {}, h("th", {}, "Sana"), cols.map((c) => h("th", {}, c[1]))),
        points.slice().reverse().map((p) => h("tr", {}, h("td", {}, day(p.d)), cols.map((c) => h("td", {}, fmt(p[c[0]])))))));
  }
  const tile = (k, v, d) => h("div", { class: "tile" }, h("div", { class: "k" }, k), h("div", { class: "v" }, v), d ? h("div", { class: "d" }, d) : null);
  const card = (title, note, ...body) => h("div", { class: "card" }, h("h3", {}, title), note ? h("div", { class: "note" }, note) : null, ...body);
  const chips = (opts, cur, on) => h("div", { class: "row" }, opts.map(([v, l]) => h("button", { class: "chip" + (v === cur ? " on" : ""), onclick: () => on(v) }, l)));
  const sum = (pts, k) => pts.reduce((a, p) => a + (p[k] || 0), 0);

  // ---------- sahifalar
  function home() {
    const D = S.data, pts = D.series.slice(-S.range), now = Date.now() / 1000;
    const users = D.users.filter((u) => !u.admin);
    const act7 = users.filter((u) => Date.now() - Date.parse((u.last || "1970-01-01 00:00").replace(" ", "T") + ":00+05:00") < 7 * 864e5).length;
    const prem = users.filter((u) => u.pr > now).length;
    const kinds = { rail: 0, air: 0, bus: 0 }; D.watches.forEach((w) => kinds[w.kind]++);
    const routes = {}; D.watches.forEach((w) => { routes[w.route] = routes[w.route] || { v: 0, kind: w.kind }; routes[w.route].v++; });
    const top = Object.entries(routes).sort((a, b) => b[1].v - a[1].v).slice(0, 8);
    return [
      chips([[7, "7 kun"], [14, "14 kun"], [30, "30 kun"]], S.range, (v) => { S.range = v; render(); }),
      h("div", { class: "grid" },
        tile("👥 Foydalanuvchilar", fmt(users.length), `+${sum(pts, "nu")} · ${S.range} kunda`),
        tile("🟢 7 kunda faol", fmt(act7), users.length ? `${Math.round(act7 / users.length * 100)}%` : ""),
        tile("🔎 Kuzatuvlar", fmt(D.watches.length), `${D.watches.filter((w) => w.paused).length} ta ⏸`),
        tile("💎 Premium", fmt(prem), `${users.filter((u) => u.gift).length} ta sovg'a olgan`),
        tile("⭐ Tushum", fmt(D.tot.st || 0), `${S.range} kunda: ${fmt(sum(pts, "st"))} ⭐`),
        tile("🎉 Bilet xabarlari", fmt(D.tot.nt || 0), `${S.range} kunda: ${fmt(sum(pts, "nt"))}`),
        tile("💬 Takliflar / muammolar", fmt(D.fbs.length), `${D.fbs.filter((f) => !f.ok).length} tasi javobsiz`),
        tile("🤝 Do'st orqali kelgan", fmt(D.users.filter((u) => u.ref).length), `${D.users.filter((u) => u.refok).length} tasi hisoblangan`)),
      inviters(),
      card("Yangi foydalanuvchilar", `Kunlik · ${S.range} kunda jami ${fmt(sum(pts, "nu"))}`, barChart(pts, "nu", { label: "Yangi" })),
      card("🎉 Bilet xabarlari (joy chiqdi)", `Kunlik · jami ${fmt(sum(pts, "nt"))}; "joy kam qoldi": ${fmt(sum(pts, "lw"))}`, barChart(pts, "nt", { label: "Xabarlar" })),
      card("⭐ Tushum (Stars)", `Kunlik · ${fmt(sum(pts, "pay"))} ta to'lov`, barChart(pts, "st", { label: "Tushum", unit: " ⭐" })),
      card("🎁 Takliflar orqali kelganlar", `Kunlik · ${fmt(sum(pts, "ref"))} ta; Premium'ga almashtirilgan: ${fmt(sum(pts, "frx"))}`, barChart(pts, "ref", { label: "Taklif" })),
      card("🔍 Tezkor qidiruvlar", `Kunlik · jami ${fmt(sum(pts, "qs"))}`, barChart(pts, "qs", { label: "Qidiruv" })),
      card("🌐 Saytlarga so'rovlar", `Kunlik · bloklash (429): ${fmt(sum(pts, "bl"))}`, barChart(pts, "rq", { label: "So'rovlar" })),
      card("Transport bo'yicha kuzatuvlar", null, hbars(["rail", "air", "bus"].map((k) => ({ label: KIND[k][0], v: kinds[k], color: KIND[k][1] })))),
      card("🔝 Eng ko'p kuzatilgan yo'nalishlar", null, top.length ? hbars(top.map(([r, x]) => ({ label: r, v: x.v, color: KIND[x.kind][1], extra: KIND[x.kind][0] })))
        : h("div", { class: "empty" }, "Hozircha yo'q"),
        top.length ? h("div", { class: "legend" }, ["rail", "air", "bus"].map((k) => h("span", {}, h("i", { style: `background:${KIND[k][1]}` }), KIND[k][0]))) : null),
      card("Barcha kunlik raqamlar", null, table(pts, [["nu", "Yangi"], ["nt", "Xabar"], ["qs", "Qidiruv"], ["rq", "So'rov"], ["pay", "To'lov"], ["st", "⭐"], ["ref", "Taklif"]])),
    ];
  }

  // Kim kimni taklif qilgan
  function inviters() {
    const D = S.data, by = {};
    D.users.filter((u) => u.ref).forEach((u) => { (by[u.ref] = by[u.ref] || []).push(u); });
    const rows = Object.entries(by).map(([id, xs]) => ({ u: D.users.find((x) => x.id === +id), xs })).filter((r) => r.u)
      .sort((a, b) => b.xs.length - a.xs.length);
    return card("🤝 Do'st taklif qilganlar", rows.length ? `${rows.length} kishi · jami ${fmt(rows.reduce((a, r) => a + r.xs.length, 0))} ta do'st` : null,
      rows.length ? h("div", { class: "list" }, rows.slice(0, 15).map((r) => h("div", { class: "item", onclick: () => userSheet(r.u.id) },
        h("div", { class: "main" }, h("div", { class: "t1" }, uname(r.u)),
          h("div", { class: "t2" }, r.xs.map(uname).join(", "))),
        h("div", { class: "r" }, `${r.xs.length} ta`, h("br"), `bo'sh: ${r.u.fr}`))))
        : h("div", { class: "empty" }, "Hali hech kim do'st taklif qilmagan"));
  }

  function users() {
    const D = S.data, now = Date.now() / 1000, q = S.uq.trim().toLowerCase();
    let list = D.users.slice();
    const F = {
      all: () => true, prem: (u) => u.pr > now || u.admin, free: (u) => !(u.pr > now) && !u.admin,
      act: (u) => Date.now() - Date.parse((u.last || "1970-01-01 00:00").replace(" ", "T") + ":00+05:00") < 7 * 864e5,
      blk: (u) => u.blk, paid: (u) => u.npay > 0,
    };
    list = list.filter(F[S.uf]).filter((u) => !q || [u.name, u.un, String(u.id)].some((x) => (x || "").toLowerCase().includes(q)));
    list.sort((a, b) => (b.last || "").localeCompare(a.last || ""));
    const input = h("input", { class: "search", type: "search", placeholder: "Ism, @username yoki ID…", value: S.uq });
    input.addEventListener("input", () => { S.uq = input.value; const pos = input.selectionStart; render(); const n = document.querySelector("input.search"); n && (n.focus(), n.setSelectionRange(pos, pos)); });
    return [
      input,
      chips([["all", `Hammasi (${D.users.length})`], ["prem", "💎 Premium"], ["free", "🆓 Bepul"], ["act", "🟢 Faol 7 kun"], ["paid", "⭐ To'laganlar"], ["blk", "🚫 Bloklagan"]], S.uf, (v) => { S.uf = v; render(); }),
      list.length ? h("div", { class: "list" }, list.map((u) => h("div", { class: "item", onclick: () => userSheet(u.id) },
        h("div", { class: "main" },
          h("div", { class: "t1" }, uname(u), u.admin ? h("span", { class: "badge b-mut" }, "admin") : null,
            u.pr > now && !u.admin ? h("span", { class: "badge b-prem" }, "💎") : null, u.blk ? h("span", { class: "badge b-crit" }, "bloklagan") : null),
          h("div", { class: "t2" }, (u.un ? "@" + u.un + " · " : "") + `${u.w} kuzatuv · ${u.kinds.map((k) => KIND[k][0].split(" ")[0]).join("") || "—"} · ${(u.lg || "?").toUpperCase()}`)),
        h("div", { class: "r" }, ago(u.last), h("br"), u.paid ? `${fmt(u.paid)} ⭐` : "")))) : h("div", { class: "empty" }, "Topilmadi"),
    ];
  }

  function userSheet(id) {
    const D = S.data, u = D.users.find((x) => x.id === id); if (!u) return;
    const now = Date.now() / 1000, ws = D.watches.filter((w) => w.uid === id), ps = D.pays.filter((p) => p.uid === id);
    const refBy = u.ref ? D.users.find((x) => x.id === u.ref) : null;
    const invited = D.users.filter((x) => x.ref === id);
    const fbs = D.fbs.filter((f) => f.u === id);
    const body = [
      h("h2", {}, uname(u)),
      h("div", { class: "sub" }, (u.un ? "@" + u.un + " · " : "") + "ID " + u.id),
      h("div", { class: "btns" }, h("button", { class: "btn pri wide", onclick: () => compose(id) }, "✉️ Xabar yozish")),
      h("div", { class: "sec" }, "Ma'lumot"),
      kv([["Holat", u.admin ? "👑 admin" : u.pr > now ? `💎 Premium · ${dt(u.pr)} gacha` : u.pr ? `🆓 Bepul (Premium ${dt(u.pr)} da tugagan)` : "🆓 Bepul"],
        ["Til", (u.lg || "tanlanmagan").toUpperCase()], ["Qo'shilgan", u.since || "—"], ["Oxirgi faollik", `${u.last || "—"} (${ago(u.last)})`],
        ["Kuzatuvlar", String(u.w)], ["Bilet xabarlari", fmt(u.nt)], ["To'lovlar", `${u.npay} ta · ${fmt(u.paid)} ⭐`],
        ["Takliflar / muammolar", `${u.fbn} ta` + (u.fbo ? ` (${u.fbo} javobsiz)` : "")],
        ["Taklif qilgan do'stlar", `${u.frt} ta (ishlatilmagan: ${u.fr})`], ["Kim taklif qilgan", refBy ? uname(refBy) : u.ref ? String(u.ref) : "—"],
        ["Sovg'a Premium", u.gift ? "ha" : "yo'q"], ["Bloklagan", u.blk ? "ha" : "yo'q"]]),
    ];
    if (!u.admin) {
      body.push(h("div", { class: "sec" }, "💎 Premium boshqaruvi"),
        h("div", { class: "btns" },
          [1, 7, 30].map((d) => h("button", { class: "btn pri", onclick: () => act({ act: "premium", uid: id, days: d }, `${uname(u)} ga ${d} kun Premium berilsinmi?`) }, `+${d} kun`)),
          u.pr > now ? h("button", { class: "btn dan wide", onclick: () => act({ act: "premium", uid: id, days: 0 }, `${uname(u)} dan Premium olib qo'yilsinmi?`) }, "Premium'ni bekor qilish") : null));
    }
    if (fbs.length) body.push(h("div", { class: "sec" }, `💬 Takliflari (${fbs.length})`), h("div", {}, fbs.map(fbCard)));
    body.push(h("div", { class: "sec" }, `Kuzatuvlar (${ws.length})`), ws.length ? h("div", { class: "list" }, ws.map((w) => {
      const r = watchRow(w); r.addEventListener("click", () => watchSheet(w.id)); return r; })) : h("div", { class: "empty" }, "Yo'q"));
    if (ps.length) body.push(h("div", { class: "sec" }, "To'lovlar"), h("div", { class: "list" }, ps.map((p) => payRow(p, true))));
    if (invited.length) body.push(h("div", { class: "sec" }, `🤝 Taklif qilgan do'stlari (${invited.length})`),
      h("div", { class: "list" }, invited.map((x) => h("div", { class: "item", onclick: () => userSheet(x.id) },
        h("div", { class: "main" }, h("div", { class: "t1" }, uname(x)), h("div", { class: "t2" }, `qo'shilgan: ${x.since || "—"}`)),
        h("div", { class: "r" }, x.refok ? h("span", { class: "badge b-good" }, "hisoblangan") : h("span", { class: "badge b-mut" }, "til tanlamagan"))))));
    const tl = h("div", {}, h("div", { class: "empty" }, "Yuklanmoqda…"));
    body.push(h("div", { class: "sec" }, "🧾 Faoliyat tarixi"), tl);
    body.push(h("div", { class: "btns" }, h("button", { class: "btn wide", onclick: closeSheet }, "Yopish")));
    openSheet(body);
    api("api/events", { uid: id }).then((r) => tl.replaceChildren(r.ev.length ? h("div", {}, r.ev.map((e) => evRow(e, true)))
      : h("div", { class: "empty" }, "Hali yozuv yo'q"))).catch(() => tl.replaceChildren(h("div", { class: "empty" }, "Yuklab bo'lmadi")));
  }
  const kv = (rows) => h("div", { class: "kv" }, rows.flatMap(([k, v]) => [h("div", { class: "k" }, k), h("div", { class: "v" }, v)]));

  function watchSheet(wid) {
    const D = S.data, w = D.watches.find((x) => x.id === wid); if (!w) return;
    const u = D.users.find((x) => x.id === w.uid);
    openSheet([
      h("h2", {}, KIND[w.kind][0].split(" ")[0] + " " + w.route),
      h("div", { class: "sub" }, `Kuzatuv #${w.id}`),
      kv([["Egasi", u ? uname(u) : String(w.uid)], ["Borish sanalari", w.ds.join(", ")], ["Qaytish", w.rd.join(", ") || "—"],
        ["Filtrlar", (w.filters || "—").replace(/<[^>]+>/g, "")], ["Tanlangan reyslar", w.tr ? `${w.tr} ta` : "hammasi"],
        ["Joyli variantlar", `${w.offers} ta · ${fmt(w.seats)} joy`],
        ["Holat", w.err ? "xato / boshlang'ich" : w.paused ? "⏸ to'xtatilgan (Premium tugagan)" : w.partial ? "⏸ qisman" : "✅ faol"]]),
      h("div", { class: "btns" },
        h("button", { class: "btn wide", onclick: () => userSheet(w.uid) }, "👤 Egasining sahifasi"),
        h("button", { class: "btn dan wide", onclick: () => act({ act: "wdel", wid: w.id }, `"${w.route}" kuzatuvi o'chirilsinmi? Foydalanuvchiga xabar borilmaydi.`, () => userSheet(w.uid)) }, "🗑 Kuzatuvni o'chirish"),
        h("button", { class: "btn wide", onclick: closeSheet }, "Yopish")),
    ]);
  }

  // Xabar yozish (taklifga javob yoki oddiy xabar)
  function compose(uid, fb) {
    const D = S.data, u = D.users.find((x) => x.id === uid); if (!u) return;
    const ta = h("textarea", { class: "inp", maxlength: "3500", placeholder: "Xabar matni…" });
    const f = fb ? D.fbs.find((x) => x.i === fb) : null;
    openSheet([
      h("h2", {}, f ? "↩️ Javob yozish" : "✉️ Xabar yozish"),
      h("div", { class: "sub" }, `${uname(u)} ga · u "Bot egasidan javob" sarlavhasi bilan oladi`),
      f ? h("div", { class: "card" }, h("div", { class: "note" }, `${f.t} · taklifi:`), h("p", { class: "msg" }, f.x)) : null,
      u.blk ? h("p", { class: "note" }, "⚠️ Bu foydalanuvchi botni bloklagan — xabar yetib bormasligi mumkin.") : null,
      ta,
      h("div", { class: "btns" },
        h("button", { class: "btn pri wide", onclick: () => {
          const t = ta.value.trim(); if (!t) return alertMsg("Matn yozing");
          act({ act: "msg", uid, text: t, fb: fb || null }, `${uname(u)} ga xabar yuborilsinmi?`, () => (fb ? (closeSheet(), S.tab = "msgs", render()) : userSheet(uid)));
        } }, "Yuborish"),
        h("button", { class: "btn wide", onclick: () => (fb ? closeSheet() : userSheet(uid)) }, "Bekor qilish")),
    ]);
    setTimeout(() => ta.focus(), 50);
  }

  function act(req, question, after) {
    const go = async () => {
      try {
        const r = await api("api/action", req);
        TG && TG.HapticFeedback && TG.HapticFeedback.notificationOccurred(r.ok ? "success" : "error");
        alertMsg(r.msg);
        await load();
        if (after) after(); else if (req.uid) { closeSheet(); userSheet(req.uid); }
      } catch (e) { alertMsg(e.message === "denied" ? "Kirish taqiqlangan" : e.message); }
    };
    if (TG && TG.showConfirm) TG.showConfirm(question, (ok) => ok && go()); else if (confirm(question)) go();
  }
  const alertMsg = (m) => (TG && TG.showAlert ? TG.showAlert(m) : alert(m));

  // ---------- xabarlar
  function fbCard(f) {
    const D = S.data, u = D.users.find((x) => x.id === f.u);
    return h("div", { class: "card" },
      h("div", { class: "ev", style: "padding:0;border:0" },
        h("div", { class: "bd" }, h("div", { class: "hd" },
          h("b", { class: "lnk", onclick: () => userSheet(f.u) }, u ? uname(u) : String(f.u)),
          h("span", { class: "tm" }, f.t)),
          h("div", { class: "ds" }, (u && u.un ? "@" + u.un + " · " : "") + "ID " + f.u + " · ",
            f.ok ? h("span", { class: "badge b-good" }, "hal qilingan") : h("span", { class: "badge b-warn" }, "javobsiz")))),
      h("p", { class: "msg" }, f.x),
      f.a.map((a) => h("div", { class: "ans" }, h("div", { class: "note" }, `↩️ Javobingiz · ${a.t}`), h("p", { class: "msg" }, a.x))),
      h("div", { class: "btns", style: "grid-template-columns:1fr 1fr" },
        h("button", { class: "btn pri", onclick: () => compose(f.u, f.i) }, f.a.length ? "↩️ Yana yozish" : "↩️ Javob yozish"),
        h("button", { class: "btn", onclick: () => act({ act: "fbdone", id: f.i }, f.ok ? "Qayta ochilsinmi?" : "Hal qilindi deb belgilansinmi?", () => render()) },
          f.ok ? "Qayta ochish" : "✅ Hal qilindi")));
  }

  function msgs() {
    const D = S.data, open = D.fbs.filter((f) => !f.ok);
    const top = chips([["inbox", `📥 Javobsiz (${open.length})`], ["all", `💬 Barcha takliflar (${D.fbs.length})`], ["sent", "📤 Yuborilganlar"], ["bc", "📣 E'lon yozish"]],
      S.mt, (v) => { S.mt = v; render(); if (v === "sent") loadLog(true); });
    top.classList.add("wrap");
    if (S.mt === "inbox" || S.mt === "all") {
      const xs = S.mt === "inbox" ? open : D.fbs;
      return [top, xs.length ? h("div", {}, xs.map(fbCard))
        : h("div", { class: "empty" }, S.mt === "inbox" ? "✅ Javobsiz taklif yo'q" : "Hali taklif kelmagan (takliflar matni shu yangilanishdan boshlab saqlanadi)")];
    }
    if (S.mt === "bc") {
      const n = D.users.filter((u) => !u.blk).length;
      const ta = h("textarea", { class: "inp", maxlength: "3500", placeholder: "E'lon matni… (ikkala tilda yozsangiz, hamma tushunadi)" });
      ta.value = S.bcText; ta.addEventListener("input", () => { S.bcText = ta.value; });
      return [top, card("📣 Hamma foydalanuvchilarga e'lon", `${n} ta foydalanuvchiga boradi (bloklaganlar tashqari). Sarlavha: "📣 E'lon".`, ta,
        D.bc_busy ? h("p", { class: "note" }, "⏳ Oldingi e'lon hali yuborilmoqda…") : null,
        h("div", { class: "btns" }, h("button", { class: "btn pri wide", onclick: () => {
          const t = ta.value.trim(); if (!t) return alertMsg("Matn yozing");
          act({ act: "bc", text: t }, `E'lon ${n} ta foydalanuvchiga yuborilsinmi? Buni qaytarib bo'lmaydi.`, () => { S.bcText = ""; render(); });
        } }, `Yuborish (${n} kishiga)`)))];
    }
    return [top, logList(["rep", "bc"])];
  }

  // ---------- jurnal
  async function loadLog(reset) {
    if (S.logBusy) return; S.logBusy = true;
    const g = S.tab === "msgs" ? ["rep", "bc"] : (EVG.find((x) => x[0] === S.lg) || [])[2];
    try {
      const before = !reset && S.log.length ? S.log[S.log.length - 1].i : null;
      const r = await api("api/events", { before, kinds: g || null, q: S.tab === "log" ? S.lq : "" });
      S.log = reset ? r.ev : S.log.concat(r.ev); S.logMore = r.more;
    } catch (e) { if (e.message === "denied") return denied(); }
    finally { S.logBusy = false; }
    const box = document.getElementById("logbox"); if (box) box.replaceChildren(...logItems());
  }
  function logItems() {
    if (!S.log.length) return [h("div", { class: "empty" }, S.logBusy ? "Yuklanmoqda…" : "Yozuv yo'q")];
    return [h("div", { class: "card" }, S.log.map((e) => evRow(e))),
      S.logMore ? h("div", { class: "btns" }, h("button", { class: "btn wide", onclick: () => loadLog(false) }, "Yana yuklash")) : null];
  }
  function logList() { return h("div", { id: "logbox" }, logItems()); }
  function evRow(e, compact) {
    const [ic, title] = EV[e.k] || ["•", e.k];
    const D = S.data, f = e.f ? D.users.find((x) => x.id === e.f) : null;
    const who = e.u ? (e.name || (e.un ? "@" + e.un : String(e.u))) : "";
    let ds = "";
    if (e.k === "nt" && e.s === "drop") ds = "📉 Narx tushdi · " + (e.r || "");
    else if (e.r) ds = e.r;
    if (e.k === "pay" || e.k === "rfd") ds = `${fmt(e.s)} ⭐ · ${e.d} kun`;
    if (e.k === "prem") ds = e.d ? `+${e.d} kun berildi` : "bekor qilindi";
    if (e.k === "frx") ds = `${e.d} kun · ${e.n} do'st evaziga`;
    if (e.k === "bc") ds = `${fmt(e.n)} ta yetib bordi · ${fmt(e.f)} ta yo'q`;
    if (e.k === "rep" && !e.ok) ds = "⚠️ yetib bormadi (bloklagan)";
    if (e.k === "ref") ds = "Taklif qilingan: " + (f ? uname(f) : e.f);
    if (e.k === "runlock") ds = `${fmt(e.d)} daqiqa pauzadan keyin`;
    if (e.k === "sdown" || e.k === "sup") ds = ({ rail: "🚆 Poyezd", air: "✈️ Samolyot", bus: "🚌 Avtobus" }[e.s] || e.s)
      + (e.k === "sup" ? ` · ${fmt(e.d)} daqiqa ishlamadi` : "");
    if (e.k === "wdel") ds += e.by === "admin" ? " · admin o'chirdi" : " · o'zi o'chirdi";
    if (e.by === "app" || e.by === "bot") ds += e.by === "app" ? " · mini app'dan" : " · botdan";
    const msg = e.x ? h("p", { class: "msg" }, e.x) : null;
    if (msg) msg.addEventListener("click", () => msg.classList.toggle("open"));
    return h("div", { class: "ev" }, h("div", { class: "ic" }, ic),
      h("div", { class: "bd" },
        h("div", { class: "hd" }, h("b", {}, title + (who && !compact ? " — " : ""),
          who && !compact ? h("span", { class: "lnk", onclick: () => userSheet(e.u) }, who) : null), h("span", { class: "tm" }, e.t)),
        ds ? h("div", { class: "ds" }, ds) : null, msg));
  }
  function journal() {
    const input = h("input", { class: "search", type: "search", placeholder: "Matn, yo'nalish, ism yoki ID…", value: S.lq });
    let tmo; input.addEventListener("input", () => { S.lq = input.value; clearTimeout(tmo); tmo = setTimeout(() => loadLog(true), 400); });
    const c = chips(EVG.map(([k, l]) => [k, l]), S.lg, (v) => { S.lg = v; render(); loadLog(true); });
    c.classList.add("wrap");
    const cnt = S.data.evc || {};
    return [input, c,
      h("div", { class: "note", style: "margin:4px 2px 8px" }, `Jurnalda: ${fmt(Object.values(cnt).reduce((a, b) => a + b, 0))} ta yozuv · bilet xabarlari ${fmt((cnt.nt || 0) + (cnt.lw || 0))}, to'lovlar ${fmt(cnt.pay || 0)}, takliflar ${fmt(cnt.fb || 0)}`),
      logList()];
  }

  function watchRow(w) {
    const st = w.err ? ["xato", "b-crit"] : w.paused ? ["⏸ to'xtatilgan", "b-warn"] : w.partial ? ["⏸ qisman", "b-warn"] : w.offers ? [`${w.offers} ta joyli`, "b-good"] : ["joy yo'q", "b-mut"];
    const dates = w.ds.map(day).join(", ") + (w.rd.length ? " ⇄ " + w.rd.map(day).join(", ") : "");
    return h("div", { class: "item" }, h("div", { class: "dot", style: `background:${KIND[w.kind][1]}` }),
      h("div", { class: "main" }, h("div", { class: "t1" }, w.route),
        h("div", { class: "t2" }, `${dates}${w.filters ? " · " + w.filters.replace(/<[^>]+>/g, "") : ""}${w.tr ? ` · ${w.tr} ta reys` : ""}`)),
      h("div", { class: "r" }, h("span", { class: "badge " + st[1] }, st[0]), h("br"), w.user ? w.user : ""));
  }

  function watches() {
    const D = S.data;
    const F = { all: () => true, rail: (w) => w.kind === "rail", air: (w) => w.kind === "air", bus: (w) => w.kind === "bus",
      seat: (w) => w.offers > 0, pause: (w) => w.paused || w.partial, err: (w) => w.err };
    const list = D.watches.filter(F[S.wf]).sort((a, b) => b.id - a.id);
    return [
      chips([["all", `Hammasi (${D.watches.length})`], ["rail", "🚆"], ["air", "✈️"], ["bus", "🚌"], ["seat", "✅ Joy bor"], ["pause", "⏸"], ["err", "⚠️ Xato"]], S.wf, (v) => { S.wf = v; render(); }),
      list.length ? h("div", { class: "list" }, list.map((w) => { const r = watchRow(w); r.addEventListener("click", () => watchSheet(w.id)); return r; })) : h("div", { class: "empty" }, "Kuzatuv yo'q"),
    ];
  }

  function payRow(p, inSheet) {
    const refund = !p.refunded && p.c ? h("button", { class: "btn dan", style: "padding:6px 10px;margin-top:4px", onclick: (ev) => {
      ev.stopPropagation();
      act({ act: "refund", uid: p.uid, c: p.c }, `${p.name || p.uid} ning ${p.t} dagi ${p.stars} ⭐ to'lovi qaytarilsinmi? Yulduzlar unga qaytadi, Premium ${p.days} kunga qisqaradi.`);
    } }, "↩️ Refund") : null;
    return h("div", { class: "item", onclick: inSheet ? null : () => userSheet(p.uid) },
      h("div", { class: "main" }, h("div", { class: "t1" }, `${fmt(p.stars)} ⭐ — ${p.days} kun`, p.refunded ? h("span", { class: "badge b-crit" }, "qaytarilgan") : null),
        h("div", { class: "t2" }, inSheet ? (p.refunded && p.rt ? `qaytarilgan: ${p.rt}` : "") : (p.name || p.uid) + (p.un ? " @" + p.un : "") + (p.refunded && p.rt ? ` · qaytarilgan: ${p.rt}` : ""))),
      h("div", { class: "r" }, p.t || "", refund ? h("br") : null, refund));
  }

  function pays() {
    const D = S.data, ok = D.pays.filter((p) => !p.refunded);
    const byPlan = {}; ok.forEach((p) => { byPlan[p.days] = (byPlan[p.days] || 0) + p.stars; });
    const payers = new Set(ok.map((p) => p.uid)).size;
    return [
      h("div", { class: "grid" },
        tile("⭐ Jami tushum", fmt(ok.reduce((a, p) => a + p.stars, 0))),
        tile("🧾 To'lovlar", fmt(ok.length), `${D.pays.length - ok.length} ta qaytarilgan`),
        tile("👤 To'laganlar", fmt(payers), payers ? `o'rtacha ${fmt(Math.round(ok.reduce((a, p) => a + p.stars, 0) / payers))} ⭐` : "")),
      card("Tariflar bo'yicha tushum", Object.values(D.plans).map((p) => `${p.days} kun — ${p.stars} ⭐ yoki ${p.friends} do'st`).join(" · "),
        Object.keys(byPlan).length ? hbars(Object.entries(byPlan).map(([d, v]) => ({ label: `${d} kunlik`, v })), { unit: " ⭐" }) : h("div", { class: "empty" }, "Hali to'lov yo'q")),
      h("div", { class: "sec" }, "Barcha to'lovlar"),
      D.pays.length ? h("div", { class: "list" }, D.pays.map((p) => payRow(p))) : h("div", { class: "empty" }, "Hali to'lov yo'q"),
      h("div", { class: "note", style: "margin-top:8px" }, "Refund — to'lov yulduzlari Telegram orqali egasiga qaytariladi va shu to'lov bergan Premium kunlari olib tashlanadi."),
    ];
  }

  function sys() {
    const D = S.data, m = D.mem || {}, c = D.cycle;
    const meter = (label, used, total, color) => total ? [h("div", { class: "kv" }, h("div", { class: "k" }, label), h("div", { class: "v" }, `${fmt(used)} / ${fmt(total)} MB`)),
      h("div", { class: "meter" }, h("div", { style: `width:${Math.min(100, used / total * 100)}%;background:${color}` }))] : [];
    const memUsed = m.MemTotal ? m.MemTotal - m.MemAvailable : 0, memColor = m.MemTotal && m.MemAvailable < 150 ? "var(--critical)" : "var(--series-1)";
    return [
      card("⚙️ Bot", null, h("div", { class: "kv" },
        ...[["Bot", "@" + D.bot], ["Versiya", D.rev || "—"], ["Ishlash vaqti", dur(D.uptime)], ["Eski bot javobchisi", c.old_bot ? "✅ yoqilgan" : "o'chirilgan"]]
          .flatMap(([k, v]) => [h("div", { class: "k" }, k), h("div", { class: "v" }, v)]))),
      card("🔄 Tekshiruv tsikllari", null, h("div", { class: "kv" }, ...[
        ["🚆✈️ Oxirgi aylanish", `${c.rail_n} so'rov · ${c.rail_s} s`], ["Tanaffus", c.intervals.join(", ") + " s"],
        ["🚌 Avtobus aylanishi", `${c.bus_n} sahifa · ${c.bus_s} s`],
        ["Sayt bloklashi", c.backoff ? `⚠️ ${Math.round(c.backoff / 60)} daq. kutish` : "✅ yo'q"],
        ["🚆 Poyezd sayti himoyasi", c.rail_lock ? `🛑 ${dt(c.rail_lock)} dan beri · keyingi sinov ${Math.ceil(c.rail_retry / 60)} daq.dan keyin` : "✅ yo'q"],
        ["Avtobus pauzasi", c.bus_cool ? `⚠️ ${c.bus_cool} s` : "✅ yo'q"]].flatMap(([k, v]) => [h("div", { class: "k" }, k), h("div", { class: "v" }, v)]))),
      card("🖥 Server", m.load ? `Yuklama (1/5/15 daq.): ${m.load.join(" / ")}` : null,
        ...meter("Xotira (RAM)", memUsed, m.MemTotal, memColor),
        ...meter("Swap", (m.SwapTotal || 0) - (m.SwapFree || 0), m.SwapTotal, "var(--series-2)"),
        m.rss ? h("div", { class: "kv" }, h("div", { class: "k" }, "Bot jarayoni"), h("div", { class: "v" }, `${fmt(m.rss)} MB`)) : null),
      card("🎚 Cheklovlar", null, h("div", { class: "kv" }, ...[
        ["Bepul", `${D.limits.free_w} kuzatuv · ${D.limits.free_d} sana`], ["💎 Premium", `${D.limits.prem_w} kuzatuv · ${D.limits.prem_d} sana`],
        ...Object.values(D.plans).map((p) => [`${p.days} kun`, `${p.stars} ⭐ · ${p.friends} do'st`])].flatMap(([k, v]) => [h("div", { class: "k" }, k), h("div", { class: "v" }, v)]))),
      card("📈 Jami (bot ishga tushganidan beri)", null, h("div", { class: "kv" }, ...[
        ["Bilet xabarlari", D.tot.nt], ["\"Joy kam qoldi\"", D.tot.lw], ["Tezkor qidiruvlar", D.tot.qs], ["Saytga so'rovlar", D.tot.rq],
        ["Bloklash (429)", D.tot.bl], ["Takliflar (fikr)", D.tot.fb], ["Taklif orqali kelgan", D.tot.ref], ["To'lovlar", D.tot.pay]]
        .flatMap(([k, v]) => [h("div", { class: "k" }, k), h("div", { class: "v" }, fmt(v || 0))]))),
    ];
  }

  // ---------- sheet
  function openSheet(kids) {
    $("sheet").replaceChildren(...kids); $("sheet").hidden = false; $("sheetbg").hidden = false; $("sheet").scrollTop = 0;
    TG && TG.BackButton && TG.BackButton.show();
  }
  function closeSheet() { $("sheet").hidden = true; $("sheetbg").hidden = true; TG && TG.BackButton && TG.BackButton.hide(); }
  $("sheetbg").addEventListener("click", closeSheet);

  // ---------- render
  function render() {
    if (!S.data) return;
    hideTip();
    const pages = { home, users, watches, msgs, pays, log: journal, sys };
    $("main").replaceChildren(...pages[S.tab]());
  }
  $("tabs").addEventListener("click", (e) => {
    const b = e.target.closest("button[data-tab]"); if (!b) return;
    S.tab = b.dataset.tab;
    document.querySelectorAll("#tabs button").forEach((x) => x.classList.toggle("on", x === b));
    window.scrollTo(0, 0); render();
    if (S.tab === "log" || (S.tab === "msgs" && S.mt === "sent")) loadLog(true);
  });
  $("reload").addEventListener("click", load);

  // ---------- start
  if (TG) {
    TG.ready(); TG.expand();
    document.documentElement.dataset.theme = TG.colorScheme === "dark" ? "dark" : "light";
    TG.onEvent && TG.onEvent("themeChanged", () => { document.documentElement.dataset.theme = TG.colorScheme === "dark" ? "dark" : "light"; });
    TG.BackButton && TG.BackButton.onClick(closeSheet);
    try { TG.setHeaderColor && TG.setHeaderColor("secondary_bg_color"); } catch (e) { /* eski Telegram */ }
  }
  if (!TG || !TG.initData) denied(); else load();
  setInterval(() => { if (!document.hidden && $("sheet").hidden && !(document.activeElement && /TEXTAREA|INPUT/.test(document.activeElement.tagName))) load(); }, 60000);
})();
