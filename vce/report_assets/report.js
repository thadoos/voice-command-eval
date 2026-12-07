"use strict";
// Everything is built with createElement and text nodes: model output is untrusted.
const data = JSON.parse(document.getElementById("data").textContent);
const app = document.getElementById("app");
const state = { view: "results", filter: "all", tag: "", hidden: new Set(), scroll: 0 };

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
  ["scored", "Replies scored"],
  ["errors", "Failed calls"],
  ["stale", "Out of date (case edited)"],
  ["missing", "Cases not run"],
];
const DIMENSIONS = [["route", "route"], ["kind", "target kind"], ["screen_type", "screen type"], ["tag", "tag"], ["set", "set"]];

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

const shownSetups = () => data.setups.filter((setup) => !state.hidden.has(setup.id));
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

function setupPicks() {
  if (data.setups.length < 2) return null;
  return el("div", { class: "setup-picks", role: "group", "aria-label": "Setups to show" }, data.setups.map((setup) =>
    el("button", { type: "button", class: "mb-pick", "data-setup": setup.id, "aria-pressed": String(!state.hidden.has(setup.id)),
      onclick: () => {
        if (!state.hidden.delete(setup.id)) state.hidden.add(setup.id);
        render(`button[data-setup="${setup.id}"]`);
      } },
      el("span", { class: "mb-check", "aria-hidden": "true" }), el("span", null, setup.label))));
}

