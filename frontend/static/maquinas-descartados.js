// LPQ_VISION maquinas-descartados.js: «Descartados por el chequeo», a section of the machine room (Section 3.22;
// owner, 6 to 10 Nov 2026; the brief's texts 29 to 32). maquinas.js mounts it and lends it the room's own road
// (room.api: a 403 sends the page back to the door), its words for an error (room.say), whether the room's view
// is still the one on screen (room.alive) and where a timer is registered so it stops with the view (room.keep).
// The room's restaurant selector lives here («Estás editando:», the mostrador's pattern): the global view, or one
// restaurant with its own switch ("propio de <sitio>" / "heredado del global", «Volver al global»).
// The switch's three changes go through the room's double confirm. «Borrar» and «Borrar todas» act at once, with no
// confirm (owner, 6 Nov: they were already discarded). The photos open big inside the page, never in a new tab.
// The section reads itself again every REFRESH_MS while the tab is visible; the hours being typed are kept.

import { el, poll, qs, toast } from "/static/app.js";
import { busy, card, confirmDialog, helps, photoViewer, sourceBadge } from "/static/admin-kit.js";

const REFRESH_MS = 30000;
const PATH = "/api/admin/machine/descartados";

const STYLE = `
.dx-bar { display: flex; flex-wrap: wrap; align-items: center; gap: 10px; margin-bottom: 12px; }
.dx-bar label, label.dx-label { margin: 0; }
.dx-bar select { width: auto; min-width: 240px; }
.dx-state { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; margin: 0 0 8px; }
.dx-on { font-weight: 700; color: var(--ok); }
.dx-off { font-weight: 700; color: var(--muted); }
.dx-hours { width: 84px !important; min-width: 0 !important; }
.dx-scroll { overflow-x: auto; margin: 12px 0; }
.dx-scroll table { min-width: 520px; font-variant-numeric: tabular-nums; }
.dx-top { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 8px; }
.dx-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(200px, 1fr)); gap: 10px; margin-top: 10px; }
.dx-photo { border: 1px solid var(--line); border-radius: 8px; padding: 8px; display: grid; gap: 6px; font-size: 13px; align-content: start; }
.dx-photo button.dx-zoom { padding: 0; min-height: 0; border: 0; background: none; cursor: zoom-in; }
.dx-photo img { width: 100%; height: 120px; object-fit: cover; border-radius: 6px; background: #ddd; display: block; }
`;

function megas(bytes) {
  const mb = bytes / (1024 * 1024);
  return String(mb < 10 ? Number(mb.toFixed(1)) : Math.round(mb)) + " MB";
}

