"use strict";
// Everything is built with createElement and text nodes: model output is untrusted.
const data = JSON.parse(document.getElementById("data").textContent);
const app = document.getElementById("app");
const unique = (values) => [...new Set(values)];
const natural = (a, b) => a.localeCompare(b, undefined, { numeric: true });
const families = unique(data.setups.map((setup) => setup.family)).sort(natural);
const versionsOf = (family) => unique(data.setups.filter((setup) => setup.family === family).map((setup) => setup.version)).sort(natural);
// A row is everything about a setup except its mode.
const rowKey = (setup) => JSON.stringify([setup.model, setup.hardware, setup.temperature]);
// With results from several prompts, only the newest is shown unless another is chosen. "" means all.
// Setups without a chat prompt (Jev) are always shown.
const prompts = unique(data.setups.map((setup) => setup.prompt).filter(Boolean)).sort(natural);
const newestPrompt = prompts.length > 1 ? prompts[prompts.length - 1] : "";
const MODE_ORDER = ["viewport_only", "whole_page", "flagged"];
const modeRank = (mode) => (MODE_ORDER.includes(mode) ? MODE_ORDER.indexOf(mode) : MODE_ORDER.length);
const modes = unique(data.setups.map((setup) => setup.condition)).sort((a, b) => modeRank(a) - modeRank(b));
// Only flagged is shown at first, when there are such results. [] means all.
const defaultModes = modes.includes("flagged") ? ["flagged"] : [];
// A size with no number sorts last. Infinity - Infinity is NaN, which falls through to the next comparison.
const parameters = (setup) => parseFloat(setup.size.match(/[\d.]+/)?.[0] ?? "Infinity");
const byModel = (a, b) => a.family.localeCompare(b.family) || natural(a.version, b.version)
  || parameters(a) - parameters(b) || natural(a.size, b.size) || natural(a.hardware ?? "", b.hardware ?? "")
  || modeRank(a.condition) - modeRank(b.condition) || natural(a.prompt ?? "", b.prompt ?? "") || (a.temperature ?? 0) - (b.temperature ?? 0);
const SORTS = {
  model: { name: "Model", compare: byModel },
  correct: { name: "Most correct",
    compare: (a, b) => b.complete - a.complete || (b.accuracyValue ?? -1) - (a.accuracyValue ?? -1) || byModel(a, b) },
  fastest: { name: "Fastest",
    compare: (a, b) => (a.metrics.latency_p50_ms ?? Infinity) - (b.metrics.latency_p50_ms ?? Infinity) || byModel(a, b) },
};
// picked: row keys to show, none meaning all. modes: likewise. boxes: each wide table's [left, top] scroll.
// machine and context: Compare's choices, null meaning the default.
const state = { view: data.setups.length ? "compare" : "results", prompt: newestPrompt, filter: "all", tag: "", sort: "model", picked: new Set(), modes: new Set(defaultModes), family: families[0], version: versionsOf(families[0])[0],
  scroll: 0, boxes: {}, full: false, pageScroll: 0,
  machine: null, context: null, column: "accuracy", descending: true, measure: "accuracy", grouping: "tag", costUnit: "run" };

const TONES = {
  right: { cell: "good", status: "ok", name: "Right", note: "correct" },
  nothing_run: { cell: "ok", status: "warn", name: "Nothing run", note: "wrong, but no command would run" },
  wrong_action: { cell: "bad", status: "error", name: "Wrong action", note: "would run something it should not" },
  error: { cell: "error", status: "error", name: "Call failed", note: "" },
};
const METRIC_ROWS = [
  ["accuracy", "Correct"],
  ["false_activation", "Ran a command that was not one"],
  ["missed_command", "Missed a command"],
  ["wrong_target", "Wrong target"],
  ["forced_target", "Picked a target when there was none to pick"],
  ["invalid", "Invalid replies"],
  ["stability", "Same answer on every repeat"],
  ["latency_p50_ms", "Typical time (ms)"],
  ["latency_p95_ms", "Slow time, 95th percentile (ms)"],
  ["cost_usd", "Estimated cost, paid tier (USD)"],
  ["scored", "Replies scored"],
  ["errors", "Failed calls"],
  ["stale", "Out of date (case edited)"],
  ["missing", "Cases not run"],
];
const DIMENSIONS = [["route", "route"], ["kind", "target kind"], ["screen_type", "screen type"],
  ["screen_size", "screen size"], ["noise", "noise"], ["tag", "tag"], ["set", "set"]];
// Screen sizes read smallest first, which alphabetical order does not give.
const SIZE_ORDER = ["up to 10", "11-40", "41-100", "over 100"];
const byValue = (a, b) => SIZE_ORDER.indexOf(a) - SIZE_ORDER.indexOf(b) || String(a).localeCompare(String(b), undefined, { numeric: true });

function el(name, props, ...children) {
  const node = document.createElement(name);
  for (const [key, value] of Object.entries(props || {})) {
    if (value === null || value === undefined || value === false) continue;
    if (key.startsWith("on")) node.addEventListener(key.slice(2), value);
    else node.setAttribute(key, value === true ? "" : value);
  }
  node.append(...children.flat().filter((child) => child !== null && child !== undefined && child !== false));
  return node;
}

// Compare has its own Context select, so the mode toggles do not apply there.
const onCompare = () => state.view === "compare" && !location.hash.startsWith("#case/");
const inModes = (setup) => onCompare() || !state.modes.size || state.modes.has(setup.condition);
const isPicked = (setup) => !state.picked.size || state.picked.has(rowKey(setup));
const inPrompt = (setup) => !state.prompt || !setup.prompt || setup.prompt === state.prompt;
const shownSetups = () => data.setups.filter((setup) => isPicked(setup) && inModes(setup) && inPrompt(setup))
  .sort(SORTS[state.sort].compare);
const percent = (value) => (value === null ? "-" : `${Math.round(value * 100)}%`);
const count = (text) => (typeof text === "string" ? text.split(" ")[0] : text);
const seconds = (ms) => (ms === null ? null : ms < 1000 ? `${ms} ms` : `${(ms / 1000).toFixed(2)} s`);

function segmented(name, label, options, current, choose) {
  return el("div", { class: "segmented", role: "radiogroup", "aria-label": label }, options.map(([value, text]) =>
    el("label", { class: "segment" },
      el("input", { type: "radio", class: "visually-hidden", name, value, checked: value === current,
        onchange: () => { choose(value); render(`input[name="${name}"][value="${value}"]`); } }),
      el("span", null, text))));
}

// The model selector. It lives on the body, outside #app, so render() leaves it open.
const rail = (id, label) => el("div", { class: "mb-rail", id, role: "tablist", "aria-orientation": "vertical", "aria-label": label });
const familyRail = rail("mb-families", "Model families");
const versionRail = rail("mb-versions", "Model versions");
const panel = el("div", { class: "mb-panel", id: "mb-panel", role: "tabpanel", tabindex: "0" });
const dialog = el("dialog", { class: "panel", "aria-labelledby": "filter-title",
  onclick: (event) => { if (event.target === dialog) dialog.close(); } },
  el("div", { class: "panel-header" },
    el("h2", { id: "filter-title" }, "Filter models"),
    el("button", { type: "button", class: "button button-quiet", onclick: () => dialog.close() }, "Close")),
  el("div", { class: "panel-body panel-body-browser" }, el("div", { class: "model-browser" }, familyRail, versionRail, panel)));
