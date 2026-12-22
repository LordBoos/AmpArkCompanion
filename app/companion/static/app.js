"use strict";
/* ARK Companion: jednostránková aplikace bez závislostí.
   Bezpečnost: texty ze serveru jen přes textContent (h()), jediné innerHTML je description_html (už vyčištěné backendem).
   Další obrazovky (Task 12) se registrují přes Companion.routes.<název> = async (main) => {...}. */
(() => {
  // ---------- pomocné funkce ----------
  function h(tag, props, ...kids) {
    const e = document.createElement(tag);
    for (const [k, v] of Object.entries(props || {})) {
      if (v == null || v === false) continue;
      if (k === "class") e.className = v;
      else if (k === "text") e.textContent = v;
      else if (k.startsWith("on")) e.addEventListener(k.slice(2), v);
      else if (k.startsWith(".")) e[k.slice(1)] = v;
      else e.setAttribute(k, v === true ? "" : v);
    }
    for (const c of kids.flat(Infinity)) if (c != null && c !== false) e.append(c);
    return e;
  }
  const safeImg = (u) => (typeof u === "string" && /^(https:\/\/|data:image\/)/.test(u) ? u : null);
  const fmtDate = (s) => (s ? new Date(s).toLocaleDateString("cs-CZ") : "");
  const fmtNum = (n) => Number(n || 0).toLocaleString("cs-CZ");
  const utc = (s) => Date.parse(/[zZ]|[+-]\d\d:?\d\d$/.test(s) ? s : s + "Z");

  function toast(msg, kind) {
    const host = document.querySelector("dialog[open]") || document.getElementById("toasts");
    let box = host;
    if (host.tagName === "DIALOG") box = host.querySelector(".toast-host") || host.appendChild(h("div", { class: "toast-host" }));
    const t = h("div", { class: "toast " + (kind || ""), role: kind === "error" ? "alert" : "status", text: msg });
    box.append(t);
    setTimeout(() => t.remove(), kind === "error" ? 7000 : 3500);
  }

  class ApiError extends Error {}
  async function api(path, opts = {}) {
    const init = { credentials: "same-origin", method: opts.method || "GET", headers: {} };
    if (opts.body !== undefined) { init.headers["Content-Type"] = "application/json"; init.body = JSON.stringify(opts.body); }
    let r;
    try { r = await fetch("/api" + path, init); } catch { throw new ApiError("Server neodpovídá, zkontroluj připojení"); }
    let data = null;
    try { data = await r.json(); } catch { /* prázdné tělo */ }
    if (r.status === 401 && path !== "/login") {
      S.user = null;
      if (location.hash !== "#/login") S.returnTo = location.hash;
      location.hash = "#/login";
      throw new ApiError("");
    }
    if (!r.ok) throw new ApiError((data && typeof data.detail === "string" && data.detail) || "Něco se nepovedlo (chyba " + r.status + ")");
    return data;
  }
  // tichý wrapper pro akce vyvolané uživatelem: chybu ukáže a vrátí undefined
  async function act(fn) {
    try { return await fn(); } catch (e) { if (e.message) toast(e.message, "error"); }
  }

  function dialog(build, cls) {
    const d = h("dialog", { class: cls || "" });
    build(d);
    d.addEventListener("close", () => d.remove());
    d.addEventListener("click", (e) => { if (e.target === d) d.close(); });
    document.body.append(d);
    d.showModal();
    return d;
  }
  // vrátí index zvoleného tlačítka, nebo null (Esc / zavření)
  function choice(title, text, buttons) {
    return new Promise((res) => {
      const d = dialog((d) => d.append(h("h3", { text: title }), h("p", { text }),
        h("div", { class: "btns" }, buttons.map((b, i) =>
          h("button", { class: "btn " + (b.cls || ""), type: "button", onclick: () => d.close(String(i)) }, b.label)))));
      d.addEventListener("close", () => res(d.returnValue === "" ? null : Number(d.returnValue)));
    });
  }

  // ---------- stav ----------
  const S = { user: null, returnTo: "", instances: null, data: {}, open: null, changed: {}, restart: {}, lastRestart: {}, cats: null,
    bs: { q: "", cat: "", sort: "popularity", page: 0, results: null, total: 0 }, cleanups: [] };
  const STATES = [["enabled", "Zapnutý"], ["passive", "Pasivní"], ["disabled", "Vypnutý"]];
  const STATUS = { current: ["aktuální", "on"], pending_restart: ["čeká na restart", "warn"], unknown: ["nelze ověřit", ""] };
  const WARN = "ASA ze světa smaže všechno, co mód vytvořil (stavby, dinosauři, itemy). Chceš místo toho přepnout na Pasivní?";
  const PAGE = 20;

  const Companion = { h, api, act, toast, dialog, choice, state: S, routes: {}, leaveGuard: null, markChanged: (iid) => markChanged(iid) };
  window.Companion = Companion;

  // AMP drží tři oddělené seznamy, takže pořadí platí jen uvnitř stavu; zobrazujeme stejně jako po načtení ze serveru
  const RANK = { enabled: 0, passive: 1, disabled: 2 };
  const grouped = (l) => l.map((m, i) => [m, i]).sort((a, b) => RANK[a[0].state] - RANK[b[0].state] || a[1] - b[1]).map((x) => x[0]);
  const modsOf = (iid) => (S.data[iid] && S.data[iid].mods) || [];
  const onServer = (iid, id) => modsOf(iid).find((m) => m.mod_id === id);
  const modName = (m) => m.name || "Mód " + m.mod_id;
  const logo = (url, name) => { const u = safeImg(url);
    return u ? h("img", { class: "logo", src: u, alt: "", loading: "lazy" }) : h("div", { class: "logo", "aria-hidden": "true", text: (name || "?").trim().charAt(0).toUpperCase() }); };

  async function loadInstances() { S.instances = await api("/instances"); if (!S.open || !S.instances.some((i) => i.instance_id === S.open)) S.open = S.instances[0] ? S.instances[0].instance_id : null; }
  async function loadMods(iid) {
    const d = S.data[iid] = S.data[iid] || {};
    try { d.mods = grouped(await api(`/instances/${iid}/mods`)); d.error = null; } catch (e) { if (!e.message) throw e; d.error = e.message; d.mods = d.mods || []; }
  }
  async function loadPolicy(iid) {
    const d = S.data[iid] = S.data[iid] || {};
    try { d.policy = await api(`/instances/${iid}/policy`); } catch (e) { if (!e.message) throw e; }
  }
  async function loadRestart(iid) { try { const r = await api(`/instances/${iid}/restart`); S.restart[iid] = r.active ? utc(r.ends_at) : null; S.lastRestart[iid] = r.last; } catch { /* odpočet je jen doplněk */ } }

  // ---------- rozvržení a router ----------
  const app = () => document.getElementById("app");
  function cleanup() { S.cleanups.forEach((f) => f()); S.cleanups = []; Companion.leaveGuard = null; }

  function shell(active) {
    const bar = h("header", { class: "topbar" }, h("h1", { text: "ARK Companion" }),
      h("nav", {}, h("a", { href: "#/mods", class: active === "mods" ? "active" : "", text: "Módy" }),
        h("a", { href: "#/overrides", class: active === "overrides" ? "active" : "", text: "Editor overrides" })),
      h("button", { class: "btn small", type: "button", text: "Odhlásit", onclick: () => act(async () => {
        await api("/logout", { method: "POST" }); S.user = null; S.instances = null; S.data = {}; location.hash = "#/login"; }) }));
    const banner = h("div", { class: "banner", id: "restart-banner", hidden: true, text: "Změny se projeví po restartu serveru." });
    const main = h("main", { id: "main" });
    app().replaceChildren(bar, banner, main);
    updateBanner();
    return main;
  }
  function updateBanner() { const b = document.getElementById("restart-banner"); if (b) b.hidden = !Object.values(S.changed).some(Boolean); }
  const markChanged = (iid) => { S.changed[iid] = true; updateBanner(); };

  let curHash = location.hash || "#/mods", skipRoute = false;
  async function route() {
    if (skipRoute) { skipRoute = false; return; }
    const hash = location.hash || "#/mods";
    // obrazovka s neuloženými změnami může odchod zrušit (vrátíme hash a další hashchange přeskočíme)
    if (Companion.leaveGuard && hash !== curHash && hash !== "#/login" && !(await Companion.leaveGuard())) { skipRoute = true; location.hash = curHash; return; }
    curHash = hash;
    cleanup();
    if (hash === "#/login") return viewLogin();
    if (!S.instances) { try { await loadInstances(); } catch (e) { if (e.message) { app().replaceChildren(h("div", { class: "empty", text: e.message })); } return; } }
    let m;
    if (hash === "#/mods") return viewMods(null);
    if ((m = hash.match(/^#\/mods\/(\d+)$/))) return viewMods(Number(m[1]));
    const name = hash.replace(/^#\//, "");
    if (Companion.routes[name]) return Companion.routes[name](shell(name));
    location.hash = "#/mods";
  }

  // ---------- přihlášení ----------
  function viewLogin() {
    const u = h("input", { id: "username", autocomplete: "username", required: true });
    const p = h("input", { id: "password", type: "password", autocomplete: "current-password", required: true });
    const form = h("form", { class: "panel login", onsubmit: (e) => { e.preventDefault(); act(async () => {
      const r = await api("/login", { method: "POST", body: { username: u.value, password: p.value } });
      S.user = r.username; S.instances = null; S.data = {};
      const back = S.returnTo && S.returnTo !== "#/login" ? S.returnTo : "#/mods"; S.returnTo = "";
      location.hash = back;
    }); } },
      h("h2", { text: "Přihlášení" }), h("p", { class: "muted", text: "Přihlas se jménem a heslem do AMP." }),
      h("label", {}, "Jméno", u), h("label", {}, "Heslo", p), h("button", { class: "btn primary", type: "submit", text: "Přihlásit" }));
    app().replaceChildren(form);
    u.focus();
  }

  // ---------- přehled módů ----------
  let leftEl, rightEl, detailId;
  async function viewMods(modId) {
    detailId = modId;
    const main = shell("mods");
    leftEl = h("aside", { class: "panel" });
    rightEl = h("section", { class: "panel" });
    main.append(h("div", { class: "layout" }, leftEl, rightEl));
    renderLeft();
    renderRight();
    if (S.open) await openServer(S.open);
    const timer = setInterval(() => { for (const iid of Object.keys(S.restart)) tickRestart(iid); }, 1000);
    const poll = setInterval(() => { const iid = S.open; if (!iid) return; const was = S.restart[iid], wasLast = JSON.stringify(S.lastRestart[iid]);
      loadRestart(iid).then(() => { const now = S.restart[iid]; if (!!was !== !!now || (was && now && Math.abs(was - now) > 2000) || wasLast !== JSON.stringify(S.lastRestart[iid])) renderRestartBits(iid); }); }, 5000);
    S.cleanups.push(() => { clearInterval(timer); clearInterval(poll); });
    if (!S.cats) api("/curseforge/categories").then((c) => { S.cats = c; if (detailId == null) renderRight(); }).catch(() => {});
    if (detailId == null && !S.bs.results) search();
  }

  async function openServer(iid) {
    S.open = iid;
    renderLeft();
    await Promise.all([loadMods(iid), S.data[iid] && S.data[iid].policy ? 0 : loadPolicy(iid), loadRestart(iid)]);
    if (S.open === iid) { renderLeft(); renderRight(true); }
  }

  function renderLeft() {
    if (!leftEl) return;
    leftEl.replaceChildren(h("div", { class: "hd" }, h("h2", { text: "Servery" })),
      ...(S.instances.length ? S.instances.map(serverBlock) : [ h("div", { class: "empty", text: "V AMP nejsou žádné ARK instance." })]));
  }

  function serverBlock(inst) {
    const iid = inst.instance_id, open = S.open === iid;
    const el = h("div", { class: "server" + (open ? " open" : "") },
      h("button", { class: "sh", type: "button", "aria-expanded": String(open), onclick: () => { if (!open) openServer(iid); } },
        h("span", { class: "name", text: inst.friendly_name }),
        h("span", { class: "pill " + (inst.running ? "on" : ""), text: inst.running ? "Běží" : "Neběží" })));
    if (!open) return el;
    const d = S.data[iid] || {};
    const body = h("div", { class: "sb" });
    if (!d.mods && !d.error) body.append(h("div", { class: "muted", text: "Načítám…" }));
    if (d.error) body.append(h("div", { class: "pill err", text: d.error }));
    if (d.mods) {
      body.append(restartBox(inst), policyBox(iid));
      body.append(d.mods.length ? h("ul", { class: "mods" }, d.mods.map((m, i) => modRow(iid, m, i))) : h("div", { class: "empty", text: "Zatím tu nejsou žádné módy. Přidej nějaký z vyhledávání vpravo." }));
    }
    el.append(body);
    return el;
  }

  // --- restart ---
  function restartBox(inst) {
    const iid = inst.instance_id, ends = S.restart[iid];
    const box = h("div", { class: "restart", "data-iid": iid });
    if (ends) {
      box.append(h("span", { class: "count", "data-count": iid }), h("button", { class: "btn small", type: "button", text: "Zrušit", onclick: () => act(async () => {
        await api(`/instances/${iid}/restart`, { method: "DELETE" }); S.restart[iid] = null; renderRestartBits(iid); toast("Restart zrušen"); }) }));
      tickRestart(iid, box);
    } else {
      box.append(h("button", { class: "btn primary", type: "button", disabled: !inst.running, title: inst.running ? null : "Server neběží",
        text: "Restartovat kvůli aktualizaci módů", onclick: () => act(async () => {
          await api(`/instances/${iid}/restart`, { method: "POST" }); S.changed[iid] = false; updateBanner();
          await loadRestart(iid); renderRestartBits(iid); toast("Odpočet restartu spuštěn"); }) }));
    }
    const last = S.lastRestart[iid];  // průběh a výsledek posledního restartu (včetně záchrany přes RCON)
    if (last) box.append(h("small", { class: "muted", text: `Poslední restart (${new Date(last.at).toLocaleString()}): ${last.message}` }));
    return box;
  }
  function tickRestart(iid, scope) {
    const ends = S.restart[iid];
    const el = (scope || document).querySelector(`[data-count="${iid}"]`);
    if (!ends || !el) return;
    const left = Math.max(0, Math.round((ends - Date.now()) / 1000));
    el.textContent = `Restart za ${Math.floor(left / 60)}:${String(left % 60).padStart(2, "0")}`;
    if (left === 0) { S.restart[iid] = null; setTimeout(() => { loadRestart(iid).then(() => { renderRestartBits(iid); loadMods(iid).then(() => { if (!document.querySelector("dialog[open], .dragging")) renderLeft(); }); }); }, 4000); }
  }
  // jen výměna boxu s odpočtem: formuláře, rozbalené sekce a probíhající tažení zůstanou beze změny
  function renderRestartBits(iid) {
    const old = document.querySelector(`.restart[data-iid="${iid}"]`), inst = S.instances.find((i) => i.instance_id === iid);
    if (old && inst) old.replaceWith(restartBox(inst)); else renderLeft();
  }

  // --- automatický restart ---
  function policyBox(iid) {
    const p = (S.data[iid] || {}).policy;
    if (!p) return null;
    const auto = h("input", { type: "checkbox", ".checked": p.auto_restart });
    const interval = h("select", {}, [[60, "1 hodinu"], [120, "2 hodiny"], [240, "4 hodiny"]].map(([v, t]) => h("option", { value: v, ".selected": p.interval_min === v }, t)));
    const warn = h("input", { value: p.warn_minutes.join(", "), "aria-label": "Varování v minutách" });
    const msg = h("input", { value: p.message, maxlength: "200", "aria-label": "Text varování" });
    const save = () => act(async () => {
      const w = warn.value.split(/[,\s]+/).filter(Boolean).map(Number);
      if (!w.length || !w.every((x) => Number.isInteger(x) && x >= 1 && x <= 60)) { toast("Varování zadej jako celá čísla 1 až 60, např. 15, 10, 5, 1", "error"); return; }
      if (!msg.value.trim()) { toast("Text varování nesmí být prázdný", "error"); return; }
      S.data[iid].policy = await api(`/instances/${iid}/policy`, { method: "PUT", body: { auto_restart: auto.checked, interval_min: Number(interval.value), warn_minutes: w, message: msg.value } });
      renderLeft(); toast("Nastavení uloženo");
    });
    return h("details", { class: "policy" }, h("summary", { text: "Automatický restart" }),
      h("div", { class: "form" },
        h("label", { class: "chk" }, auto, "Po aktualizaci módu restartovat server automaticky"),
        h("label", {}, "Kontrolovat aktualizace každou", interval),
        h("label", {}, "Varovat hráče (minuty před restartem)", warn),
        h("label", {}, "Text varování", msg),
        h("div", { class: "row" }, h("button", { class: "btn primary small", type: "button", text: "Uložit", onclick: save }))));
  }

  // --- řádek módu ---
  function modRow(iid, m, idx) {
    const [stText, stCls] = STATUS[m.status] || STATUS.unknown;
    const row = h("li", { class: "mod", draggable: "true", "data-id": m.mod_id },
      h("div", { class: "l1" }, h("span", { class: "grip", "aria-hidden": "true", title: "Přetažením změníš pořadí", text: "⠿" }), logo(m.logo_url, modName(m)),
        h("a", { class: "mname", href: "#/mods/" + m.mod_id, text: modName(m) }),
        h("span", { class: "pill " + stCls, text: stText })),
      h("div", { class: "l2" },
        h("div", { class: "seg", role: "group", "aria-label": "Stav módu" }, STATES.map(([v, t]) =>
          h("button", { type: "button", class: "s-" + v, "aria-pressed": String(m.state === v), text: t, onclick: () => { if (m.state !== v) changeState(iid, m, v); } }))),
        h("button", { class: "btn icon", type: "button", "aria-label": "Posunout nahoru", title: "Nahoru", disabled: idx === 0 || modsOf(iid)[idx - 1].state !== m.state, onclick: () => reorder(iid, m.mod_id, idx - 1), text: "↑" }),
        h("button", { class: "btn icon", type: "button", "aria-label": "Posunout dolů", title: "Dolů", disabled: idx === modsOf(iid).length - 1 || modsOf(iid)[idx + 1].state !== m.state, onclick: () => reorder(iid, m.mod_id, idx + 1), text: "↓" }),
        h("span", { class: "spacer" }),
        h("button", { class: "btn small", type: "button", text: "Nastavení", onclick: () => modSettings(iid, m) }),
        h("button", { class: "btn small danger", type: "button", text: "Odebrat", onclick: () => removeMod(iid, m) })));
    row.addEventListener("dragstart", (e) => { S.drag = m.mod_id; row.classList.add("dragging"); e.dataTransfer.effectAllowed = "move"; e.dataTransfer.setData("text/plain", String(m.mod_id)); });
    row.addEventListener("dragend", () => { S.drag = null; row.classList.remove("dragging"); document.querySelectorAll(".over-before,.over-after").forEach((x) => x.classList.remove("over-before", "over-after")); });
    row.addEventListener("dragover", (e) => {
      if (S.drag == null || S.drag === m.mod_id) return;
      e.preventDefault();
      const after = e.clientY > row.getBoundingClientRect().top + row.offsetHeight / 2;
      row.classList.toggle("over-after", after); row.classList.toggle("over-before", !after);
    });
    row.addEventListener("dragleave", () => row.classList.remove("over-before", "over-after"));
    row.addEventListener("drop", (e) => {
      e.preventDefault();
      if (S.drag == null || S.drag === m.mod_id) return;
      const after = row.classList.contains("over-after");
      const list = modsOf(iid), from = list.findIndex((x) => x.mod_id === S.drag);
      let to = list.findIndex((x) => x.mod_id === m.mod_id) + (after ? 1 : 0);
      if (from < to) to--;
      reorder(iid, S.drag, to);
    });
    return row;
  }

  async function changeState(iid, m, st) {
    if (m.state !== "disabled" && st === "disabled") { // i z pasivního: ASA ze světa smaže data módu
      const c = await choice("Vypnout mód?", WARN, [{ label: "Pasivní", cls: "primary" }, { label: "Pokračovat", cls: "danger" }, { label: "Zrušit" }]);
      if (c === null || c === 2) return;
      if (c === 0) st = "passive";
      if (st === m.state) return; // už je pasivní, není co měnit
    }
    await act(async () => {
      try { await api(`/instances/${iid}/mods/${m.mod_id}`, { method: "PUT", body: { state: st } }); }
      catch (e) { await loadMods(iid); renderLeft(); throw e; }
      m.state = st; S.data[iid].mods = grouped(modsOf(iid)); markChanged(iid); renderLeft(); renderRight(true);
    });
  }

  async function removeMod(iid, m) {
    // u vypnutého módu už ve světě nic nezbylo, varování se přeskočí
    const c = m.state === "disabled" ? 1 : await choice("Odebrat mód?", WARN, [{ label: "Pasivní", cls: "primary" }, { label: "Pokračovat", cls: "danger" }, { label: "Zrušit" }]);
    if (c === null || c === 2) return;
    if (c === 0) return m.state === "passive" ? toast("Mód už je Pasivní") : changeState(iid, m, "passive");
    const c2 = await choice("Smazat i nastavení módu?", `Nastavení módu ${modName(m)} v ini souborech serveru se dá smazat spolu s ním, nebo ponechat pro pozdější návrat.`,
      [{ label: "Smazat nastavení", cls: "danger" }, { label: "Ponechat nastavení", cls: "primary" }, { label: "Zrušit" }]);
    if (c2 === null || c2 === 2) return;
    await act(async () => {
      await api(`/instances/${iid}/mods/${m.mod_id}?delete_settings=${c2 === 0}`, { method: "DELETE" });
      S.data[iid].mods = modsOf(iid).filter((x) => x.mod_id !== m.mod_id); markChanged(iid); renderLeft(); renderRight(true); toast("Mód odebrán");
    });
  }

  async function reorder(iid, id, to) {
    const list = modsOf(iid).slice(), from = list.findIndex((x) => x.mod_id === id);
    if (from < 0 || to < 0 || to >= list.length || from === to) return;
    list.splice(to, 0, list.splice(from, 1)[0]);
    const prev = S.data[iid].mods, next = grouped(list);
    if (next.every((x, i) => x === prev[i])) return; // přes hranici stavu se pořadí nemění
    S.data[iid].mods = next; renderLeft();
    await act(async () => {
      try { await api(`/instances/${iid}/mods/order`, { method: "PUT", body: { mod_ids: list.map((x) => x.mod_id) } }); }
      catch (e) { S.data[iid].mods = prev; renderLeft(); throw e; }
      markChanged(iid);
    });
  }

  // --- nastavení módu (dialog) ---
  const SRC = { amp: "z AMP", server: "z aktuálního ini serveru", none: "nové" };
  function modSettings(iid, m) {
    const file = h("select", {}, h("option", { value: "gus" }, "GameUserSettings.ini"), h("option", { value: "game" }, "Game.ini"));
    const section = h("input", { placeholder: "např. StructuresPlus", "aria-label": "Název sekce" });
    const text = h("textarea", { rows: "14", spellcheck: "false", "aria-label": "Řádky sekce", placeholder: "Klíč=Hodnota" });
    const src = h("span", { class: "pill" });
    const desc = h("div", { class: "ms-desc desc", text: "Načítám popis…" });
    const load = (sec) => act(async () => {
      const q = `?file=${file.value}` + (sec ? `&section=${encodeURIComponent(sec)}` : "");
      const r = await api(`/instances/${iid}/modsettings/${m.mod_id}${q}`);
      section.value = r.section || sec || ""; text.value = r.lines.join("\n"); src.textContent = "Zdroj: " + (SRC[r.source] || r.source);
      src.className = "pill " + (r.source === "none" ? "warn" : "on");
    });
    const save = () => act(async () => {
      const lines = text.value.split("\n").map((l) => l.replace(/\r$/, ""));
      // prázdný název sekce převezme server z hlavičky [Název] na prvním řádku
      if (!section.value.trim() && !/^\[.*\]$/.test((lines.find((l) => l.trim()) || "").trim())) { toast("Zadej název sekce (nebo ji napiš na první řádek jako [Název])", "error"); return; }
      const r = await api(`/instances/${iid}/modsettings/${m.mod_id}?file=${file.value}`, { method: "PUT", body: { section: section.value, lines } });
      markChanged(iid); toast("Nastavení uloženo"); load(r.section || section.value);
    });
    const d = dialog((d) => d.append(h("h3", { text: "Nastavení módu: " + modName(m) }),
      h("div", { class: "ms-grid" },
        h("div", { class: "form" }, h("label", {}, "Soubor", file), h("label", {}, "Název sekce (bez hranatých závorek)", section),
          h("label", {}, "Řádky sekce", text), h("div", {}, src)),
        desc),
      h("div", { class: "btns" }, h("button", { class: "btn", type: "button", text: "Zavřít", onclick: () => d.close() }),
        h("button", { class: "btn primary", type: "button", text: "Uložit", onclick: save }))), "wide");
    file.addEventListener("change", () => { section.value = ""; load(""); });
    section.addEventListener("change", () => load(section.value.trim()));
    load("");
    act(async () => {
      const r = await api("/curseforge/mods/" + m.mod_id);
      desc.replaceChildren(h("h3", { text: r.name })); const b = h("div"); b.innerHTML = r.description_html || ""; desc.append(b);
    }).then(() => { if (desc.textContent === "Načítám popis…") desc.textContent = "Popis se nepodařilo načíst."; });
  }

  // ---------- pravý panel ----------
  function renderRight() { if (!rightEl) return; detailId == null ? renderBrowser() : renderDetail(detailId); }

  const serverSelect = () => h("select", { "aria-label": "Přidat na server", onchange: (e) => openServer(e.target.value) },
    S.instances.map((i) => h("option", { value: i.instance_id, ".selected": i.instance_id === S.open }, i.friendly_name)));

  async function addMod(id) {
    if (!S.open) { toast("Nejdřív vyber server", "error"); return false; }
    return act(async () => {
      await api(`/instances/${S.open}/mods`, { method: "POST", body: { mod_id: id } });
      markChanged(S.open); await loadMods(S.open); renderLeft(); renderRight(); toast("Mód přidán, je zapnutý"); return true;
    });
  }
  function addControl(id) {
    const on = S.open && onServer(S.open, id);
    return on ? h("span", { class: "pill on", text: "na serveru" })
      : h("button", { class: "btn primary small", type: "button", text: "Přidat", onclick: () => addMod(id) });
  }

  function renderBrowser() {
    const bs = S.bs;
    const q = h("input", { type: "search", placeholder: "Hledat módy…", value: bs.q, "aria-label": "Hledat módy", onkeydown: (e) => { if (e.key === "Enter") go(); } });
    const cat = h("select", { "aria-label": "Kategorie" }, h("option", { value: "" }, "Všechny kategorie"), (S.cats || []).map((c) => h("option", { value: c.id, ".selected": String(c.id) === String(bs.cat) }, c.name)));
    const sort = h("select", { "aria-label": "Řazení" }, [["popularity", "Nejoblíbenější"], ["updated", "Nedávno aktualizované"], ["newest", "Nejnovější"]].map(([v, t]) => h("option", { value: v, ".selected": bs.sort === v }, t)));
    const go = () => { bs.q = q.value.trim(); bs.cat = cat.value; bs.sort = sort.value; bs.page = 0; search(); };
    cat.addEventListener("change", go); sort.addEventListener("change", go);
    const manual = h("input", { type: "number", min: "1", placeholder: "ID módu", "aria-label": "ID módu z CurseForge", style: "width:130px" });
    const body = h("div", { class: "bd" },
      h("div", { class: "toolbar" }, q, cat, sort, h("button", { class: "btn primary", type: "button", text: "Hledat", onclick: go })),
      h("div", { class: "toolbar", style: "margin-top:10px" }, h("span", { class: "muted", text: "Přidat na server:" }), serverSelect(), h("span", { class: "spacer" }),
        manual, h("button", { class: "btn", type: "button", text: "Přidat podle ID", onclick: () => { const id = Number(manual.value); if (!Number.isInteger(id) || id <= 0) { toast("Zadej platné číslo ID", "error"); return; } addMod(id).then((ok) => { if (ok) manual.value = ""; }); } })),
      bs.results == null ? h("div", { class: "empty", text: "Načítám…" }) : bs.results.length ? h("div", { class: "grid" }, bs.results.map(card)) : h("div", { class: "empty", text: "Nic jsme nenašli. Zkus jiné hledání." }),
      pager());
    rightEl.replaceChildren(h("div", { class: "hd" }, h("h2", { text: "Módy z CurseForge" })), body);
  }
  function pager() {
    const pages = Math.max(1, Math.ceil(S.bs.total / PAGE));
    if (S.bs.results == null || pages <= 1) return null;
    const to = (p) => { S.bs.page = p; search(); };
    return h("div", { class: "pager" }, h("button", { class: "btn small", type: "button", disabled: S.bs.page === 0, text: "Předchozí", onclick: () => to(S.bs.page - 1) }),
      h("span", { class: "muted", text: `Strana ${S.bs.page + 1} z ${pages}` }),
      h("button", { class: "btn small", type: "button", disabled: S.bs.page + 1 >= pages, text: "Další", onclick: () => to(S.bs.page + 1) }));
  }
  function card(m) {
    return h("article", { class: "card" },
      h("div", { class: "top" }, logo(m.logo_url, m.name), h("div", {}, h("h3", {}, h("a", { href: "#/mods/" + m.id, text: m.name })), h("div", { class: "muted", text: (m.authors || []).join(", ") }))),
      h("div", { class: "sum", text: m.summary }),
      h("div", { class: "meta" }, h("span", { text: fmtNum(m.download_count) + " stažení" }), h("span", { text: "aktualizováno " + fmtDate(m.date_modified) })),
      h("div", {}, addControl(m.id)));
  }
  let searchSeq = 0;
  async function search() {
    const bs = S.bs, seq = ++searchSeq;
    bs.results = null; if (detailId == null) renderRight();
    const qs = new URLSearchParams({ q: bs.q, sort: bs.sort, page: bs.page }); if (bs.cat) qs.set("category", bs.cat);
    try {
      const r = await api("/curseforge/search?" + qs);
      if (seq !== searchSeq) return;
      bs.results = r.mods; bs.total = r.total;
    } catch (e) { if (seq === searchSeq) { bs.results = []; bs.total = 0; if (e.message) toast(e.message, "error"); } }
    if (detailId == null) renderRight();
  }

  // ---------- detail módu ----------
  const detailCache = {};
  async function renderDetail(id) {
    rightEl.replaceChildren(h("div", { class: "bd" }, h("a", { class: "back", href: "#/mods", text: "← Zpět na hledání" }), h("div", { class: "empty", text: "Načítám…" })));
    let m = detailCache[id];
    if (!m) { try { m = detailCache[id] = await api("/curseforge/mods/" + id); } catch (e) { if (e.message) toast(e.message, "error"); if (detailId === id) rightEl.querySelector(".empty").textContent = "Mód se nepodařilo načíst."; return; } }
    if (detailId !== id) return;
    const shots = (m.screenshots || []).map(safeImg).filter(Boolean);
    const big = h("img", { class: "big", alt: "Náhled snímku", src: shots[0] || null });
    const thumbs = shots.map((u, i) => h("img", { src: u, alt: "Snímek " + (i + 1), class: i === 0 ? "sel" : "", tabindex: "0", role: "button",
      onclick: (e) => { big.src = u; thumbs.forEach((t) => t.classList.toggle("sel", t === e.target)); } }));
    thumbs.forEach((t) => t.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); t.click(); } }));
    const desc = h("div", { class: "desc" }); desc.innerHTML = m.description_html || "";
    const link = typeof m.website_url === "string" && m.website_url.startsWith("https://") ? h("a", { href: m.website_url, target: "_blank", rel: "noopener noreferrer", text: "Otevřít na CurseForge" }) : null;
    const here = S.open && onServer(S.open, id);
    rightEl.replaceChildren(h("div", { class: "bd" },
      h("a", { class: "back", href: "#/mods", text: "← Zpět na hledání" }),
      h("div", { class: "detail-hd" }, logo(m.logo_url, m.name), h("div", { style: "flex:1" }, h("h2", { text: m.name }),
        h("div", { class: "muted", text: (m.authors || []).join(", ") + " · " + fmtNum(m.download_count) + " stažení · aktualizováno " + fmtDate(m.date_modified) }), link && h("div", {}, link))),
      h("div", { class: "toolbar", style: "margin-top:12px" }, h("span", { class: "muted", text: "Server:" }), serverSelect(),
        here ? h("span", { class: "pill on", text: "na serveru" }) : h("button", { class: "btn primary", type: "button", text: "Přidat", onclick: () => addMod(id) })),
      shots.length ? h("div", { class: "gallery" }, big, shots.length > 1 ? h("div", { class: "thumbs" }, thumbs) : null) : null,
      h("p", { class: "muted", text: m.summary }), desc,
      m.files && m.files.length ? h("div", {}, h("h3", { text: "Poslední soubory" }), h("ul", { class: "files" }, m.files.slice(0, 5).map((f) => h("li", { text: f.display_name + " (" + fmtDate(f.file_date) + ")" })))) : null));
  }

  // ---------- start ----------
  window.addEventListener("hashchange", route);
  document.addEventListener("DOMContentLoaded", route);
})();