function visibleCases(setups) {
  return data.cases.filter((item) => {
    if (state.tag && !item.tags.includes(state.tag)) return false;
    const results = setups.map((setup) => item.results[setup.id]).filter(Boolean);
    if (state.filter === "misses") return results.some((result) => result.tone !== "right" || result.right < result.total);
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
  const stats = [`${count(m.false_activation)} wrongly ran`, `${count(m.missed_command)} missed`,
    `${count(m.wrong_target)} wrong target`, m.latency_p50_ms === null ? null : `${seconds(m.latency_p50_ms)} typical`];
  return el("th", { scope: "col", class: best ? "col-model is-best" : "col-model" },
    el("span", { class: "model-head-name" }, setup.label),
    el("span", { class: "model-head-sub" }, `${setup.hardware}, ${setup.prompt}`),
    el("span", { class: "model-head-totals" },
      el("span", { class: "model-head-mean" }, percent(setup.accuracyValue),
        el("span", { class: "model-head-mean-label" }, " correct")),
      best && el("span", { class: "best-badge" }, "Best", el("span", { class: "visually-hidden" }, " (most correct)"))),
    el("span", { class: "model-head-stats" }, stats.filter(Boolean).map((text) => el("span", { class: "model-head-stat" }, text))),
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

function openCase(id) {
  state.scroll = window.scrollY;
  location.hash = `case/${id}`;
}

function resultsView() {
  const setups = shownSetups();
  const complete = setups.filter((setup) => setup.complete && setup.accuracyValue !== null);
  const top = Math.max(...complete.map((setup) => setup.accuracyValue));
  const isBest = (setup) => complete.length > 1 && complete.includes(setup) && setup.accuracyValue === top;
  const cases = visibleCases(setups);
  const tags = [...new Set(data.cases.flatMap((item) => item.tags))].sort();

  const toolbar = el("div", { class: "compare-toolbar" },
    el("div", { class: "toolbar-group" },
      segmented("filter", "Cases to show", [["all", "All"], ["misses", "Misses"], ["disagreements", "Disagreements"]],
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

  if (!setups.length) return [toolbar, setupPicks(), el("p", { class: "empty-state" }, "No setups are shown. Pick one above.")];

  const table = el("table", { class: "compare-table" },
    el("caption", { class: "visually-hidden" }, "Each setup's answer to each case"),
    el("thead", null, el("tr", null, el("th", { scope: "col", class: "col-clip" }, "Case"),
      setups.map((setup) => modelHead(setup, isBest(setup))))),
    el("tbody", null, cases.map((item) =>
      el("tr", { class: "compare-row", onclick: (event) => { if (!event.target.closest("a")) openCase(item.id); } },
        el("th", { scope: "row", class: "col-clip" },
          el("a", { class: "clip-link", href: `#case/${item.id}`, onclick: () => { state.scroll = window.scrollY; } },
            `"${item.utterance}"`),
          el("span", { class: "clip-duration" },
            `Expected: ${item.expected.text}${item.expected.sub ? ` (${item.expected.sub})` : ""}`),
          el("span", { class: "clip-tags" }, el("span", { class: "tag" }, item.screen),
            item.review && el("span", { class: "tag" }, "debatable label"))),
        setups.map((setup) => resultCell(item.results[setup.id]))))));

  return [toolbar, setupPicks(),
    cases.length === 0 && el("p", { class: "empty-state" }, "No cases match these filters."),
    el("div", { class: "table-wrap compare-wrap", tabindex: "0", role: "region", "aria-label": "Results by case" }, table)];
}

function metricsTable(label, first, rows) {
  const setups = shownSetups();
  return el("div", { class: "table-wrap compare-wrap", tabindex: "0", role: "region", "aria-label": label },
    el("table", { class: "compare-table metrics-table" },
      el("caption", { class: "visually-hidden" }, label),
      el("thead", null, el("tr", null, el("th", { scope: "col", class: "col-clip" }, first),
        setups.map((setup) => el("th", { scope: "col", class: "col-model" }, el("span", { class: "model-head-name" }, setup.label))))),
      el("tbody", null, rows.map(([name, cell]) => el("tr", null,
        el("th", { scope: "row", class: "col-clip" }, name),
        setups.map((setup) => el("td", null, cell(setup))))))));
}

function metricsView() {
  const tables = DIMENSIONS.map(([dimension, title]) => {
    const rows = data.breakdown.filter((row) => row.dimension === dimension);
    const values = [...new Set(rows.map((row) => row.value))].sort();
    return [el("h3", { class: "section-title" }, `Correct by ${title}`),
      metricsTable(`Correct by ${title}`, title[0].toUpperCase() + title.slice(1), values.map((value) => [value, (setup) => {
        const row = rows.find((r) => r.setup === setup.id && r.value === value);
        return row ? `${row.right}/${row.total} (${percent(row.right / row.total)})` : "-";
      }]))];
  });
  return [setupPicks(),
    metricsTable("All scores", "Score", METRIC_ROWS.map(([key, name]) => [name, (setup) => setup.metrics[key] ?? "-"])),
    tables];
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
    return other ? el("a", { class: "button", href: `#case/${other.id}` }, text) : el("span");
  };
  return [
    el("div", { class: "page-intro" },
      el("a", { class: "button button-text", href: "#" }, "← Back to comparison"),
      el("h2", { class: "page-title case-title", tabindex: "-1" }, `"${item.utterance}"`),
      el("p", { class: "page-sub" },
        `${item.id}, ${item.screen}. Expected: ${item.expected.text}${item.expected.sub ? ` (${item.expected.sub})` : ""}.`,
        item.noise !== "none" && ` Noise: ${item.noise}.`, item.review && " The label is debatable."),
      el("div", { class: "clip-tags" }, item.tags.map((tag) => el("span", { class: "tag" }, tag))),
      el("div", { class: "case-nav" }, step(-1, "Previous case"), step(1, "Next case"))),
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
        el("ul", { class: "results" }, shownSetups().map((setup) => {
          const result = item.results[setup.id];
          return el("li", { class: "result-row" },
            el("div", { class: "result-model" },
              el("span", { class: "result-label" }, setup.label),
              el("span", { class: "result-backend" }, setup.prompt)),
            el("div", null, result ? result.replies.map((entry) => reply(item, entry, result.replies.length))
              : el("p", { class: "muted" }, "Not run")));
        }))))];
}

function render(focus) {
  const match = location.hash.match(/^#case\/(.+)$/);
  const item = match && data.cases.find((c) => c.id === decodeURIComponent(match[1]));
  const body = item ? caseView(item) : [
    el("div", { class: "page-intro" },
      el("h2", { class: "page-title", tabindex: "-1" }, "Compare"),
      el("p", { class: "page-sub" }, `${data.cases.length} cases, ${data.setups.length} setups. Synthetic cases under simulated conditions.`)),
    el("div", { class: "compare-views" },
      segmented("view", "View", [["results", "Results"], ["metrics", "Metrics"]], state.view, (value) => { state.view = value; })),
    state.view === "results" ? resultsView() : metricsView()];

  app.replaceChildren(
    el("header", { class: "app-header" }, el("h1", { class: "wordmark" }, "Voice Command Eval"),
      el("span", { class: "header-note" }, `Generated ${data.generated}`)),
    ...body.flat(Infinity).filter(Boolean));
  if (focus) app.querySelector(focus)?.focus();
}

window.addEventListener("hashchange", () => {
  render(".page-title");
  window.scrollTo(0, location.hash.startsWith("#case/") ? 0 : state.scroll);
});
render();