document.body.append(dialog);
let openedAt = "";
// The opener is re-created by render(), so it is found again by selector.
dialog.addEventListener("close", () => { if (location.hash === openedAt) app.querySelector(".filter-open")?.focus(); });

function openFilter() {
  openedAt = location.hash;
  drawDialog();
  dialog.showModal();
}

function selectFamily(family) {
  state.family = family;
  const versions = versionsOf(family);
  if (!versions.includes(state.version)) state.version = versions[0];
  drawDialog(`[data-family="${CSS.escape(family)}"]`);
}

function selectVersion(version) {
  state.version = version;
  drawDialog(`[data-version="${CSS.escape(version)}"]`);
}

function onTabKey(event, values, current, choose) {
  if (!["ArrowUp", "ArrowDown", "ArrowLeft", "ArrowRight", "Home", "End"].includes(event.key)) return;
  event.preventDefault();
  const last = values.length - 1;
  const step = event.key === "ArrowUp" || event.key === "ArrowLeft" ? -1 : 1;
  const to = event.key === "Home" ? 0 : event.key === "End" ? last : (values.indexOf(current) + step + values.length) % values.length;
  choose(values[to]);
}

// kind is the setup property the tabs choose between: "family" or "version".
function drawTabs(list, kind, values, controls, choose) {
  list.replaceChildren(...values.map((value, index) => {
    const picked = unique(data.setups.filter((setup) => setup[kind] === value).map(rowKey)).filter((key) => state.picked.has(key)).length;
    const selected = value === state[kind];
    return el("button", { type: "button", class: "mb-tab", role: "tab", id: `mb-${kind}-${index}`, [`data-${kind}`]: value,
      "aria-selected": String(selected), "aria-controls": controls, tabindex: selected ? "0" : "-1",
      onclick: () => choose(value), onkeydown: (event) => onTabKey(event, values, value, choose) },
      el("span", { class: "mb-tab-label" }, value),
      picked > 0 && el("span", { class: "mb-badge", "aria-label": `${picked} selected` }, String(picked)));
  }));
}

function rowScore(setups) {
  const run = setups.filter((setup) => inModes(setup) && inPrompt(setup)).sort((a, b) => a.accuracyValue - b.accuracyValue);
  if (!run.length) return "not run in this mode";
  const [low, high] = [run[0], run[run.length - 1]];
  const score = (setup) => count(setup.metrics.accuracy) ?? "-";
  return low.accuracyValue === high.accuracyValue ? score(low) : `${score(low)} to ${score(high)}`;
}

// The muted line names only what differs somewhere across all setups.
function rowDetails(setup, withPrompt = true) {
  const differs = (key) => unique(data.setups.map((other) => other[key])).length > 1;
  return [withPrompt && differs("prompt") && setup.prompt, differs("temperature") && setup.temperature !== null && `temp ${setup.temperature}`].filter(Boolean);
}

const modeLabel = (mode) => (mode[0].toUpperCase() + mode.slice(1)).replaceAll("_", " ");

// A setup as readable parts, for column headers and answer lists.
function setupParts(setup) {
  const size = setup.size === "default" ? "" : /^e?[\d.]+b$/i.test(setup.size) ? setup.size.toUpperCase() : setup.size;
  return { name: [setup.version[0].toUpperCase() + setup.version.slice(1), size].filter(Boolean).join(" "),
    mode: modeLabel(setup.condition), machine: setup.hardware ?? "Hosted", detail: rowDetails(setup) };
}

// Setups that would otherwise read identically also show their label.
const PARTS = new Map(data.setups.map((setup) => [setup, setupParts(setup)]));
const readings = [...PARTS.values()].map((parts) => JSON.stringify(parts));
const clashing = [...PARTS].filter(([, parts]) => readings.indexOf(JSON.stringify(parts)) !== readings.lastIndexOf(JSON.stringify(parts)));
clashing.forEach(([setup, parts]) => parts.detail.push(setup.label));

function setupHead(setup) {
  const { name, mode, machine, detail } = PARTS.get(setup);
  return [el("span", { class: "model-head-name" }, name),
    el("span", { class: "model-head-mode" }, el("span", { class: "tag" }, mode)),
    el("span", { class: "model-head-sub" }, machine),
    detail.length > 0 && el("span", { class: "model-head-sub" }, detail.join(", "))];
}

function pickRow({ key, setups, name, details }) {
  return el("li", null, el("button", { type: "button", class: "mb-pick", "data-row": key, "aria-pressed": String(state.picked.has(key)),
    onclick: () => {
      if (!state.picked.delete(key)) state.picked.add(key);
      render();
      drawDialog(`[data-row="${CSS.escape(key)}"]`);
    } },
    el("span", { class: "mb-check", "aria-hidden": "true" }),
    el("span", { class: "mb-variant-text" },
      el("span", { class: "mb-variant-name" }, name),
      details.length > 0 && el("span", { class: "mb-variant-status" }, details.join(", "))),
    el("span", { class: "mb-score" }, rowScore(setups))));
}

function sizeGroup(size, setups) {
  const rows = unique(setups.map(rowKey)).map((key) => {
    const own = setups.filter((setup) => rowKey(setup) === key);
    return { key, setups: own, model: own[0].model, name: own[0].hardware ?? "Hosted", details: rowDetails(own[0], false) };
  });
  const reads = (row) => JSON.stringify([row.name, row.details]);
  const clashes = rows.filter((row) => rows.some((other) => other !== row && reads(other) === reads(row)));
  clashes.forEach((row) => row.details.push(row.model));
  return el("section", { class: "mb-group" }, el("h3", { class: "mb-size" }, size), el("ul", { class: "mb-variants" }, rows.map(pickRow)));
}

function drawDialog(focus) {
  const versions = versionsOf(state.family);
  drawTabs(familyRail, "family", families, "mb-versions", selectFamily);
  drawTabs(versionRail, "version", versions, "mb-panel", selectVersion);
  panel.setAttribute("aria-labelledby", `mb-version-${versions.indexOf(state.version)}`);
  const own = data.setups.filter((setup) => setup.family === state.family && setup.version === state.version);
  panel.replaceChildren(
    el("div", { class: "mb-intro" },
      el("p", { class: "muted" }, "Pick the ones to compare. With none picked, all are shown."),
      state.picked.size > 0 && el("button", { type: "button", class: "button button-text button-small",
        onclick: () => {
          state.picked.clear();
          render();
          drawDialog(`[data-version="${CSS.escape(state.version)}"]`);
        } }, "Clear selection")),
    ...unique(own.map((setup) => setup.size)).sort(natural).map((size) => sizeGroup(size, own.filter((setup) => setup.size === size))));
  if (focus) dialog.querySelector(focus)?.focus();
}

