/**
 * Geography menu. The server-rendered page is the default county
 * (Orange County on this site). Choosing another place fills the same
 * indicators from assets/geographies.json: latest year, and New York State
 * excluding NYC when that figure was in the extract.
 *
 * The published county numbers are restored when the menu returns to the
 * default. They are not replaced by the statewide file.
 */

const STORAGE_KEY = "cha-geography";

function formatNumber(value) {
  if (value === null || value === undefined || value === "") return null;
  const n = Number(value);
  if (Number.isNaN(n)) return null;
  if (Math.abs(n - Math.round(n)) < 1e-9) {
    return Math.round(n).toLocaleString("en-US");
  }
  return n.toLocaleString("en-US", { minimumFractionDigits: 1, maximumFractionDigits: 1 });
}

function withUnit(shown, unit) {
  if (!shown || shown === "Suppressed" || shown === "Not available" || shown === "Not reported") {
    return shown;
  }
  return unit ? `${shown} ${unit}` : shown;
}

function difference(county, other) {
  if (county === null || county === undefined || other === null || other === undefined) {
    return "No comparison reported";
  }
  const delta = Number(county) - Number(other);
  const shown = formatNumber(Math.abs(delta));
  if (shown === null || shown === "0") return "About the same";
  return delta > 0 ? `${shown} higher` : `${shown} lower`;
}

function sentence(diff, label) {
  if (diff === "Not available") return "The county number is suppressed and is not compared.";
  if (diff === "About the same") return `About the same as ${label}.`;
  if (diff === "No comparison reported") return "No comparison was reported for this indicator.";
  return `${diff} than ${label}.`;
}

function setText(root, role, text) {
  root.querySelectorAll(`[data-cha-role="${role}"]`).forEach((node) => {
    node.textContent = text;
  });
}

function setBadge(root, label, reason) {
  const badge = root.querySelector(".cha-badge");
  if (!badge) return;
  const slug = {
    Reportable: "reportable",
    Caution: "caution",
    Suppress: "suppress",
    "Not assessed": "unknown",
  }[label] || "unknown";
  badge.className = `cha-badge cha-badge-${slug}`;
  badge.textContent = label;
  const reasonNode = root.querySelector(".cha-reliability-reason");
  if (reasonNode) reasonNode.textContent = reason || "";
}

const snapshots = new Map();

function snapshot() {
  document.querySelectorAll("[data-cha-indicator]").forEach((node) => {
    snapshots.set(node, node.innerHTML);
  });
}

function restore(node) {
  const html = snapshots.get(node);
  if (html != null) node.innerHTML = html;
}

function updateBar(node, role, label, text, value, peak) {
  const name = node.querySelector(`[data-cha-role="${role}"]`);
  if (!name) return;
  name.textContent = label;
  const row = name.closest(".cha-bar-row");
  if (!row) return;
  const valueNode = row.querySelector(`[data-cha-role="${role}-value"]`);
  if (valueNode) valueNode.textContent = text;
  const fill = row.querySelector(".cha-bar-fill");
  if (fill && value != null && peak) {
    fill.style.width = `${(Math.max(0, Number(value)) / peak) * 100}%`;
  }
}

async function patchPlot(node, place, placeValue, comparisonLabel, comparisonValue, year, unit) {
  const host = node.querySelector(".cha-plot");
  if (!host) return;
  if (placeValue == null) {
    if (host.dataset.chaDrawn && window.Plotly) {
      window.Plotly.purge(host);
      delete host.dataset.chaDrawn;
    }
    host.removeAttribute("data-cha-plotly");
    host.innerHTML = (
      '<div class="cha-suppressed" role="note"><p><strong>Suppressed.</strong> '
      + "The number is withheld. It is not zero.</p></div>"
    );
    return;
  }
  if (!host.hasAttribute("data-cha-plotly-original") && host.hasAttribute("data-cha-plotly")) {
    host.setAttribute("data-cha-plotly-original", host.getAttribute("data-cha-plotly"));
  }
  const raw = host.getAttribute("data-cha-plotly-original");
  if (!raw) return;
  let spec;
  try {
    spec = JSON.parse(raw);
  } catch (error) {
    return;
  }
  const trace = (spec.data || [])[0];
  if (!trace) return;
  const labels = [place];
  const values = [placeValue];
  const texts = [formatNumber(placeValue)];
  const series = ["a"];
  const placeShown = withUnit(formatNumber(placeValue), unit);
  let phrase = "No comparison reported";
  if (comparisonValue != null) {
    labels.push(comparisonLabel);
    values.push(comparisonValue);
    texts.push(formatNumber(comparisonValue));
    series.push("b");
    const otherShown = withUnit(formatNumber(comparisonValue), unit);
    phrase = `${place} ${placeShown} compared with ${comparisonLabel} ${otherShown}`;
  }
  trace.y = labels;
  trace.x = values;
  trace.text = texts;
  trace.meta = Object.assign({}, trace.meta || {}, { series });
  trace.customdata = labels.map((_label, index) => [
    index === 0 ? placeShown : withUnit(formatNumber(comparisonValue), unit),
    phrase,
    year || "Not reported",
    series[index] === "b" ? "striped bar" : "solid bar",
    "Not assessed",
  ]);
  host.setAttribute("data-cha-plotly", JSON.stringify(spec));
  const charts = await import("./cha-charts.js");
  charts.repaint(host);
}

