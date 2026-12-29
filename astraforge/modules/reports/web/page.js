// SPDX-License-Identifier: AGPL-3.0-only
// Dashboards. One chart for each measure, always with its definition and a table.
import {button, chosenTeam, confirmDialog, del, dialog, empty, field, get, h, head, iconButton, input, layout, may, on, post, put, recall, remember, scroll, select, table, toast} from "/js/ui.js";

const NS = "http://www.w3.org/2000/svg", W = 420, H = 150, LEFT = 38, BOTTOM = 22, TOP = 8;
function s(tag, props, ...children) { const node = document.createElementNS(NS, tag); for (const [k, v] of Object.entries(props)) node.setAttribute(k, v); node.append(...children); return node; }
const UNIT = {share: "%", average: " days"};
const text = (measure, value) => value === null ? "No data" : value.toLocaleString([], {maximumFractionDigits: 1}) + (UNIT[measure.kind] || "");
const short = at => new Date(at + "T00:00:00Z").toLocaleDateString([], {day: "numeric", month: "short", timeZone: "UTC"});
function ceiling(top) { if (top <= 4) return 4; const step = 10 ** Math.floor(Math.log10(top)); return [1, 2, 2.5, 4, 5, 10].map(n => n * step).find(n => n >= top && Number.isInteger(n / 4 * 2)) || 10 * step; }
/** Bars for things that add up, a line for a state or a rate. One colour, because there is one measure. */
function chart(measure, points) {
  const values = points.map(p => p.value).filter(v => v !== null);
  if (!values.length) return h("p", {class: "muted chart-none"}, "No data in this period.");
  const top = measure.kind === "share" ? 100 : ceiling(Math.max(...values)), slot = (W - LEFT) / points.length, x = i => LEFT + slot * (i + .5), y = v => TOP + (H - TOP - BOTTOM) * (1 - v / top);
  const svg = s("svg", {viewBox: `0 0 ${W} ${H}`, class: "chart", "aria-hidden": "true"});
  for (const part of [0, .5, 1]) { svg.append(s("line", {x1: LEFT, x2: W, y1: y(top * part), y2: y(top * part), class: part ? "chart-grid" : "chart-base"})); const label = s("text", {x: LEFT - 6, y: y(top * part) + 4, class: "chart-text", "text-anchor": "end"}); label.textContent = (top * part).toLocaleString([], {notation: "compact"}); svg.append(label); }
  const every = Math.ceil(points.length / 5);
  points.forEach((p, i) => { if (i % every === 0 && (i === 0 || W - x(i) > 24)) { const label = s("text", {x: i ? x(i) : LEFT, y: H - 5, class: "chart-text", "text-anchor": i ? "middle" : "start"}); label.textContent = short(p.at); svg.append(label); } });
  if (measure.kind === "flow") {
    const wide = Math.max(1, Math.min(24, slot - 2));
    points.forEach((p, i) => { if (!p.value) return; const a = x(i) - wide / 2, b = a + wide, t = y(p.value), r = Math.min(4, wide / 2, y(0) - t); svg.append(s("path", {class: "chart-bar", d: `M${a} ${y(0)}V${t + r}Q${a} ${t} ${a + r} ${t}H${b - r}Q${b} ${t} ${b} ${t + r}V${y(0)}Z`})); });
  } else {
    let d = "", pen = false;
    points.forEach((p, i) => { if (p.value === null) { pen = false; return; } const alone = !pen && (points[i + 1]?.value ?? null) === null; d += `${pen ? "L" : "M"}${x(i)} ${y(p.value)}`; pen = true; if (alone) svg.append(s("circle", {cx: x(i), cy: y(p.value), r: 4, class: "chart-dot"})); });
    svg.append(s("path", {class: "chart-line", d}));
    const end = points.findLastIndex(p => p.value !== null);
    svg.append(s("circle", {cx: x(end), cy: y(points[end].value), r: 4, class: "chart-dot"}));
  }
  const mark = s("line", {y1: TOP, y2: H - BOTTOM, class: "chart-cross", visibility: "hidden"}), spot = s("circle", {r: 5, class: "chart-dot", visibility: "hidden"}), tip = h("div", {class: "chart-tip", role: "status", hidden: true});
  svg.append(mark, spot);
  let now = -1;
  const show = i => {
    now = Math.max(0, Math.min(points.length - 1, i));
    const p = points[now];
    mark.setAttribute("x1", x(now)); mark.setAttribute("x2", x(now)); mark.setAttribute("visibility", "visible");
    if (p.value !== null) { spot.setAttribute("cx", x(now)); spot.setAttribute("cy", y(p.value)); }
    spot.setAttribute("visibility", p.value === null || measure.kind === "flow" ? "hidden" : "visible");
    tip.hidden = false;
    tip.replaceChildren(h("strong", {}, text(measure, p.value)), h("span", {}, `from ${short(p.at)}`));
    tip.style.setProperty("--at", `${x(now) / W * 100}%`);
    tip.classList.toggle("left", x(now) > W * .6);
  };
  const hide = () => { tip.hidden = true; mark.setAttribute("visibility", "hidden"); spot.setAttribute("visibility", "hidden"); };
  return h("div", {class: "chart-box", tabindex: "0", role: "group", "aria-label": `${measure.name}, ${points.length} values. Use the arrow keys to read them.`, onblur: hide, onpointerleave: hide,
    onpointermove: e => { const box = svg.getBoundingClientRect(); show(Math.floor(((e.clientX - box.left) / box.width * W - LEFT) / slot)); },
    onkeydown: e => { const step = {ArrowLeft: -1, ArrowRight: 1}[e.key]; if (step) { e.preventDefault(); show(now < 0 ? points.length - 1 : now + step); } }}, svg, tip);
}
const values = (measure, points) => table(["From", measure.name], points.map(p => h("tr", {}, h("td", {}, short(p.at)), h("td", {class: "num"}, text(measure, p.value)))));
async function compare(measure, query) {
  const {rows, hidden} = await get("/measures/split?" + new URLSearchParams({...query, measure: measure.id})), top = Math.max(1, ...rows.map(r => r.value || 0));
  dialog(`${measure.name} by team`, h("div", {class: "dialog-scroll", tabindex: "0"}, rows.length ? table(["Team", measure.name], rows.map(r => h("tr", {}, h("td", {}, r.team), h("td", {}, h("span", {class: "team-bar"}, h("span", {class: "team-fill", "aria-hidden": "true", vars: {"--part": (r.value || 0) / top}}), h("span", {class: "num"}, text(measure, r.value))))))) : h("p", {}, "No team to show."), hidden ? h("p", {class: "muted small"}, `${hidden} ${hidden === 1 ? "team is" : "teams are"} too small to be shown.`) : null), {wide: true});
}
function card(measure, found, query, teams) {
  const box = h("div", {}), draw = asTable => { box.replaceChildren(asTable ? h("div", {class: "chart-table", tabindex: "0", role: "region", "aria-label": `Values of ${measure.name}`}, values(measure, found.points)) : chart(measure, found.points)); };
  let asTable = false;
  draw(false);
  const change = h("button", {type: "button", class: "link-btn", "aria-pressed": "false", onclick: () => { asTable = !asTable; change.setAttribute("aria-pressed", String(asTable)); draw(asTable); }}, "Table");
  return h("section", {class: "measure", "aria-label": measure.name}, h("header", {}, h("h2", {}, measure.name), h("p", {class: "measure-total"}, text(measure, found.total), measure.kind === "stock" ? h("span", {class: "muted small"}, "at the end") : null)), box,
    h("footer", {}, change, teams > 1 ? button("Compare teams", () => compare(measure, query), {class: "link-btn"}) : null, h("details", {}, h("summary", {}, "What this counts"), h("p", {class: "muted small"}, measure.definition))));
}
function editor(info, board, again) {
  const name = input({value: board?.name || "", maxlength: 80}), chosen = board?.items || [], boxes = info.measures.map(m => [m, h("input", {type: "checkbox", checked: chosen.includes(m.id)})]);
  const share = select([["", "Only me"], ...info.teams.map(t => [t.id, t.name]), ...(may("app.manage") ? [["*", "Everyone"]] : [])], board?.team || "");
  dialog(board ? "Change dashboard" : "New dashboard", [field("Name", name), h("fieldset", {class: "check-list"}, h("legend", {}, "Measures"), boxes.map(([m, b]) => h("label", {class: "check-row"}, b, h("span", {}, m.name)))), field("Who sees this dashboard", share, "Others see their own numbers in it, never yours.")], {wide: true, submit: async () => {
    const data = {name: name.value, items: boxes.filter(([, b]) => b.checked).map(([m]) => m.id), share: share.value}, id = (await (board ? put("/dashboards/" + board.id, data) : post("/dashboards", data))).id;
    await again(id);
  }});
}
const day = back => new Date(Date.now() - back * 864e5).toISOString().slice(0, 10);
export async function open(which) {
  if (!on("dashboards")) return layout({main: [head("Reports", ""), scroll("Reports", empty("Reports are not turned on yet", "An administrator can turn them on for your team in Settings, Updates."))]});
  const info = await get("/measures"), boards = [...info.views, ...info.dashboards], kept = recall("report", {}), board = boards.find(b => b.id === (which || recall("dashboard", ""))) || boards[0];
  const scopes = [["all", info.teams.length === 1 ? info.teams[0].name : "All my teams"], ...info.divisions.map(d => ["division:" + d.id, "Division " + d.name]), ...(info.teams.length > 1 ? info.teams.map(t => ["team:" + t.id, "Team " + t.name]) : []), ...info.projects.map(p => ["project:" + p.id, "Project " + p.name])];
  const wanted = kept.scope || (chosenTeam() ? "team:" + chosenTeam() : "all"), scope = scopes.some(x => x[0] === wanted) ? wanted : "all", back = kept.back || "90", by = kept.by || "week";
  const query = {scope, since: day(+back - 1), until: day(0), by}, again = async (id = board.id) => { remember("dashboard", id); if (location.hash.slice(1) !== "reports") location.hash = "reports"; else await open(); };
  const keep = change => { remember("report", {...kept, ...change}); open(board.id).catch(e => toast(e.message)); };
  const found = await get("/measures/read?" + new URLSearchParams({...query, measures: board.items.join(",")})), teams = scope === "all" ? info.teams.length : scope.startsWith("division:") ? info.teams.filter(t => t.division === scope.slice(9)).length : 1;
  const pick = select(boards.map(b => [b.id, b.name]), board.id, {"aria-label": "Dashboard", onchange: () => again(pick.value).catch(e => toast(e.message))}), left = board.items.length - found.series.length;
  const filters = [select(scopes, scope, {"aria-label": "Show numbers for", onchange: e => keep({scope: e.target.value})}), select([["30", "30 days"], ["90", "90 days"], ["180", "Half a year"], ["365", "One year"]], back, {"aria-label": "Period", onchange: e => keep({back: e.target.value})}), select([["day", "By day"], ["week", "By week"], ["month", "By month"]], by, {"aria-label": "Step", onchange: e => keep({by: e.target.value})})];
  layout({main: [head("Reports", "", [button("New dashboard", () => editor(info, null, again), {symbol: "plus"})], {plain: true}),
    h("div", {class: "toolbar report-bar"}, pick, filters, h("span", {class: "grow"}), board.own ? [iconButton("pencil", "Change this dashboard", () => editor(info, board, again)), iconButton("trash-2", "Remove this dashboard", () => confirmDialog("Remove this dashboard?", "The numbers stay. Only this choice of measures is removed.", "Remove", async () => { await del("/dashboards/" + board.id); await again(""); }))] : null),
    scroll(board.name, found.hidden ? h("p", {class: "note pad-note"}, `${found.hidden} ${found.hidden === 1 ? "team has" : "teams have"} fewer than ${info.small} members and ${found.hidden === 1 ? "is" : "are"} not in these numbers.`) : null, left ? h("p", {class: "note pad-note"}, `${left} ${left === 1 ? "measure exists" : "measures exist"} only for teams, not for one project.`) : null,
      found.series.length ? h("div", {class: "measures"}, found.series.map(f => card(info.measures.find(m => m.id === f.measure), f, query, teams))) : empty("Nothing to show", "Choose a team instead of a project."),
      h("p", {class: "muted small pad"}, "Counted once an hour. There are no numbers about single people."))]});
}