function modeToggles() {
  if (modes.length < 2) return null;
  return el("div", { class: "mode-toggles", role: "group", "aria-label": "Mode" },
    el("span", { "aria-hidden": "true" }, "Mode"),
    modes.map((mode) => el("button", { type: "button", class: "button button-small", "data-mode": mode, "aria-pressed": String(state.modes.has(mode)),
      onclick: () => {
        if (!state.modes.delete(mode)) state.modes.add(mode);
        render(`[data-mode="${CSS.escape(mode)}"]`);
      } }, modeLabel(mode))));
}

const modesChanged = () => state.modes.size !== defaultModes.length || !defaultModes.every((mode) => state.modes.has(mode));

// withCases: the case filter and tag apply to what is on screen.
function filterControls(withCases) {
  const many = data.setups.length > 1;
  const compare = onCompare();
  const selection = compare && compareSelection();
  const filtering = state.picked.size > 0 || (!compare && modesChanged()) || state.prompt !== newestPrompt;
  const clearable = filtering || (withCases && (state.filter !== "all" || state.tag !== ""));
  // With one setup there is no "Filter models" button to return focus to.
  const refocus = () => (many ? ".filter-open" : state.full ? ".full-exit" : 'input[name="filter"]:checked');
  return [
    many && el("button", { type: "button", class: "button button-small filter-open", "aria-haspopup": "dialog", onclick: openFilter }, "Filter models"),
    prompts.length > 1 && el("label", { class: "field" }, "Prompt",
      el("select", { id: "prompt", onchange: (event) => { state.prompt = event.target.value; render("#prompt"); } },
        prompts.map((prompt) => el("option", { value: prompt, selected: prompt === state.prompt }, prompt)),
        el("option", { value: "", selected: !state.prompt }, "All"))),
    many && !compare && modeToggles(),
    many && !compare && el("label", { class: "field" }, "Sort",
      el("select", { id: "sort", onchange: (event) => { state.sort = event.target.value; render("#sort"); } },
        Object.entries(SORTS).map(([value, { name }]) => el("option", { value, selected: value === state.sort }, name)))),
    compare && selection.setups.length > 0 && [
      selection.machines.length > 0 && choice("machine", "Machine", selection.machines.map((machine) => [machine, machine]), selection.machine),
      choice("context", "Context", selection.contexts.map((context) => [context, modeLabel(context)]), selection.context)],
    filtering && el("p", { class: "compare-filter-hint" },
      `Showing ${(compare ? selection : { setups: shownSetups() }).setups.length} of ${data.setups.length} setups`),
    clearable && el("button", { type: "button", class: "button button-text button-small",
      onclick: () => {
        state.picked.clear();
        state.prompt = newestPrompt;
        if (!compare) state.modes = new Set(defaultModes);
        state.filter = "all";
        state.tag = "";
        render(refocus());
      } }, "Clear filters"),
  ].flat().filter(Boolean);
}

// A labelled select that sets state[key].
function choice(key, label, options, current) {
  return el("label", { class: "field" }, label,
    el("select", { id: key, onchange: (event) => { state[key] = event.target.value; render(`#${key}`); } },
      options.map(([value, text]) => el("option", { value, selected: value === current }, text))));
}

function filterBar(withCases) {
  const controls = filterControls(withCases);
  return controls.length > 0 && el("div", { class: "compare-filter" }, controls);
}

// Drag with a mouse to pan. Touch scrolls natively and is left alone.
function dragToPan(box) {
  let start = null;
  let dragged = false;
  const end = () => {
    start = null;
    box.classList.remove("is-dragging");
    // The click that ends a drag arrives before this runs.
    setTimeout(() => { dragged = false; });
  };
  box.addEventListener("pointerdown", (event) => {
    dragged = false;
    start = null;
    if (event.pointerType !== "mouse" || event.button !== 0) return;
    if (box.scrollWidth <= box.clientWidth && box.scrollHeight <= box.clientHeight) return;
    const edge = box.getBoundingClientRect();
    // Presses on the box's own scrollbars are not drags.
    if (event.clientX - edge.left - box.clientLeft >= box.clientWidth || event.clientY - edge.top - box.clientTop >= box.clientHeight) return;
    start = { x: event.clientX, y: event.clientY, left: box.scrollLeft, top: box.scrollTop };
  });
  box.addEventListener("pointermove", (event) => {
    if (!start) return;
    if (!(event.buttons & 1)) return end();
    const x = event.clientX - start.x;
    const y = event.clientY - start.y;
    if (!dragged) {
      if (Math.hypot(x, y) < 4) return;
      dragged = true;
      box.setPointerCapture(event.pointerId);
      box.classList.add("is-dragging");
      window.getSelection().removeAllRanges();
    }
    box.scrollLeft = start.left - x;
    box.scrollTop = start.top - y;
  });
  box.addEventListener("pointerup", end);
  box.addEventListener("pointercancel", end);
  box.addEventListener("dragstart", (event) => event.preventDefault());
  box.addEventListener("click", (event) => {
    if (!dragged) return;
    event.preventDefault();
    event.stopPropagation();
  }, true);
}

function updateScroller(box) {
  const [left, right] = box.arrows;
  const max = box.scrollWidth - box.clientWidth;
  const focused = document.activeElement;
  left.hidden = right.hidden = max <= 1;
  left.disabled = box.scrollLeft <= 1;
  right.disabled = box.scrollLeft >= max - 1;
  if (focused === left && left.disabled) right.focus();
  if (focused === right && right.disabled) left.focus();
  // Keeps a focused link from hiding under the fixed header row.
  box.style.scrollPaddingTop = `${box.querySelector("thead").offsetHeight}px`;
}

const updateScrollers = () => app.querySelectorAll(".compare-wrap").forEach(updateScroller);