function paintIndicator(node, place, comparisonLabel, found) {
  const entry = found && found.row;
  const unit = (found && found.unit) || node.getAttribute("data-cha-unit") || "";
  setText(node, "place", place);
  setText(node, "place-label", place);
  if (!entry) {
    setText(node, "value", "Not reported");
    setText(node, "place-value", "Not reported");
    setText(node, "year", "Not reported");
    setText(node, "comparison-value", "Not reported");
    setText(node, "difference", "No comparison reported");
    setText(node, "delta", `Not reported for ${place}.`);
    setText(node, "readout", `Not reported for ${place}.`);
    updateBar(node, "bar-place", place, "Not reported", null, 1);
    return;
  }
  if (entry.s) {
    setText(node, "value", "Suppressed");
    setText(node, "place-value", "Suppressed");
    setText(node, "year", entry.y || "Not reported");
    setText(node, "comparison-value", "Not reported");
    setText(node, "difference", "Not available");
    const line = "The county number is suppressed and is not compared.";
    setText(node, "delta", line);
    setText(node, "readout", line);
    setBadge(node, "Suppress", "The count is too small to show.");
    updateBar(node, "bar-place", place, "Suppressed", null, 1);
    patchPlot(node, place, null, comparisonLabel, null, entry.y, unit);
    return;
  }
  const placeShown = entry.v == null ? "Not available" : formatNumber(entry.v);
  const compShown = entry.c == null ? null : formatNumber(entry.c);
  setText(node, "value", placeShown);
  setText(node, "place-value", withUnit(placeShown, unit));
  setText(node, "year", entry.y || "Not reported");
  if (entry.c == null) {
    setText(node, "comparison-value", "Not reported");
    setText(node, "difference", "No comparison reported");
    setText(node, "delta", "No comparison was reported for this indicator.");
    setText(node, "readout", "No comparison was reported for this indicator.");
  } else {
    const diff = difference(entry.v, entry.c);
    const line = sentence(diff, comparisonLabel);
    setText(node, "comparison-label", comparisonLabel);
    setText(node, "comparison-value", withUnit(compShown, unit));
    setText(node, "bar-comparison", comparisonLabel);
    setText(node, "difference", diff);
    setText(node, "delta", line);
    setText(node, "readout", line);
  }
  setBadge(
    node,
    "Not assessed",
    "No event count, standard error, or confidence interval was available to rate this estimate.",
  );
  const peak = Math.max(Math.abs(Number(entry.v) || 0), Math.abs(Number(entry.c) || 0), 1);
  updateBar(node, "bar-place", place, placeShown, entry.v, peak);
  if (entry.c != null) updateBar(node, "bar-comparison", comparisonLabel, compShown, entry.c, peak);
  patchPlot(node, place, entry.v, comparisonLabel, entry.c, entry.y, unit);
}

function rowFor(payload, key, place) {
  const bucket = payload.indicators && payload.indicators[key];
  if (!bucket) return { unit: "", row: null };
  return { unit: bucket.u || "", row: (bucket.rows && bucket.rows[place]) || null };
}

async function repaintCharts() {
  const charts = await import("./cha-charts.js");
  charts.repaint();
}

function apply(payload, place, repaint) {
  const isDefault = place === payload.default_geography;
  const note = document.querySelector("[data-cha-geo-note]");
  if (note) {
    note.textContent = isDefault
      ? `Showing ${place}. These are the published indicators for this county. Each figure is the latest year.`
      : `Showing ${place}. Each figure is the latest year. Where the file has it, the striped bar is ${payload.comparison_label}.`;
  }
  document.querySelectorAll("[data-cha-indicator]").forEach((node) => {
    if (isDefault) restore(node);
    else paintIndicator(node, place, payload.comparison_label, rowFor(payload, node.getAttribute("data-cha-indicator"), place));
  });
  if (repaint && isDefault) repaintCharts();
}

async function loadPayload() {
  const offset = document.querySelector('meta[name="quarto:offset"]')?.getAttribute("content") || "";
  const url = new URL(`${offset}assets/geographies.json`, document.baseURI);
  const response = await fetch(url.href);
  if (!response.ok) return null;
  return response.json();
}

export async function initGeography() {
  snapshot();
  const select = document.querySelector("[data-cha-geo] select");
  if (!select) return;
  let payload;
  try {
    payload = await loadPayload();
  } catch (error) {
    return;
  }
  if (!payload || !payload.default_geography) return;
  select.addEventListener("change", () => {
    try {
      sessionStorage.setItem(STORAGE_KEY, select.value);
    } catch (error) {
      /* private mode */
    }
    apply(payload, select.value, true);
  });
  let stored = "";
  try {
    stored = sessionStorage.getItem(STORAGE_KEY) || "";
  } catch (error) {
    stored = "";
  }
  const known = [...select.options].some((option) => option.value === stored);
  if (stored && stored !== payload.default_geography && known) {
    select.value = stored;
    apply(payload, stored, false);
  }
}
