// Biletchi admin mini app. Ma'lumot faqat Telegram imzosi (initData) tekshirilgandan keyin keladi.
// Xavfsizlik: foydalanuvchi matnlari (ism, username) hech qachon innerHTML ga qo'yilmaydi — faqat textContent.
(function () {
  "use strict";
  const TG = window.Telegram && window.Telegram.WebApp;
  const KIND = { rail: ["🚆 Poyezd", "var(--series-1)"], air: ["✈️ Samolyot", "var(--series-2)"], bus: ["🚌 Avtobus", "var(--series-3)"] };
  const S = { data: null, tab: "home", range: 30, uq: "", uf: "all", wf: "all", busy: false };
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
      render();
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
        tile("🎉 Bilet xabarlari", fmt(D.tot.nt || 0), `${S.range} kunda: ${fmt(sum(pts, "nt"))}`)),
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
    const kv = (rows) => h("div", { class: "kv" }, rows.flatMap(([k, v]) => [h("div", { class: "k" }, k), h("div", { class: "v" }, v)]));
    const body = [
      h("h2", {}, uname(u)),
      h("div", { class: "sub" }, (u.un ? "@" + u.un + " · " : "") + "ID " + u.id),
      h("div", { class: "sec" }, "Ma'lumot"),
      kv([["Holat", u.admin ? "👑 admin" : u.pr > now ? `💎 Premium · ${dt(u.pr)} gacha` : u.pr ? `🆓 Bepul (Premium ${dt(u.pr)} da tugagan)` : "🆓 Bepul"],
        ["Til", (u.lg || "tanlanmagan").toUpperCase()], ["Qo'shilgan", u.since || "—"], ["Oxirgi faollik", `${u.last || "—"} (${ago(u.last)})`],
        ["Kuzatuvlar", String(u.w)], ["Bilet xabarlari", fmt(u.nt)], ["To'lovlar", `${u.npay} ta · ${fmt(u.paid)} ⭐`],
        ["Taklif qilgan", `${u.frt} ta (ishlatilmagan: ${u.fr})`], ["Kim taklif qilgan", refBy ? uname(refBy) : u.ref ? String(u.ref) : "—"],
        ["Sovg'a Premium", u.gift ? "ha" : "yo'q"], ["Bloklagan", u.blk ? "ha" : "yo'q"]]),
    ];
    if (!u.admin) {
      body.push(h("div", { class: "sec" }, "💎 Premium boshqaruvi"),
        h("div", { class: "btns" },
          [1, 7, 30].map((d) => h("button", { class: "btn pri", onclick: () => act({ act: "premium", uid: id, days: d }, `${uname(u)} ga ${d} kun Premium berilsinmi?`) }, `+${d} kun`)),
          u.pr > now ? h("button", { class: "btn dan wide", onclick: () => act({ act: "premium", uid: id, days: 0 }, `${uname(u)} dan Premium olib qo'yilsinmi?`) }, "Premium'ni bekor qilish") : null,
          ps.some((p) => !p.refunded) ? h("button", { class: "btn dan wide", onclick: () => act({ act: "refund", uid: id }, `${uname(u)} ning oxirgi to'lovi qaytarilsinmi? Yulduzlar unga qaytadi.`) }, "↩️ Oxirgi to'lovni qaytarish (refund)") : null));
    }
    body.push(h("div", { class: "sec" }, `Kuzatuvlar (${ws.length})`), ws.length ? h("div", { class: "list" }, ws.map(watchRow)) : h("div", { class: "empty" }, "Yo'q"));
    if (ps.length) body.push(h("div", { class: "sec" }, "To'lovlar"), h("div", { class: "list" }, ps.map(payRow)));
    body.push(h("div", { class: "btns" }, h("button", { class: "btn wide", onclick: closeSheet }, "Yopish")));
    openSheet(body);
  }

  function act(req, question) {
    const go = async () => {
      try {
        const r = await api("api/action", req);
        TG && TG.HapticFeedback && TG.HapticFeedback.notificationOccurred(r.ok ? "success" : "error");
        alertMsg(r.msg);
        await load(); closeSheet(); userSheet(req.uid);
      } catch (e) { alertMsg(e.message === "denied" ? "Kirish taqiqlangan" : e.message); }
    };
    if (TG && TG.showConfirm) TG.showConfirm(question, (ok) => ok && go()); else if (confirm(question)) go();
  }
  const alertMsg = (m) => (TG && TG.showAlert ? TG.showAlert(m) : alert(m));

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
      list.length ? h("div", { class: "list" }, list.map((w) => { const r = watchRow(w); r.addEventListener("click", () => userSheet(w.uid)); return r; })) : h("div", { class: "empty" }, "Kuzatuv yo'q"),
    ];
  }

  function payRow(p) {
    return h("div", { class: "item", onclick: () => userSheet(p.uid) },
      h("div", { class: "main" }, h("div", { class: "t1" }, `${fmt(p.stars)} ⭐ — ${p.days} kun`, p.refunded ? h("span", { class: "badge b-crit" }, "qaytarilgan") : null),
        h("div", { class: "t2" }, (p.name || p.uid) + (p.un ? " @" + p.un : ""))),
      h("div", { class: "r" }, p.t || ""));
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
      D.pays.length ? h("div", { class: "list" }, D.pays.map(payRow)) : h("div", { class: "empty" }, "Hali to'lov yo'q"),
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
    const pages = { home, users, watches, pays, sys };
    $("main").replaceChildren(...pages[S.tab]());
  }
  $("tabs").addEventListener("click", (e) => {
    const b = e.target.closest("button[data-tab]"); if (!b) return;
    S.tab = b.dataset.tab;
    document.querySelectorAll("#tabs button").forEach((x) => x.classList.toggle("on", x === b));
    window.scrollTo(0, 0); render();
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
  setInterval(() => { if (!document.hidden && $("sheet").hidden) load(); }, 60000);
})();
