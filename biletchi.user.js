// ==UserScript==
// @name         Biletchi — tezkor to'ldirish
// @namespace    biletchi
// @version      1.2
// @updateURL    https://raw.githubusercontent.com/doniyorjon-k/bilet-bot/main/biletchi.user.js
// @downloadURL  https://raw.githubusercontent.com/doniyorjon-k/bilet-bot/main/biletchi.user.js
// @description  Bot xabaridagi "🛒 Sotib olish" tugmasidan keyin poyezd, vagon, joy va yo'lovchini o'zi tanlaydi. "Joylarni band qilish" va to'lovni o'zingiz bosasiz.
// @match        https://eticket.uzrailpass.uz/*
// @run-at       document-start
// @grant        none
// ==/UserScript==

(function () {
  'use strict';

  const TASK_KEY = 'biletchi_task';
  const CFG_KEY = 'biletchi_cfg';
  const TASK_TTL = 15 * 60 * 1000; // 15 daqiqa

  // ------------------------------------------------ yordamchilar
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  const txt = (e) => (e.textContent || '').replace(/\s+/g, ' ').trim();
  const visible = (e) => !!e && e.offsetParent !== null;
  const norm = (s) => s.toLowerCase().replace(/[ʻʼ‘’`']/g, '').replace(/\s+/g, ' ').trim();

  async function waitFor(fn, timeout = 15000, step = 250) {
    const t0 = Date.now();
    while (Date.now() - t0 < timeout) {
      const v = fn();
      if (v) return v;
      await sleep(step);
    }
    return null;
  }

  function cfg() {
    try {
      return Object.assign({ names: [], lower: true }, JSON.parse(localStorage.getItem(CFG_KEY) || '{}'));
    } catch (e) {
      return { names: [], lower: true };
    }
  }

  function getTask() {
    try {
      const t = JSON.parse(localStorage.getItem(TASK_KEY) || 'null');
      if (t && Date.now() - t.ts < TASK_TTL) return t;
    } catch (e) { /* bo'sh */ }
    localStorage.removeItem(TASK_KEY);
    return null;
  }
  function setTask(t) { localStorage.setItem(TASK_KEY, JSON.stringify(t)); }
  function clearTask() { localStorage.removeItem(TASK_KEY); }

  // ------------------------------------------------ ekrandagi xabar paneli
  let bar;
  function say(msg, kind = 'info') {
    if (!bar) {
      bar = document.createElement('div');
      bar.style.cssText = 'position:fixed;left:12px;right:12px;bottom:12px;z-index:99999;padding:12px 16px;' +
        'border-radius:12px;font:600 15px/1.4 system-ui,sans-serif;color:#fff;box-shadow:0 6px 24px rgba(0,0,0,.25)';
      document.body.appendChild(bar);
    }
    bar.style.background = kind === 'ok' ? '#1f9d63' : kind === 'err' ? '#c0392b' : '#2d6cdf';
    bar.textContent = '🤖 Biletchi: ' + msg;
  }

  // ------------------------------------------------ sozlamalar tugmasi
  function settingsButton() {
    const b = document.createElement('button');
    b.textContent = '⚙️ Biletchi';
    b.style.cssText = 'position:fixed;right:12px;top:96px;z-index:99998;padding:6px 10px;border:0;' +
      'border-radius:8px;background:#2d6cdf;color:#fff;font:600 12px system-ui;cursor:pointer;opacity:.85';
    b.onclick = () => {
      const c = cfg();
      const names = prompt(
        "Saqlangan yo'lovchilardan kimlarni tanlay? Ismlarini vergul bilan yozing " +
        "(saytdagi \"saqlangan yo'lovchilar\" ro'yxatidagidek).\n" +
        "Nechta ism yozsangiz, shuncha joy tanlanadi. Bo'sh qoldirsangiz, 1 ta joy tanlanadi, " +
        "yo'lovchini esa o'zingiz tanlaysiz.",
        c.names.join(', '));
      if (names === null) return;
      const lower = confirm('Plaskart/kupe vagonlarida pastki joyni afzal ko\'raymi?\n(OK = ha, Cancel = farqi yo\'q)');
      localStorage.setItem(CFG_KEY, JSON.stringify({
        names: names.split(',').map((s) => s.trim()).filter(Boolean),
        lower,
      }));
      say("Sozlamalar saqlandi. Yo'lovchi formasi ochiq bo'lsa, hozir to'ldiraman.", 'ok');
      filledForm = null;
    };
    document.body.appendChild(b);
  }

  // ------------------------------------------------ 1-qadam: havoladan vazifani olish
  function readHash() {
    // saytning o'z havolasi: /pages/controller?date=DD.MM.YYYY&f=..&t=..&number=..&cls=..
    if (/\/pages\/controller/.test(location.pathname)) {
      const q = new URLSearchParams(location.search);
      const [d, mo, y] = (q.get('date') || '').split('.');
      if (q.get('f') && q.get('t') && q.get('number') && y) {
        setTask({ from: q.get('f'), to: q.get('t'), date: `${y}-${mo}-${d}`, train: q.get('number'),
                  cls: q.get('cls') || '', ts: Date.now(), stage: 'cars' });
      }
      return;
    }
    const m = location.hash.match(/tt=([^&]+)/);
    if (!m) return;
    const [from, to, date, train, cls] = decodeURIComponent(m[1]).split(',');
    if (!from || !to || !date || !train) return;
    setTask({ from, to, date, train, cls: cls || '', ts: Date.now(), stage: 'search' });
    history.replaceState(null, '', location.pathname);
  }

  const loggedIn = () => !!sessionStorage.getItem('token');

  // ------------------------------------------------ 2-qadam: poyezdni topib ochish
  async function doSearch(task) {
    say(`${task.train} poyezdi qidirilmoqda…`);
    const xsrf = decodeURIComponent((document.cookie.match(/XSRF-TOKEN=([^;]+)/) || [])[1] || '');
    const body = {
      directions: { forward: { date: task.date, depStationCode: task.from, arvStationCode: task.to } },
      routeType: 'INTERCITY',
    };
    const r = await fetch('/api/v3/handbook/trains/list', {
      method: 'POST', credentials: 'include',
      headers: { 'Content-Type': 'application/json', 'Accept-Language': 'uz', 'X-Custom-Language': 'uz', 'X-XSRF-TOKEN': xsrf },
      body: JSON.stringify(body),
    });
    if (!r.ok) throw new Error('qidiruv xatosi ' + r.status);
    const data = (await r.json()).data;
    const trains = (((data || {}).directions || {}).forward || {}).trains || [];
    if (!trains.some((t) => t.number === task.train)) throw new Error(task.train + ' poyezdi topilmadi');
    const [y, mo, d] = task.date.split('-');
    const disp = `${d}.${mo}.${y}`;
    data.directions.forward.date = disp;
    data.searchInfo = { direction: [{ depDate: disp, fullday: true, type: 'Forward' }] };
    sessionStorage.setItem('foundTrains', JSON.stringify(data));
    sessionStorage.setItem('sf-code', task.from);
    sessionStorage.setItem('st-code', task.to);
    sessionStorage.setItem('incomeSelectedTrain', task.train); // sayt poyezdni o'zi tanlaydi
    task.stage = 'cars';
    setTask(task);
    location.href = '/uz/pages/trains-page';
  }

  // ------------------------------------------------ 3-qadam: vagon va joy
  function isLowerSeat(n, carText) {
    const plats = /plaskart/i.test(carText);
    const kupe = /kupe|sv|lyuks/i.test(carText);
    if (!plats && !kupe) return true; // o'rindiqli vagonda farqi yo'q
    if (plats && n > 36) return n % 2 === 0; // yon joylar: juft = pastki
    return n % 2 === 1; // asosiy joylar: toq = pastki
  }

  async function pickSeats(task) {
    const c = cfg();
    const need = Math.max(1, c.names.length || 1);
    const typeCards = await waitFor(() => {
      const a = [...document.querySelectorAll('.car-types__card')].filter(visible);
      return a.length ? a : null;
    });
    if (!typeCards) throw new Error('vagon turlari chiqmadi');

    // kerakli klassdagi vagonni topish: har bir tur va vagonni aylanib chiqamiz
    for (const tc of typeCards) {
      tc.click();
      await sleep(700);
      const wagons = [...document.querySelectorAll('.cars__card')].filter(visible);
      for (const wg of (wagons.length ? wagons : [null])) {
        if (wg) { wg.click(); await sleep(700); }
        const info = txt(document.querySelector('.car-info__item') || document.body);
        if (task.cls && !task.cls.split('/').some((k) => info.includes(k))) continue;
        let free = [...document.querySelectorAll('g.free')].filter((g) => !/selected/.test(g.getAttribute('class')));
        if (free.length < need) continue;
        if (c.lower) {
          const low = free.filter((g) => isLowerSeat(parseInt(txt(g), 10), info));
          if (low.length >= need) free = low;
        }
        free.sort((a, b) => parseInt(txt(a), 10) - parseInt(txt(b), 10));
        const chosen = free.slice(0, need);
        for (const g of chosen) {
          g.dispatchEvent(new MouseEvent('click', { bubbles: true }));
          await sleep(300);
        }
        return { info, seats: chosen.map(txt) };
      }
    }
    throw new Error('mos bo\'sh joy qolmadi (ulgurmay qolgan bo\'lishi mumkin)');
  }

  // ------------------------------------------------ 4-qadam: yo'lovchilar
  async function fillPassengers() {
    const c = cfg();
    if (!c.names.length) {
      return "yo'lovchi tanlanmadi — ⚙️ Biletchi tugmasida ismlarni kiriting, hozir qo'lda tanlang";
    }
    const boxes = await waitFor(() => {
      const a = [...document.querySelectorAll('.controls-btn .ng-select-container')].filter(visible);
      return a.length ? a : null;
    });
    if (!boxes) return 'saqlangan yo\'lovchilar ro\'yxati topilmadi — qo\'lda to\'ldiring';
    const used = [];
    for (let i = 0; i < boxes.length; i++) {
      boxes[i].dispatchEvent(new MouseEvent('mousedown', { bubbles: true }));
      await sleep(400);
      const opts = [...document.querySelectorAll('.ng-dropdown-panel .ng-option')]
        .filter((o) => !/saqlangan/i.test(txt(o)));
      const want = norm(c.names[i] || '');
      const opt = want && opts.find((o) => norm(txt(o)).includes(want) && !used.includes(txt(o)));
      if (!opt) {
        document.body.click();
        return `"${c.names[i]}" saqlangan yo'lovchilar orasida topilmadi`;
      }
      used.push(txt(opt));
      opt.click();
      await sleep(700);
    }
    return '';
  }

  async function doCars(task) {
    say('Vagon va joy tanlanmoqda…');
    const res = await pickSeats(task);
    const next = await waitFor(() => [...document.querySelectorAll('button')]
      .find((b) => /Davom etish/i.test(txt(b)) && !b.disabled && visible(b)), 5000);
    if (!next) throw new Error('"Davom etish" tugmasi faollashmadi');
    next.click();
    say(`Joy: ${res.seats.join(', ')}. Yo'lovchi ma'lumotlari to'ldirilmoqda…`);
    await sleep(1500);
    const warn = await fillPassengers();
    clearTask();
    const book = await waitFor(() => [...document.querySelectorAll('button')]
      .find((b) => /band qilish/i.test(txt(b)) && visible(b)), 5000);
    if (book) {
      book.scrollIntoView({ block: 'center' });
      book.style.outline = '4px solid #f1c40f';
      book.style.outlineOffset = '3px';
    }
    say(`✅ Tayyor! ${task.train}, ${res.info}, joy ${res.seats.join(', ')}. ` +
        (warn ? `⚠️ ${warn}. ` : '') +
        'Tekshiring va "Joylarni band qilish" tugmasini O\'ZINGIZ bosing, keyin to\'lang.', warn ? 'err' : 'ok');
  }

  // ------------------------------------------------ qo'lda ochilgan yo'lovchi formasini ham to'ldirish
  let busy = false;
  let filledForm = null;
  function autoFillWatcher() {
    setInterval(async () => {
      if (busy || !cfg().names.length) return;
      const box = [...document.querySelectorAll('.controls-btn .ng-select-container')].filter(visible)[0];
      if (!box) { filledForm = null; return; }
      const ln = [...document.querySelectorAll('input[formcontrolname="lastname"]')].filter(visible)[0];
      if (!ln || ln.value || filledForm === box) return;
      filledForm = box;
      busy = true;
      try {
        say("Yo'lovchi ma'lumotlari to'ldirilmoqda…");
        const warn = await fillPassengers();
        const book = [...document.querySelectorAll('button')].find((b) => /band qilish/i.test(txt(b)) && visible(b));
        if (book) { book.style.outline = '4px solid #f1c40f'; book.style.outlineOffset = '3px'; }
        say(warn ? '⚠️ ' + warn : '✅ Yo\'lovchi tanlandi. Tekshiring va "Joylarni band qilish" ni o\'zingiz bosing.',
            warn ? 'err' : 'ok');
      } finally { busy = false; }
    }, 1000);
  }

  // ------------------------------------------------ asosiy
  async function run() {
    settingsButton();
    const task = getTask();
    autoFillWatcher();
    if (!task) return;
    busy = true;
    if (!loggedIn()) {
      say('Avval saytga kiring — kirgach, davom ettiraman.', 'err');
      if (!/\/auth\//.test(location.pathname)) { location.href = '/uz/auth/login'; return; }
      if (!(await waitFor(loggedIn, 10 * 60 * 1000, 1000))) return;
      await sleep(1500);
    }
    try {
      if (/cars-page/.test(location.pathname)) {
        await doCars(task);
      } else if (task.stage === 'cars') {
        // sayt o'zi poyezdni topib cars-page ga o'tkazadi
        say(`${task.train} poyezdi ochilmoqda…`);
        const ok = await waitFor(() => /cars-page/.test(location.pathname), 15000);
        if (ok) await doCars(task); else await doSearch(task);
      } else {
        await doSearch(task);
      }
    } catch (e) {
      clearTask();
      say('Xato: ' + e.message + '. Qolganini qo\'lda bajaring.', 'err');
    } finally {
      busy = false;
    }
  }

  readHash(); // sahifa yuklanishidan oldin: sayt manzilni o'zgartirib ulgurmasin
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', run);
  else run();
})();