export function descartadosSection(room) {
  if (!document.getElementById("dx-style")) document.head.append(el("style", { id: "dx-style", text: STYLE }));
  let site = null;   // null = the global view
  let listed = 0;   // how many photos the box asks for (0 = the server's first page)
  let data = null;
  let painted = "";   // the box as last drawn: an identical read does not redraw the photos

  const select = el("select", { id: "dx-site" });
  const state = el("div", { class: "dx-state" });
  const hours = el("input", { class: "dx-hours", id: "dx-hours", type: "number", inputmode: "numeric", step: "1" });
  const prender = el("button", { class: "primary", type: "button", text: "Prender", disabled: true });
  const apagar = el("button", { type: "button", text: "Apagar ahora", disabled: true });
  const volver = el("button", { class: "hidden", type: "button", text: "Volver al global" });
  const error = el("div", { class: "kit-error" });
  const helpBox = el("div", {});
  const counter = el("div", {});
  const box = el("div", {});

  async function load() {
    let fresh;
    try {
      fresh = await room.api(PATH + qs({ site: site, fotos: listed || null }));
    } catch (err) {
      if (!err.closed && room.alive()) error.textContent = room.say(err);
      return;
    }
    if (!room.alive()) return;
    data = fresh;
    paint();
  }

  function paint() {
    const sw = data.interruptor;
    if (select.options.length !== data.sitios.length + 1) {
      select.replaceChildren(el("option", { value: "", text: "Global (todos los sitios)" }),
        ...data.sitios.map((name) => el("option", { value: name, text: name })));
    }
    select.value = site || "";
    state.replaceChildren(
      el("span", { class: sw.prendido ? "dx-on" : "dx-off", text: sw.texto }),
      sourceBadge({ per_site: true, overrides: sw.propios, source: sw.origen }, site));
    if (!hours.min) {
      hours.min = String(sw.horas.min);
      hours.max = String(sw.horas.max);
      hours.placeholder = String(sw.horas.default);
      hours.value = String(sw.horas.default);
    }
    paintButtons();
    if (!helpBox.firstChild) helpBox.append(helps(data.ayudas));
    paintCounter();
    paintBox();
  }

  // Which buttons can be pressed follows the switch as last read (busy() hands a button back enabled).
  function paintButtons() {
    const sw = data.interruptor;
    prender.disabled = sw.prendido;
    apagar.disabled = !sw.prendido;
    volver.classList.toggle("hidden", !(site && sw.origen === "propio"));
  }

  function paintCounter() {
    const rows = data.contador.filas;
    if (!rows.length) {
      counter.replaceChildren(el("p", { class: "muted", text: "Sin platos en los últimos " + data.contador.dias + " días." }));
      return;
    }
    const heads = ["Día", "Platos vistos", "Desaparecieron", "%", "Dudosas que llegaron", "Vencieron sin revisar"];
    counter.replaceChildren(el("div", { class: "dx-scroll" }, el("table", {},
      el("thead", {}, el("tr", {}, heads.map((text) => el("th", { text: text })))),
      el("tbody", {}, rows.map((r) => el("tr", {},
        [r.dia, r.vistos, r.desaparecieron, r.pct === null ? "" : r.pct, r.dudosas, r.vencieron]
          .map((value) => el("td", { text: String(value) }))))))));
  }

  function paintBox() {
    const caja = data.caja;
    const now = JSON.stringify(caja);
    if (now === painted) return;
    painted = now;
    if (!caja) {
      box.replaceChildren();
      return;
    }
    const all = el("button", { class: "bad", type: "button", text: "Borrar todas" });
    all.addEventListener("click", () => busy(all, () => remove({ hasta: caja.ultima, site: site })));
    const photos = caja.lista.map((p) => ({
      src: p.foto, caption: [p.cuando, p.sitio, p.camara].filter(Boolean).join(" · ") + " · " + p.respuesta[0],
    }));
    const cards = caja.lista.map((p, i) => {
      const zoom = el("button", { class: "dx-zoom", type: "button", "aria-label": "Ver la foto de " + p.cuando },
        el("img", { src: p.foto, loading: "lazy", alt: "" }));
      zoom.addEventListener("click", () => photoViewer(photos, i));
      const del = el("button", { type: "button", text: "Borrar" });
      del.addEventListener("click", () => busy(del, () => remove({ id: p.id })));
      return el("div", { class: "dx-photo" }, zoom,
        el("div", { class: "muted", text: [p.cuando, p.sitio, p.camara].filter(Boolean).join(" · ") }),
        el("div", {}, el("strong", { text: p.respuesta[0] })),
        p.respuesta.slice(1).map((line) => el("div", { class: "muted", text: line })),
        el("div", {}, del));
    });
    const more = el("button", { type: "button", text: "Ver más" });
    more.addEventListener("click", () => busy(more, async () => {
      listed = caja.lista.length + caja.pagina;
      await load();
    }));
    box.replaceChildren(el("div", {},   // el() skips what is absent; replaceChildren() would write it as text
      el("div", { class: "dx-top" },
        el("div", {},
          el("strong", { text: "Fotos guardadas: " + caja.fotos + " (" + megas(caja.bytes) + " de 1 GB)" }),
          caja.se_borran ? el("span", { class: "muted", text: " Se borran solas el " + caja.se_borran + "." }) : null),
        caja.fotos ? all : null),
      el("div", { class: "dx-grid" }, cards),
      caja.fotos > caja.lista.length ? el("div", { class: "kit-edit", style: "margin-top: 10px;" }, more) : null));
  }

  async function remove(json) {
    error.textContent = "";
    try {
      const done = await room.api(PATH + "/borrar", { method: "POST", json: json });
      if (!room.alive()) return;
      toast(done.borradas === 1 ? "1 foto borrada" : done.borradas + " fotos borradas", "ok");
      await load();
    } catch (err) {
      if (!err.closed && room.alive()) error.textContent = room.say(err);
    }
  }

  function change(button, cambio, said) {
    button.addEventListener("click", () => busy(button, async () => {
      error.textContent = "";
      try {
        const json = { cambio: cambio, site: site };
        if (cambio === "prender") json.horas = Number(hours.value) || data.interruptor.horas.default;
        const first = await room.api(PATH + "/switch", { method: "POST", json: json });
        if (!room.alive()) return;
        if (first.pending_id) {
          if (!(await confirmDialog(first)) || !room.alive()) return;
          await room.api("/api/admin/confirm", { method: "POST", json: { pending_id: first.pending_id } });
          if (!room.alive()) return;
          toast(said, "ok");
        } else {
          toast("ya estaba así: nada cambió", "ok");
        }
        await load();
      } catch (err) {
        if (!err.closed && room.alive()) error.textContent = room.say(err);
      }
    }).finally(paintButtons));
  }

  change(prender, "prender", "«Descartados por el chequeo» prendido");
  change(apagar, "apagar", "«Descartados por el chequeo» apagado");
  change(volver, "heredar", "vuelve a seguir al global");
  select.addEventListener("change", () => {
    site = select.value || null;
    listed = 0;
    error.textContent = "";
    load();
  });
  room.keep(poll(load, REFRESH_MS));

  return el("div", {},
    el("div", { class: "dx-bar" }, el("label", { for: "dx-site", text: "Estás editando:" }), select),
    card("Descartados por el chequeo",
      state,
      el("div", { class: "kit-edit" }, el("label", { class: "dx-label", for: "dx-hours", text: "Horas:" }), hours, prender, apagar, volver),
      error,
      helpBox,
      counter,
      box));
}
