"use strict";
/* Editor overrides Game.ini (#/overrides). Registruje se do routeru z app.js.
   Bezpečnost: všechny texty přes h() / textContent, žádné innerHTML. */
(() => {
  const { h, api, act, toast, choice, state: S } = window.Companion;
  const TABS = [["stacks", "Velikost stacků"], ["crafting", "Ceny craftingu"], ["npc", "Náhrady tvorů"],
    ["base", "Základní statistiky hráče"], ["level", "Statistiky za level"]];
  const STATS = ["Zdraví", "Výdrž", "Torpor", "Kyslík", "Jídlo", "Voda", "Teplota", "Váha", "Útok", "Rychlost", "Odolnost", "Crafting"];
  const BASE = "PlayerBaseStatMultipliers";
  const LEVEL = [["PerLevelStatsMultiplier_Player", "Hráč"], ["PerLevelStatsMultiplier_DinoWild", "Divoký"],
    ["PerLevelStatsMultiplier_DinoTamed", "Ochočený"], ["PerLevelStatsMultiplier_DinoTamed_Add", "Ochočený přídavek"],
    ["PerLevelStatsMultiplier_DinoTamed_Affinity", "Afinita"]];
  const CLS = /^[A-Za-z0-9_./-]+$/, NUM = /^[0-9]+(\.[0-9]+)?([eE][-+]?[0-9]+)?$/;
  const CLS_ERR = "Class name smí obsahovat jen písmena a číslice bez diakritiky a znaky _ . / - (bez mezer).";
  const NONE = "žádný (vypnout spawn)";

  let tab = "stacks", m = null, snap = "", status = "", unparsedOpen = false, defaults = {}, loadSeq = 0, saving = false;
  let main, body, saveBtn, dirtyPill, selCraft = 0;

  // ---------- data itemů a tvorů (cache podle class name) ----------
  const cache = { items: {}, creatures: {} };
  const remember = (kind, rows) => rows.forEach((r) => { cache[kind][r.class_name] = r; });
  async function lookup(kind, cls) {
    if (cls in cache[kind]) return cache[kind][cls];
    let found = null;
    try { found = (await api(`/gamedata/${kind}?q=${encodeURIComponent(cls)}`)).find((r) => r.class_name === cls) || null; } catch { /* jen doplněk */ }
    return (cache[kind][cls] = found);
  }
  // název z wiki + class name; název se doplní, až dorazí
  function nameOf(kind, cls) {
    const nm = h("strong", { text: cls ? cls : NONE });
    if (cls) lookup(kind, cls).then((r) => { if (r) nm.textContent = r.name; });
    return h("div", { class: "ov-name" }, nm, cls ? h("small", { text: cls }) : null);
  }
  function defaultStack(cls) {
    const el = h("span", { text: "…" });
    lookup("items", cls).then((r) => { el.textContent = r && r.stack_size != null ? String(r.stack_size) : "?"; });
    return el;
  }

  // ---------- našeptávač ----------
  function suggest(kind, placeholder, onEnter) {
    const input = h("input", { type: "text", placeholder, autocomplete: "off", spellcheck: "false", role: "combobox",
      "aria-autocomplete": "list", "aria-expanded": "false", "aria-label": placeholder });
    const list = h("ul", { class: "ac-list", role: "listbox", hidden: true });
    let rows = [], sel = -1, timer = 0, seq = 0;
    const close = () => { list.hidden = true; input.setAttribute("aria-expanded", "false"); sel = -1; };
    const mark = () => [...list.children].forEach((li, i) => { li.classList.toggle("sel", i === sel); li.setAttribute("aria-selected", String(i === sel)); });
    const pick = (r) => { input.value = r.class_name; close(); };
    const show = () => {
      list.replaceChildren(...rows.map((r) => h("li", { role: "option", onmousedown: (e) => { e.preventDefault(); pick(r); } },
        h("span", { text: r.name }), h("small", { text: r.class_name }))));
      list.hidden = !rows.length; input.setAttribute("aria-expanded", String(rows.length > 0)); sel = -1;
    };
    input.addEventListener("input", () => {
      clearTimeout(timer);
      const q = input.value.trim();
      if (!q) { rows = []; close(); return; }
      timer = setTimeout(async () => {
        const my = ++seq;
        try { const r = await api(`/gamedata/${kind}?q=${encodeURIComponent(q)}`); if (my !== seq) return; remember(kind, r); rows = r; show(); } catch { /* bez našeptávání */ }
      }, 250);
    });
    input.addEventListener("keydown", (e) => {
      if (e.key === "ArrowDown" || e.key === "ArrowUp") {
        if (!rows.length) return;
        e.preventDefault(); if (list.hidden) { list.hidden = false; input.setAttribute("aria-expanded", "true"); }
        sel = (sel + (e.key === "ArrowDown" ? 1 : -1) + rows.length) % rows.length; mark(); list.children[sel].scrollIntoView({ block: "nearest" });
      } else if (e.key === "Enter") {
        e.preventDefault();
        if (!list.hidden && sel >= 0) pick(rows[sel]); else if (onEnter) onEnter();
      } else if (e.key === "Escape" && !list.hidden) { e.preventDefault(); e.stopPropagation(); close(); }
    });
    input.addEventListener("blur", () => setTimeout(close, 120));
    return { el: h("div", { class: "ac" }, input, list), input };
  }
  const badCls = (v) => (CLS.test(v) ? null : CLS_ERR);

  // ---------- model, změny ----------
  const clean = () => JSON.stringify(m);
  const isDirty = () => !!m && clean() !== snap;
  function touch() {
    const d = isDirty();
    if (saveBtn) saveBtn.disabled = !d || saving;
    if (dirtyPill) dirtyPill.hidden = !d;
    window.Companion.leaveGuard = d ? leave : null;
  }
  async function leave() {
    return (await choice("Neuložené změny", "Máš neuložené změny. Opravdu chceš odejít a zahodit je?", [{ label: "Zůstat", cls: "primary" }, { label: "Odejít bez uložení", cls: "danger" }])) === 1;
  }
  const onUnload = (e) => { if (isDirty()) { e.preventDefault(); e.returnValue = ""; } };

  async function load(iid) {
    const my = ++loadSeq; // po rychlém přepnutí serveru vyhrává poslední požadavek
    status = "Načítám…"; m = null; render();
    try {
      const r = await api(`/instances/${iid}/overrides`);
      if (my !== loadSeq) return;
      m = { iid, stacks: r.stacks, crafting: r.crafting, npc: r.npc, stats: r.stats || {}, unparsed: r.unparsed || [] };
      defaults = r.stat_defaults || {};
      snap = clean(); status = ""; selCraft = 0;
    } catch (e) { if (my !== loadSeq) return; status = e.message || "Nepodařilo se načíst overrides."; }
    render(); touch();
  }

  function validate() {
    for (const s of m.stacks) if (!Number.isInteger(s.max_quantity) || s.max_quantity < 0) return `Max. stack u ${s.item_class} musí být celé číslo 0 nebo větší.`;
    for (const c of m.crafting) for (const r of c.resources) if (!Number.isFinite(r.amount) || r.amount < 0) return `Počet suroviny ${r.resource_class} v receptu ${c.item_class} musí být číslo 0 nebo větší.`;
    for (const [f, v] of Object.entries(m.stats)) {
      const [, p, i] = f.match(/^(.*)\[(\d+)\]$/), col = p === BASE ? "základní statistiky" : LEVEL.find(([k]) => k === p)[1];
      if (!NUM.test(v)) return `Statistika ${STATS[i]} (${col}) musí být číslo 0 nebo větší (tečka jako desetinný oddělovač).`;
      if (p !== BASE && Number(v) === 0) return `Statistika ${STATS[i]} (${col}): hra bere 0 jako 1.0, pro téměř nulový růst použij např. 0.01.`;
    }
    for (const c of [...m.stacks.map((x) => x.item_class), ...m.crafting.map((x) => x.item_class), ...m.crafting.flatMap((x) => x.resources.map((r) => r.resource_class)),
      ...m.npc.flatMap((x) => [x.from_class, x.to_class].filter(Boolean))]) if (!CLS.test(c)) return `${c}: ${CLS_ERR}`;
    return null;
  }
  function save() {
    const err = validate();
    if (err) { toast(err, "error"); return; }
    saving = true; touch();
    return act(async () => {
      const iid = m.iid, { stacks, crafting, npc, stats, unparsed } = m;
      await api(`/instances/${iid}/overrides`, { method: "PUT", body: { stacks, crafting, npc, stats, unparsed } });
      window.Companion.markChanged(iid); toast("Uloženo");
      if (S.open === iid) await load(iid); // mezitím přepnutý server se nepřekresluje daty tohoto
    }).finally(() => { saving = false; touch(); });
  }

  // ---------- pomocné prvky ----------
  const del = (fn, label) => h("button", { class: "btn small danger", type: "button", text: "Smazat", "aria-label": label || "Smazat", onclick: () => { fn(); touch(); } });
  const num = (value, set, props) => {
    const i = h("input", { type: "number", min: "0", value: String(value), ...props, oninput: () => { set(i.value === "" ? NaN : Number(i.value)); i.setAttribute("aria-invalid", String(i.value === "" || Number(i.value) < 0)); touch(); } });
    return i;
  };
  const table = (head, rows, empty) => rows.length
    ? h("div", { class: "ov-scroll" }, h("table", { class: "ov-table" }, h("thead", {}, h("tr", {}, head.map((t) => h("th", { text: t })))), h("tbody", {}, rows)))
    : h("div", { class: "empty", text: empty });
  function addBar(kind, placeholder, onAdd, extra) {
    const ac = suggest(kind, placeholder, go);
    function go() {
      const v = ac.input.value.trim();
      if (!v) { toast("Zadej název nebo class name.", "error"); return; }
      const e = badCls(v);
      if (e) { toast(e, "error"); ac.input.setAttribute("aria-invalid", "true"); return; }
      ac.input.setAttribute("aria-invalid", "false");
      if (onAdd(v) !== false) { ac.input.value = ""; touch(); }
    }
    return h("div", { class: "ov-add" }, ac.el, extra, h("button", { class: "btn primary", type: "button", text: "Přidat", onclick: go }));
  }
  const hint = (t) => h("p", { class: "muted ov-hint", text: t });

  // ---------- záložky ----------
  function tabStacks() {
    const rows = m.stacks.map((s, i) => h("tr", {},
      h("td", {}, nameOf("items", s.item_class)), h("td", { class: "c" }, defaultStack(s.item_class)),
      h("td", {}, num(s.max_quantity, (v) => { s.max_quantity = v; }, { step: "1", "aria-label": "Max. stack " + s.item_class })),
      h("td", { class: "c" }, h("input", { type: "checkbox", ".checked": s.ignore_multiplier, "aria-label": "Ignorovat násobič " + s.item_class, onchange: (e) => { s.ignore_multiplier = e.target.checked; touch(); } })),
      h("td", { class: "r" }, del(() => { m.stacks.splice(i, 1); renderBody(); }, "Smazat " + s.item_class))));
    const add = addBar("items", "Hledat item (např. Metal Ingot) nebo zadat class name", (cls) => {
      if (m.stacks.some((s) => s.item_class === cls)) { toast("Tento item už v seznamu je.", "error"); return false; }
      const def = cache.items[cls] && cache.items[cls].stack_size;
      m.stacks.push({ item_class: cls, max_quantity: def || 100, ignore_multiplier: false }); renderBody();
    });
    return [hint("Maximální počet kusů itemu v jednom stacku. „Ignorovat násobič“ vynechá globální násobič stacků serveru."), add,
      table(["Item", "Výchozí stack", "Max. stack", "Ignorovat násobič", ""], rows, "Zatím žádné vlastní velikosti stacků.")];
  }

  function tabCrafting() {
    if (selCraft >= m.crafting.length) selCraft = Math.max(0, m.crafting.length - 1);
    const list = h("ul", { class: "ov-list" }, m.crafting.map((c, i) => h("li", { class: i === selCraft ? "sel" : "" },
      h("button", { type: "button", class: "pick", "aria-pressed": String(i === selCraft), onclick: () => { selCraft = i; renderBody(); } }, nameOf("items", c.item_class)),
      del(() => { m.crafting.splice(i, 1); renderBody(); }, "Smazat recept " + c.item_class))));
    const add = addBar("items", "Přidat item (název nebo class name)", (cls) => {
      if (m.crafting.some((c) => c.item_class === cls)) { toast("Tento item už v seznamu je.", "error"); return false; }
      m.crafting.push({ item_class: cls, resources: [] }); selCraft = m.crafting.length - 1; renderBody();
    });
    const c = m.crafting[selCraft];
    let right;
    if (!c) right = h("div", { class: "empty", text: "Přidej item vlevo a nastav, z čeho se vyrábí." });
    else {
      const rows = c.resources.map((r, i) => h("tr", {}, h("td", {}, nameOf("items", r.resource_class)),
        h("td", {}, num(r.amount, (v) => { r.amount = v; }, { step: "any", "aria-label": "Počet " + r.resource_class })),
        h("td", { class: "c" }, h("input", { type: "checkbox", ".checked": r.exact_type, "aria-label": "Přesně tento typ " + r.resource_class, onchange: (e) => { r.exact_type = e.target.checked; touch(); } })),
        h("td", { class: "r" }, del(() => { c.resources.splice(i, 1); renderBody(); }, "Smazat surovinu " + r.resource_class))));
      right = h("div", {}, h("div", { class: "ov-for" }, h("h3", { text: "Suroviny pro:" }), nameOf("items", c.item_class)),
        addBar("items", "Přidat surovinu (název nebo class name)", (cls) => {
          if (c.resources.some((r) => r.resource_class === cls)) { toast("Tato surovina už v receptu je.", "error"); return false; }
          c.resources.push({ resource_class: cls, amount: 1, exact_type: false }); renderBody();
        }),
        table(["Surovina", "Počet", "Přesně tento typ", ""], rows, "Recept nemá žádné suroviny, item půjde vyrobit zdarma."));
    }
    return [hint("Přepíše, z čeho a v jakém množství se item vyrábí. „Přesně tento typ“ nedovolí nahradit surovinu podobnou."),
      h("div", { class: "ov-split" }, h("div", {}, add, list.children.length ? list : h("div", { class: "empty", text: "Zatím žádné recepty." })), right)];
  }

  function tabNpc() {
    const rows = m.npc.map((n, i) => h("tr", {}, h("td", {}, nameOf("creatures", n.from_class)), h("td", { class: "arrow", "aria-hidden": "true", text: "→" }),
      h("td", {}, nameOf("creatures", n.to_class)), h("td", { class: "r" }, del(() => { m.npc.splice(i, 1); renderBody(); }, "Smazat náhradu " + n.from_class))));
    const none = h("input", { type: "checkbox", id: "npc-none" });
    const to = suggest("creatures", "Nahradit tímto tvorem (název nebo class name)", () => go());
    const from = suggest("creatures", "Tvor, který se má nahradit", () => go());
    function go() {
      const f = from.input.value.trim(), t = none.checked ? "" : to.input.value.trim();
      if (!f || (!none.checked && !t)) { toast("Vyplň obě pole, nebo zaškrtni „" + NONE + "“.", "error"); return; }
      const e = badCls(f) || (t && badCls(t));
      if (e) { toast(e, "error"); return; }
      if (m.npc.some((n) => n.from_class === f)) { toast("Pro tohoto tvora už náhrada existuje.", "error"); return; }
      m.npc.push({ from_class: f, to_class: t }); from.input.value = ""; to.input.value = ""; none.checked = false; to.input.disabled = false; renderBody(); touch();
    }
    none.addEventListener("change", () => { to.input.disabled = none.checked; });
    return [hint("Místo prvního tvora se na mapě objeví druhý. Zaškrtni „" + NONE + "“, pokud se má tvor přestat objevovat."),
      h("div", { class: "ov-add" }, from.el, h("span", { class: "arrow", "aria-hidden": "true", text: "→" }), to.el,
        h("label", { class: "chk" }, none, NONE), h("button", { class: "btn primary", type: "button", text: "Přidat", onclick: go })),
      table(["Původní tvor", "", "Nahradit", ""], rows, "Zatím žádné náhrady.")];
  }

  function statInput(field) {
    const def = defaults[field] ?? "1", perLevel = !field.startsWith(BASE);
    const i = h("input", { type: "text", inputmode: "decimal", placeholder: def, title: "Výchozí: " + def, value: m.stats[field] || "", "aria-label": `${field} (výchozí ${def})`, oninput: () => {
      const v = i.value.trim();
      if (v) m.stats[field] = v; else delete m.stats[field];
      i.setAttribute("aria-invalid", String(!!v && (!NUM.test(v) || (perLevel && Number(v) === 0)))); touch(); } });
    return i;
  }
  const statTable = (cols, note) => [hint(note), h("div", { class: "ov-scroll" }, h("table", { class: "ov-table stats" },
    h("thead", {}, h("tr", {}, h("th", { text: "Statistika" }), cols.map(([, t]) => h("th", { text: t })))),
    h("tbody", {}, STATS.map((n, i) => h("tr", {}, h("td", { text: n }), cols.map(([p]) => h("td", {}, statInput(`${p}[${i}]`))))))))];
  const tabBase = () => statTable([[BASE, "Násobič"]], "Násobič základní hodnoty statistiky nových hráčů. Prázdné políčko = výchozí hodnota hry (šedé číslo v políčku, většinou 1). Hodnota je číslo 0 nebo větší.");
  const tabLevel = () => statTable(LEVEL, "Násobiče bonusu za každý přidaný level. Prázdné políčko = výchozí hodnota hry (šedé číslo v políčku; ochočení tvorové mají u zdraví a útoku nižší výchozí hodnoty). Hodnota je číslo větší než 0, 0 hra bere jako 1.0 – pro téměř nulový růst použij např. 0.01.");
  const TAB_FN = { stacks: tabStacks, crafting: tabCrafting, npc: tabNpc, base: tabBase, level: tabLevel };

  // ---------- vykreslení ----------
  function renderBody() {
    if (!body) return;
    if (!m) { body.replaceChildren(h("div", { class: "empty", text: status })); return; }
    body.replaceChildren(...TAB_FN[tab]());
    touch();
  }
  function render() {
    const iid = S.open;
    const sel = h("select", { "aria-label": "Server", onchange: async (e) => {
      if (isDirty() && !(await leave())) { e.target.value = S.open; return; }
      S.open = e.target.value; load(S.open);
    } }, S.instances.map((i) => h("option", { value: i.instance_id, ".selected": i.instance_id === iid }, i.friendly_name)));
    const tabs = h("div", { class: "ov-tabs", role: "tablist" }, TABS.map(([k, t]) => h("button", { type: "button", role: "tab", class: "ov-tab", "aria-selected": String(k === tab), text: t,
      onclick: () => { tab = k; render(); } })));
    saveBtn = h("button", { class: "btn primary", type: "button", text: "Uložit změny", disabled: true, onclick: save });
    dirtyPill = h("span", { class: "pill warn", hidden: true, text: "Neuložené změny" });
    body = h("div", { class: "ov-body", role: "tabpanel" });
    const un = m && m.unparsed.length ? h("details", { class: "ov-unparsed", open: unparsedOpen, ontoggle: (e) => { unparsedOpen = e.target.open; } },
      h("summary", { text: `Nerozpoznané řádky (${m.unparsed.length})` }), h("p", { class: "muted", text: "Upraveno ručně v AMP, aplikace je zachová." }),
      h("ul", {}, m.unparsed.map((l) => h("li", {}, h("code", { text: l }))))) : null;
    main.replaceChildren(h("section", { class: "panel ov" },
      h("div", { class: "hd" }, h("h2", { text: "Editor overrides" }), h("span", { class: "spacer" }), h("label", { class: "inline" }, "Server", sel)),
      h("div", { class: "bd" }, tabs, body, un),
      h("div", { class: "ov-foot" }, saveBtn, dirtyPill, h("span", { class: "spacer" }),
        h("small", { class: "muted", text: "Data itemů a tvorů: ark.wiki.gg (CC BY-SA)" }))));
    renderBody();
  }

  window.Companion.routes.overrides = async (el) => {
    main = el; m = null; snap = "";
    window.addEventListener("beforeunload", onUnload);
    S.cleanups.push(() => window.removeEventListener("beforeunload", onUnload));
    if (!S.open) { main.replaceChildren(h("div", { class: "empty", text: "V AMP nejsou žádné ARK instance." })); return; }
    await load(S.open);
  };
})();