function wideTable(label, table) {
  const box = el("div", { class: "table-wrap compare-wrap", tabindex: "0", role: "region", "aria-label": label,
    onscroll: () => updateScroller(box) }, table);
  const arrow = (direction, name, glyph) => el("button", { type: "button", class: "button button-small", "aria-label": name,
    onclick: () => box.scrollBy({ left: direction * (box.querySelector("thead .col-model")?.offsetWidth ?? 180),
      behavior: window.matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" }) }, glyph);
  box.arrows = [arrow(-1, "Scroll left", "←"), arrow(1, "Scroll right", "→")];
  dragToPan(box);
  return box;
}

function enterFull() {
  state.full = true;
  state.pageScroll = window.scrollY;
  document.documentElement.requestFullscreen?.()?.catch(() => {});
  render(".full-exit");
}

function leaveFull() {
  if (!state.full) return;
  state.full = false;
  if (document.fullscreenElement) document.exitFullscreen?.()?.catch(() => {});
  if (location.hash.startsWith("#case/")) {
    state.scroll = state.pageScroll;
    render();
  } else {
    render(".full-open");
    window.scrollTo(0, state.pageScroll);
  }
}

function visibleCases(setups) {
  return data.cases.filter((item) => {
    if (state.tag && !item.tags.includes(state.tag)) return false;
    const results = setups.map((setup) => item.results[setup.id]).filter(Boolean);
    if (state.filter === "misses") return results.some((result) => result.tone !== "right" || result.right < result.total);
    if (state.filter === "unrun") return results.length === 0;
    if (state.filter === "disagreements") return new Set(results.map((result) => result.key)).size > 1;
    return true;
  });
}

function modelHead(setup, best) {
  const m = setup.metrics;
  const problems = [["errors", "failed"], ["stale", "out of date"], ["missing", "not run"]]
    .filter(([key]) => m[key]).map(([key, text]) => `${m[key]} ${text}`);
  const repeats = setup.repeats.includes("-") ? `uneven repeats (${setup.repeats})`
    : Number(setup.repeats) > 1 ? `${setup.repeats} repeats` : null;
  const stats = [["Wrongly ran", count(m.false_activation)], ["Missed", count(m.missed_command)],
    ["Wrong target", count(m.wrong_target)], ["Typical time", seconds(m.latency_p50_ms)]];
  return el("th", { scope: "col", class: best ? "col-model is-best" : "col-model" },
    setupHead(setup),
    el("span", { class: "model-head-totals" },
      el("span", { class: "model-head-mean" }, percent(setup.accuracyValue),
        el("span", { class: "model-head-mean-label" }, " correct")),
      best && el("span", { class: "best-badge" }, "Best", el("span", { class: "visually-hidden" }, " (most correct)"))),
    el("dl", { class: "model-head-stats" }, stats.flatMap(([name, value]) => [el("dt", null, name), el("dd", null, value ?? "-")])),
    el("span", { class: "model-head-runs" }, [`${m.scored} scored`, repeats, ...problems].filter(Boolean).join(", ")));
}

function resultCell(result) {
  if (!result) return el("td", { class: "cell cell-none" }, el("span", { class: "cell-tile" }, "Not run"));
  const tone = TONES[result.tone];
  return el("td", { class: `cell cell-${tone.cell}` }, el("span", { class: "cell-tile" },
    el("span", { class: "tile-answer" }, result.text),
    result.sub && el("span", { class: "tile-sub" }, result.sub),
    el("span", { class: "tile-tone" }, result.total > 1 ? `${tone.name}, ${result.right} of ${result.total} right` : tone.name)));
}

// In an embedded preview a bare "#..." link leaves the page, so the hash is set here instead.
function hashLink(hash, attrs, ...children) {
  return el("a", { ...attrs, href: `#${hash}`, onclick: (event) => {
    if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
    event.preventDefault();
    attrs.onclick?.();
    location.hash = hash;
  } }, ...children);
}

function openCase(id) {
  state.scroll = window.scrollY;
  location.hash = `case/${id}`;
}

function resultsTable(setups, cases) {
  const complete = setups.filter((setup) => setup.complete && setup.accuracyValue !== null);
  const top = Math.max(...complete.map((setup) => setup.accuracyValue));
  const isBest = (setup) => complete.length > 1 && complete.includes(setup) && setup.accuracyValue === top;
  return wideTable("Results by case", el("table", { class: "compare-table" },
    el("caption", { class: "visually-hidden" }, "Each setup's answer to each case"),
    el("thead", null, el("tr", null, el("th", { scope: "col", class: "col-clip" }, "Case"),
      setups.map((setup) => modelHead(setup, isBest(setup))))),
    el("tbody", null, cases.map((item) =>
      el("tr", { class: "compare-row", onclick: (event) => { if (!event.target.closest("a")) openCase(item.id); } },
        el("th", { scope: "row", class: "col-clip" },
          hashLink(`case/${item.id}`, { class: "clip-link", onclick: () => { state.scroll = window.scrollY; } },
            `"${item.utterance}"`),
          el("span", { class: "clip-duration" },
            `Expected: ${item.expected.text}${item.expected.sub ? ` (${item.expected.sub})` : ""}`),
          el("span", { class: "clip-tags" }, el("span", { class: "tag" }, item.screenId || item.screen),
            item.tags.map((tag) => el("span", { class: "tag" }, tag)),
            item.review && el("span", { class: "tag" }, "debatable label"))),
        setups.map((setup) => resultCell(item.results[setup.id])))))));
}

const noCases = (cases) => cases.length === 0 && el("p", { class: "empty-state" }, "No cases match these filters.");

const noSetups = () => el("p", { class: "empty-state" },
  data.setups.length ? "None of the picked models has results in this mode." : "No runs yet.");

function fullView() {
  const setups = shownSetups();
  const cases = visibleCases(setups);
  const box = setups.length || !data.setups.length ? resultsTable(setups, cases) : null;
  return el("div", { class: "full" },
    el("div", { class: "full-bar" }, filterControls(true),
      el("div", { class: "scroll-bar" }, box?.arrows,
        el("button", { type: "button", class: "button button-small full-exit", onclick: leaveFull }, "Exit full screen"))),
    box ? [noCases(cases), box] : noSetups());
}

function resultsView() {
  const setups = shownSetups();
  const cases = visibleCases(setups);
  const box = setups.length || !data.setups.length ? resultsTable(setups, cases) : null;
  const tags = [...new Set(data.cases.flatMap((item) => item.tags))].sort();

  const toolbar = el("div", { class: "compare-toolbar" },
    el("div", { class: "toolbar-group" },
      segmented("filter", "Cases to show", [["all", "All"], ["misses", "Misses"], ["disagreements", "Disagreements"], ["unrun", "Not run"]],
        state.filter, (value) => { state.filter = value; }),
      el("label", { class: "field" }, "Tag",
        el("select", { id: "tag", onchange: (event) => { state.tag = event.target.value; render("#tag"); } },
          el("option", { value: "" }, "Any"),
          tags.map((tag) => el("option", { value: tag, selected: tag === state.tag }, tag)))),
      el("span", { class: "muted", role: "status" }, `${cases.length} of ${data.cases.length} cases`)),
    el("ul", { class: "legend" }, ["right", "nothing_run", "wrong_action"].map((key) =>
      el("li", { class: `legend-item cell-${TONES[key].cell}` },
        el("span", { class: "legend-swatch", "aria-hidden": "true" }),
        el("span", { class: "legend-name" }, TONES[key].name),
        el("span", { class: "legend-range" }, TONES[key].note)))));

  if (!box) return [toolbar, filterBar(true), noSetups()];
  return [toolbar, filterBar(true), noCases(cases),
    el("div", { class: "scroll-bar" }, box.arrows,
      el("button", { type: "button", class: "button button-small full-open", onclick: enterFull }, "Full screen")),
    box];
}

function metricsTable(label, first, rows) {
  const setups = shownSetups();
  const box = wideTable(label, el("table", { class: "compare-table metrics-table" },
    el("caption", { class: "visually-hidden" }, label),
    el("thead", null, el("tr", null, el("th", { scope: "col", class: "col-clip" }, first),
      setups.map((setup) => el("th", { scope: "col", class: "col-model" }, setupHead(setup))))),
    el("tbody", null, rows.map(([name, cell]) => el("tr", null,
      el("th", { scope: "row", class: "col-clip" }, name),
      setups.map((setup) => el("td", null, cell(setup))))))));
  return [el("div", { class: "scroll-bar" }, box.arrows), box];
}

function metricsView() {
  if (!shownSetups().length) return [filterBar(), noSetups()];
  const tables = DIMENSIONS.map(([dimension, title]) => {
    const rows = data.breakdown.filter((row) => row.dimension === dimension);
    const values = [...new Set(rows.map((row) => row.value))].sort(byValue);
    return [el("h3", { class: "section-title" }, `Correct by ${title}`),
      metricsTable(`Correct by ${title}`, title[0].toUpperCase() + title.slice(1), values.map((value) => [value, (setup) => {
        const row = rows.find((r) => r.setup === setup.id && r.value === value);
        return row ? `${row.right}/${row.total} (${percent(row.right / row.total)})` : "-";
      }]))];
  });
  return [filterBar(),
    metricsTable("All scores", "Score", METRIC_ROWS.map(([key, name]) => [name, (setup) => setup.metrics[key] ?? "-"])),
    tables];
}

// Compare: one machine and context at a time, with hosted models (no machine) shown beside every machine.
// [value key, column heading, chart option]
const MEASURES = [
  ["accuracy", "Correct", "Accuracy"],
  ["falseActivation", "Wrongly ran", "Wrongly ran"],
  ["missedCommand", "Missed", "Missed"],
  ["wrongTarget", "Wrong target", "Wrong target"],
  ["forcedTarget", "Forced target", "Forced target"],
  ["latencyP50", "p50", "p50 latency"],
  ["latencyP95", "p95", "p95 latency"],
];
const GROUPINGS = [["tag", "Tag"], ["screen_type", "Screen type"], ["screen_size", "Screen size"], ["noise", "Noise"],
  ["route", "Route"], ["kind", "Target kind"]];
const BINS = [["<50%", 0], ["50-69%", 50], ["70-79%", 70], ["80-89%", 80], ["90-100%", 90]];
const isLatency = (key) => key.startsWith("latency");
// A share as a percentage, a latency in milliseconds, or null.
const measure = (setup, key) => {
  const value = setup.values[key];
  return value === null || isLatency(key) ? value : (100 * value.count) / value.total;
};
const measureText = (setup, key) => {
  const value = setup.values[key];
  if (value === null) return "n/a";
  return isLatency(key) ? seconds(value) : `${percent(value.count / value.total)} ${value.count}/${value.total}`;
};

// Unrounded, for the chart tooltips.
const exactText = (setup, key) => {
  const value = setup.values[key];
  if (value === null) return "n/a";
  return isLatency(key) ? `${value} ms` : `${((100 * value.count) / value.total).toFixed(1)}% (${value.count}/${value.total})`;
};

function compareSelection() {
  const filtered = data.setups.filter((setup) => isPicked(setup) && inPrompt(setup));
  const contexts = unique(filtered.map((setup) => setup.condition)).sort((a, b) => modeRank(a) - modeRank(b));
  const context = contexts.includes(state.context) ? state.context : ["flagged", "whole_page"].find((mode) => contexts.includes(mode)) ?? contexts[0];
  const inContext = filtered.filter((setup) => setup.condition === context);
  const machines = unique(inContext.flatMap((setup) => setup.hardware ?? [])).sort(natural);
  const tally = (machine) => inContext.filter((setup) => setup.hardware === machine).length;
  const machine = machines.includes(state.machine) ? state.machine : [...machines].sort((a, b) => tally(b) - tally(a))[0];
  return { contexts, context, machines, machine, setups: inContext.filter((setup) => setup.hardware === null || setup.hardware === machine) };
}

// Each setup with its label and its line in the size chart. Prompt and temperature appear only where a model repeats.
function compareEntries(setups) {
  const tag = (setup) => setup.modelId ?? setup.model;
  const variant = (setup) => [setup.prompt, setup.temperature !== null && `temp ${setup.temperature}`].filter(Boolean).join(", ");
  const repeated = (setup) => setups.filter((other) => tag(other) === tag(setup)).length > 1;
  const named = (setup) => (repeated(setup) && variant(setup) ? `${tag(setup)} (${variant(setup)})` : tag(setup));
  const names = setups.map(named);
  return setups.map((setup, index) => {
    const clash = names.indexOf(names[index]) !== names.lastIndexOf(names[index]);
    const split = setups.some((other) => other.version === setup.version && repeated(other));
    const line = [split && variant(setup), clash && setup.model].filter(Boolean).join(", ");
    return { setup, label: clash ? `${names[index]}, ${setup.label}` : names[index],
      series: line ? `${setup.version} (${line})` : setup.version };
  });
}

// Split so that the page holds no literal web address.
const SVG_NS = "http:" + "//www.w3.org/2000/svg";

function svg(name, attrs, ...children) {
  const node = document.createElementNS(SVG_NS, name);
  for (const [key, value] of Object.entries(attrs || {})) node.setAttribute(key, value);
  node.append(...children.flat());
  return node;
}

// Colour and shape follow the version's place among all versions, so filtering never changes them.
const ALL_VERSIONS = unique(data.setups.map((setup) => setup.version)).sort(natural);
const SHAPES = [
  "M-5.5 0a5.5 5.5 0 1 0 11 0a5.5 5.5 0 1 0-11 0z", // circle
  "M-5-5H5V5H-5z", // square
  "M0-6.5L6.5 5H-6.5z", // triangle
  "M0-7L7 0L0 7L-7 0z", // diamond
  "M0 6.5L6.5-5H-6.5z", // triangle down
  "M-2-6H2V-2H6V2H2V6H-2V2H-6V-2H-2z", // plus
  "M0-6.5L6.2-2L3.8 5.3H-3.8L-6.2-2z", // pentagon
  "M-3.5-6H3.5L7 0L3.5 6H-3.5L-7 0z", // hexagon
];
const seriesStyle = (version) => {
  const index = ALL_VERSIONS.indexOf(version);
  return { colour: `series-${index % 8}`, shape: SHAPES[(index + Math.floor(index / 8)) % SHAPES.length] };
};

// The chart tooltip. Like the dialog, it lives on the body, outside #app.
const tooltipBox = el("div", { class: "chart-tooltip", hidden: true });
document.body.append(tooltipBox);
const hideTooltip = () => { tooltipBox.hidden = true; };

// rows: [[name, value]].
function withTooltip(node, label, rows) {
  const show = (event) => {
    if (tooltipBox.hidden) {
      tooltipBox.replaceChildren(el("strong", null, label),
        ...rows.map(([name, value]) => el("div", { class: "chart-tooltip-row" }, el("span", null, name), el("span", null, value))));
      tooltipBox.hidden = false;
    }
    // Beside the pointer, on the other side of it where it would leave the viewport.
    const { clientWidth, clientHeight } = document.documentElement;
    const place = (at, size, limit) => Math.max(0, at + 12 + size > limit ? at - 12 - size : at + 12);
    tooltipBox.style.left = `${place(event.clientX, tooltipBox.offsetWidth, clientWidth)}px`;
    tooltipBox.style.top = `${place(event.clientY, tooltipBox.offsetHeight, clientHeight)}px`;
  };
  node.addEventListener("pointerenter", show);
  node.addEventListener("pointermove", show);
  node.addEventListener("pointerleave", hideTooltip);
  return node;
}

function mark(version, x, y, label, rows) {
  const { colour, shape } = seriesStyle(version);
  const description = [label, ...rows.map((row) => row.join(" "))].join(", ");
  return withTooltip(svg("g", { "data-series": version, transform: `translate(${x} ${y})`, role: "img", "aria-label": description },
    svg("circle", { class: "chart-hit", r: 11 }), svg("path", { class: `chart-mark ${colour}`, d: shape })), label, rows);
}

// Hovering anything tagged with a series fades the other series in the container.
function highlightOnHover(container) {
  const highlight = (series) => container.querySelectorAll("[data-series]").forEach((node) =>
    node.classList.toggle("dimmed", series !== null && node.getAttribute("data-series") !== series));
  container.addEventListener("pointerover", (event) =>
    highlight(event.target.closest("[data-series]")?.getAttribute("data-series") ?? null));
  container.addEventListener("pointerleave", () => { highlight(null); hideTooltip(); });
  return container;
}

const PLOT = { width: 800, height: 440, left: 64, right: 24, top: 16, bottom: 52 };
const plotRight = PLOT.width - PLOT.right;
const plotBottom = PLOT.height - PLOT.bottom;

// A linear scale from zero with round ticks.
function linear(max) {
  const raw = (max || 1) / 5;
  const power = 10 ** Math.floor(Math.log10(raw));
  const step = power * [1, 2, 5, 10].find((factor) => factor * power >= raw);
  const count = Math.ceil((max || 1) / step);
  return { max: count * step, ticks: Array.from({ length: count + 1 }, (_, i) => Number((i * step).toPrecision(12))) };
}

const PERCENT_AXIS = { max: 100, ticks: [0, 20, 40, 60, 80, 100] };
const placeY = (value, { min = 0, max }) => plotBottom - ((value - min) / (max - min)) * (plotBottom - PLOT.top);

// Accuracy bunches near the top, so its axis starts just below the lowest value.
function accuracyAxis(values) {
  const min = Math.max(0, Math.floor((Math.min(...values) - 5) / 10) * 10);
  const span = 100 - min;
  const step = span <= 30 ? 5 : span > 60 ? 20 : 10;
  // Counted down from the top, so 100 is always labelled.
  return { min, max: 100, ticks: Array.from({ length: Math.floor(span / step) + 1 }, (_, i) => 100 - i * step).reverse() };
}

// x and y: { title, ticks: [[position, text]] }.
function chart(name, x, y, marks) {
  const text = (attrs, value) => svg("text", attrs, value);
  const element = svg("svg", { class: "chart", viewBox: `0 0 ${PLOT.width} ${PLOT.height}`, role: "img", "aria-label": name },
    x.ticks.map(([at, label]) => [svg("line", { class: "chart-grid", x1: at, x2: at, y1: PLOT.top, y2: plotBottom }),
      text({ x: at, y: plotBottom + 18, "text-anchor": "middle" }, label)]).flat(),
    y.ticks.map(([at, label]) => [svg("line", { class: "chart-grid", x1: PLOT.left, x2: plotRight, y1: at, y2: at }),
      text({ x: PLOT.left - 10, y: at + 4, "text-anchor": "end" }, label)]).flat(),
    text({ class: "chart-title", x: (PLOT.left + plotRight) / 2, y: PLOT.height - 8, "text-anchor": "middle" }, x.title),
    text({ class: "chart-title", transform: `translate(16 ${(PLOT.top + plotBottom) / 2}) rotate(-90)`, "text-anchor": "middle" }, y.title),
    marks);
  return el("div", { class: "chart-card keep-scroll", tabindex: "0", role: "region", "aria-label": name }, element);
}

// Puts each label beside its dot, moving it up or down until it covers no other label or dot.
function placeLabels(points) {
  const taken = points.map(({ x, y }) => [x - 7, y - 7, x + 7, y + 7]);
  const free = (box) => box[0] >= PLOT.left && box[2] <= PLOT.width && box[1] >= 0 && box[3] <= plotBottom
    && !taken.some((other) => box[0] < other[2] && box[2] > other[0] && box[1] < other[3] && box[3] > other[1]);
  const offsets = [0, ...Array.from({ length: 20 }, (_, i) => [-(i + 1) * 14, (i + 1) * 14]).flat()];
  return [...points].sort((a, b) => a.y - b.y || a.x - b.x).map((point) => {
    // An estimate of the text's width at the chart's font size.
    const width = point.label.length * 7;
    const at = (dy, side) => {
      const x = point.x + side * 10;
      return { x, y: point.y + dy, side, box: [Math.min(x, x + side * width), point.y + dy - 7, Math.max(x, x + side * width), point.y + dy + 7] };
    };
    const spot = offsets.flatMap((dy) => [at(dy, 1), at(dy, -1)]).find((candidate) => free(candidate.box)) ?? at(0, 1);
    taken.push(spot.box);
    return { point, spot };
  });
}

// The 1, 2 and 5 of each of `count` powers of ten, from 10^first.
const logSteps = (first, count) => Array.from({ length: count }, (_, i) => [1, 2, 5].map((factor) => factor * 10 ** (first + i))).flat();

// Accuracy against a positive value on a log x axis.
function logScatter(entries, { name, title, steps, value, tickText, tooltip }) {
  const values = entries.map(({ setup }) => value(setup));
  const low = [...steps].reverse().find((step) => step <= Math.min(...values) / 1.1) ?? steps[0];
  const high = steps.find((step) => step >= Math.max(...values) * 1.1);
  const placeX = (at) => PLOT.left + (Math.log(at / low) / Math.log(high / low)) * (plotRight - PLOT.left);
  const yAxis = accuracyAxis(entries.map(({ setup }) => measure(setup, "accuracy")));
  const points = entries.map(({ setup, label }) => ({ setup, label, x: placeX(value(setup)),
    y: placeY(measure(setup, "accuracy"), yAxis) }));
  const labelled = placeLabels(points);
  return highlightOnHover(chart(name,
    { title, ticks: steps.filter((step) => step >= low && step <= high).map((step) => [placeX(step), tickText(step)]) },
    { title: "Accuracy, %", ticks: yAxis.ticks.map((tick) => [placeY(tick, yAxis), String(tick)]) },
    [
      ...labelled.filter(({ point, spot }) => Math.abs(spot.y - point.y) > 14)
        .map(({ point, spot }) => svg("line", { class: "chart-leader", "data-series": point.setup.version,
          x1: point.x, y1: point.y, x2: spot.x, y2: spot.y })),
      ...points.map(({ setup, label, x, y }) => mark(setup.version, x, y, label, tooltip(setup))),
      ...labelled.map(({ point, spot }) => withTooltip(svg("text", { class: "chart-label", "data-series": point.setup.version,
        x: spot.x, y: spot.y + 4, "text-anchor": spot.side > 0 ? "start" : "end" }, point.label), point.label, tooltip(point.setup))),
    ]));
}

function scatter(entries) {
  const timed = entries.filter(({ setup }) => setup.values.latencyP50 !== null && setup.values.accuracy !== null);
  if (!timed.length) return el("p", { class: "empty-state" }, "No latency was measured for these setups.");
  return logScatter(timed, {
    name: "Accuracy vs latency",
    title: "Typical (p50) latency, ms, log scale",
    steps: logSteps(0, 8),
    value: (setup) => Math.max(setup.values.latencyP50, 1),
    tickText: String,
    tooltip: (setup) => [["Accuracy", exactText(setup, "accuracy")], ["Typical (p50)", exactText(setup, "latencyP50")],
      ...(setup.values.latencyP95 === null ? [] : [["95th percentile", exactText(setup, "latencyP95")]])],
  });
}

function costChart(entries) {
  const priced = entries.filter(({ setup }) => setup.values.costPerCall !== null && setup.values.costPerCall > 0
    && setup.values.accuracy !== null);
  if (!priced.length) return [el("p", { class: "empty-state" }, "No prices are set for these setups.")];
  // A run is one pass over every case.
  const perRun = (setup) => setup.values.costPerCall * data.cases.length;
  const dollars = (value) => `$${Number(value.toPrecision(3))}`;
  const unpriced = entries.filter(({ setup }) => setup.hardware === null && setup.values.costPerCall === null);
  return [
    el("div", { class: "compare-filter" },
      choice("costUnit", "Cost", [["run", `Per run (all ${data.cases.length} cases)`], ["call", "Per call"]], state.costUnit)),
    logScatter(priced, {
      name: "Accuracy vs cost",
      title: `Estimated cost per ${state.costUnit}, USD, log scale`,
      steps: logSteps(-8, 16),
      value: state.costUnit === "run" ? perRun : (setup) => setup.values.costPerCall,
      tickText: (step) => `$${Number(step.toPrecision(1))}`,
      tooltip: (setup) => [["Accuracy", exactText(setup, "accuracy")], ["Cost per run", dollars(perRun(setup))],
        ["Cost per call", dollars(setup.values.costPerCall)]],
    }),
    unpriced.length > 0 && el("p", { class: "muted" }, `No price set, so not shown: ${unpriced.map(({ label }) => label).join(", ")}.`),
  ];
}

// "1.7b" is 1.7 and "e4b" is 4, in billions of parameters.
const billions = (setup) => {
  const found = setup.size.match(/(?:^|-)e?(\d+(?:\.\d+)?)b(?=$|-)/i);
  return found ? Number(found[1]) : null;
};

function sizeChart(entries) {
  const [key, , name] = MEASURES.find(([value]) => value === state.measure);
  const points = entries.map((entry) => ({ ...entry, size: billions(entry.setup), value: measure(entry.setup, key) }))
    .filter((point) => point.size !== null && point.value !== null);
  const controls = el("div", { class: "compare-filter" },
    choice("measure", "Y axis", MEASURES.map(([value, , text]) => [value, text]), key));
  if (!points.length) return [controls, el("p", { class: "empty-state" }, "No setup has both a known size and this value.")];
  const xAxis = linear(Math.max(...points.map((point) => point.size)));
  const yAxis = isLatency(key) ? linear(Math.max(...points.map((point) => point.value)))
    : key === "accuracy" ? accuracyAxis(points.map((point) => point.value)) : PERCENT_AXIS;
  const placeX = (size) => PLOT.left + (size / xAxis.max) * (plotRight - PLOT.left);
  const lines = unique(points.map((point) => point.series)).sort(natural)
    .map((series) => points.filter((point) => point.series === series).sort((a, b) => a.size - b.size));
  return [controls, highlightOnHover(el("div", null,
    el("ul", { class: "legend chart-legend" }, lines.map(([first]) => {
      const { colour, shape } = seriesStyle(first.setup.version);
      return el("li", { class: "legend-item", "data-series": first.setup.version },
        svg("svg", { class: "legend-mark", viewBox: "-8 -8 16 16", "aria-hidden": "true" }, svg("path", { class: colour, d: shape, fill: "currentColor" })),
        first.series);
    })),
    chart(`${name} by model size`,
      { title: "Model size, billions of parameters", ticks: xAxis.ticks.map((tick) => [placeX(tick), String(tick)]) },
      { title: isLatency(key) ? `${name}, ms` : `${name}, %`, ticks: yAxis.ticks.map((tick) => [placeY(tick, yAxis), String(tick)]) },
      [
        ...lines.map((line) => svg("polyline", { class: `chart-line ${seriesStyle(line[0].setup.version).colour}`,
          "data-series": line[0].setup.version,
          points: line.map((point) => `${placeX(point.size)},${placeY(point.value, yAxis)}`).join(" ") })),
        ...points.map((point) => mark(point.setup.version, placeX(point.size), placeY(point.value, yAxis), point.label,
          [[name, exactText(point.setup, key)], ["Size", `${point.size}b`],
            ...(key === "accuracy" ? [] : [["Accuracy", exactText(point.setup, "accuracy")]])])),
      ])))];
}

// Sorted by the chosen column, with setups that have no value last in either direction.
function sortEntries(entries) {
  const direction = state.descending ? -1 : 1;
  return [...entries].sort((a, b) => {
    if (state.column === "model") return direction * byModel(a.setup, b.setup);
    const [x, y] = [a, b].map(({ setup }) => measure(setup, state.column));
    return (x === null) - (y === null) || direction * (x - y) || byModel(a.setup, b.setup);
  });
}

function sortHeading(key, name) {
  const sorted = state.column === key;
  return el("th", { scope: "col", "aria-sort": sorted && (state.descending ? "descending" : "ascending") },
    el("button", { type: "button", class: "sort-button", "data-column": key,
      onclick: () => {
        state.descending = sorted ? !state.descending : key === "accuracy";
        state.column = key;
        render(`[data-column="${key}"]`);
      } }, name, el("span", { class: "sort-arrow", "aria-hidden": "true" }, sorted ? (state.descending ? "↓" : "↑") : "")));
}

const plainTable = (label, className, head, rows) => el("div", { class: "table-wrap plain-wrap keep-scroll", tabindex: "0", role: "region", "aria-label": label },
  el("table", { class: `plain-table ${className}` }, el("caption", { class: "visually-hidden" }, label),
    el("thead", null, el("tr", null, head)), el("tbody", null, rows)));

const scoreTable = (entries) => plainTable("Scores by model", "score-table",
  [sortHeading("model", "Model"), ...MEASURES.map(([key, name]) => sortHeading(key, name))],
  entries.map(({ setup, label }) => el("tr", null, el("th", { scope: "row" }, label),
    MEASURES.map(([key]) => el("td", null, measureText(setup, key))))));

function heatmap(entries) {
  const [dimension, title] = GROUPINGS.find(([value]) => value === state.grouping);
  const ids = new Set(entries.map(({ setup }) => setup.id));
  const rows = data.breakdown.filter((row) => row.dimension === dimension && ids.has(row.setup));
  const values = unique(rows.map((row) => row.value)).sort(byValue);
  const cell = (setup, value) => {
    const row = rows.find((r) => r.setup === setup.id && r.value === value);
    if (!row) return el("td", null, "-");
    const share = Math.round((100 * row.right) / row.total);
    const bin = BINS.filter(([, from]) => share >= from).length;
    return el("td", { class: `heat-${bin}` }, el("span", { class: "heat-share" }, `${share}%`),
      el("span", { class: "heat-count" }, `${row.right}/${row.total}`));
  };
  return [
    el("div", { class: "compare-toolbar" },
      choice("grouping", "Group by", GROUPINGS, dimension),
      el("ul", { class: "legend" }, BINS.map(([text], index) => el("li", { class: "legend-item" },
        el("span", { class: `legend-swatch heat-${index + 1}`, "aria-hidden": "true" }), text)))),
    plainTable(`Accuracy by ${title.toLowerCase()}`, "heat-table",
      [el("th", { scope: "col" }, "Model"), ...values.map((value) => el("th", { scope: "col" }, value))],
      entries.map(({ setup, label }) => el("tr", null, el("th", { scope: "row" }, label), values.map((value) => cell(setup, value)))))];
}

function compareView() {
  const { setups } = compareSelection();
  if (!setups.length) return [filterBar(), data.setups.length ? el("p", { class: "empty-state" }, "No setups match these filters.") : noSetups()];
  const entries = sortEntries(compareEntries(setups));
  const heading = (text) => el("h3", { class: "section-title" }, text);
  return [filterBar(),
    heading("Accuracy vs latency"), scatter(entries),
    heading("Accuracy vs cost"), costChart(entries),
    heading("Scores"), scoreTable(entries),
    heading("By model size"), sizeChart(entries),
    heading("By case group"), heatmap(entries)];
}

function reply(item, entry, total) {
  const tone = TONES[entry.tone];
  const metric = (name, value) => value !== null && el("div", { class: "metric" }, el("dt", null, name), el("dd", null, value));
  return el("div", { class: "reply" },
    el("p", { class: "result-text" }, entry.sub ? `${entry.text} (${entry.sub})` : entry.text),
    el("div", { class: "result-meta" },
      el("span", { class: `status status-${tone.status}` }, tone.name),
      el("dl", { class: "result-metrics" },
        total > 1 && metric("Repeat", entry.repeat + 1),
        metric("Stated confidence", entry.confidence),
        metric("Time", seconds(entry.latencyMs))),
      entry.error && el("span", { class: "result-detail" }, entry.error)),
    entry.raw && el("pre", { class: "result-raw" }, entry.raw));
}

function caseView(item) {
  const position = data.cases.indexOf(item);
  const step = (offset, text) => {
    const other = data.cases[position + offset];
    return other ? hashLink(`case/${other.id}`, { class: "button" }, text) : el("span");
  };
  return [
    el("div", { class: "page-intro" },
      hashLink("", { class: "button button-text" }, "← Back to comparison"),
      el("h2", { class: "page-title case-title", tabindex: "-1" }, `"${item.utterance}"`),
      el("p", { class: "page-sub" },
        `${item.id}, screen ${item.screenId || item.screen}. Expected: ${item.expected.text}${item.expected.sub ? ` (${item.expected.sub})` : ""}.`,
        item.overrides.map((other) => ` Under ${modeLabel(other.condition).toLowerCase()}: ${other.text}${other.sub ? ` (${other.sub})` : ""}.`),
        item.noise !== "none" && ` Noise: ${item.noise}.`, item.review && " The label is debatable."),
      el("div", { class: "clip-tags" }, item.tags.map((tag) => el("span", { class: "tag" }, tag))),
      el("div", { class: "case-nav" }, step(-1, "Previous case"), step(1, "Next case"))),
    filterBar(),
    el("article", { class: "clip" },
      el("div", { class: "clip-left" },
        el("h3", { class: "results-heading" }, "Targets on screen"),
        el("ul", { class: "target-list" }, item.targets.map((target) => el("li", null,
          el("strong", null, target.name),
          target.context && el("span", { class: "muted" }, target.context),
          !target.inViewport && el("span", { class: "tag" }, "off screen"),
          target.expected && el("span", { class: "status status-ok" }, "expected"))))),
      el("div", { class: "clip-right" },
        el("h3", { class: "results-heading" }, "Answers"),
        !shownSetups().length && noSetups(),
        el("ul", { class: "results" }, shownSetups().map((setup) => {
          const result = item.results[setup.id];
          return el("li", { class: "result-row" },
            el("div", { class: "result-model" }, setupHead(setup)),
            el("div", null, result ? result.replies.map((entry) => reply(item, entry, result.replies.length))
              : el("p", { class: "muted" }, "Not run")));
        }))))];
}

function render(focus) {
  hideTooltip();
  app.querySelectorAll(".compare-wrap, .keep-scroll").forEach((box) => {
    state.boxes[box.getAttribute("aria-label")] = [box.scrollLeft, box.scrollTop];
  });
  const match = location.hash.match(/^#case\/(.+)$/);
  const item = match && data.cases.find((c) => c.id === decodeURIComponent(match[1]));
  const full = state.full && !item;
  document.documentElement.classList.toggle("is-full", full);
  const body = full ? [fullView()] : item ? caseView(item) : [
    el("div", { class: "page-intro" },
      el("h2", { class: "page-title", tabindex: "-1" }, "Compare"),
      el("p", { class: "page-sub" }, `${data.cases.length} cases, ${data.setups.length} setups. Synthetic cases under simulated conditions.`)),
    el("div", { class: "compare-views" },
      segmented("view", "View", [["compare", "Compare"], ["results", "Results"], ["metrics", "Metrics"]], state.view, (value) => { state.view = value; })),
    state.view === "compare" ? compareView() : state.view === "results" ? resultsView() : metricsView()];

  const header = !full && el("header", { class: "app-header" }, el("h1", { class: "wordmark" }, "Voice Command Eval"),
    el("span", { class: "header-note" }, `Generated ${data.generated}`));
  app.replaceChildren(...[header, body].flat(Infinity).filter(Boolean));
  // Scroll positions can only be set once the boxes are in the document.
  app.querySelectorAll(".compare-wrap, .keep-scroll").forEach((box) => {
    [box.scrollLeft, box.scrollTop] = state.boxes[box.getAttribute("aria-label")] ?? [0, 0];
    if (box.arrows) updateScroller(box);
  });
  if (focus) app.querySelector(focus)?.focus();
}

window.addEventListener("hashchange", () => {
  if (dialog.open) dialog.close();
  render(".page-title, .full-exit");
  window.scrollTo(0, location.hash.startsWith("#case/") ? 0 : state.scroll);
});
window.addEventListener("resize", updateScrollers);
// Captured, so that scrolling inside a chart hides it too.
window.addEventListener("scroll", hideTooltip, true);
document.addEventListener("fullscreenchange", () => { if (!document.fullscreenElement) leaveFull(); });
// Only for when the browser did not grant full screen; otherwise it handles Escape itself.
document.addEventListener("keydown", (event) => {
  if (event.key === "Escape" && !dialog.open && !document.fullscreenElement && document.documentElement.classList.contains("is-full")) leaveFull();
});
render();
document.fonts.ready.then(updateScrollers);
