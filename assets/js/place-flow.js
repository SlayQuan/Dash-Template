/**
 * Pick a place, show a short loading step tied to the fetch, then the
 * precomputed dashboard. Deep links use ?place=orange-county. A place
 * already in sessionStorage skips the loading page.
 *
 * The Next button's state machine is ported from
 * https://www.interior.dev/docs/loading-button (MIT).
 * The search box follows the ARIA combobox pattern.
 */

const CACHE_PREFIX = "cha-place-v2:";
const CELL = { type: "spring", stiffness: 520, damping: 34, mass: 0.45 };
const CROSSFADE = { type: "spring", stiffness: 260, damping: 34, mass: 0.8 };
const INSTANT = { duration: 0 };
const SLUG = /^[a-z0-9]+(?:-[a-z0-9]+)*$/;

const ICONS = {
  pending: `<svg width="12" height="12" viewBox="0 0 12 12" fill="none" aria-hidden="true"><circle cx="6" cy="6" r="4.5" stroke="currentColor" stroke-width="1.5" stroke-opacity="0.22"/><path d="M10.5 6A4.5 4.5 0 0 0 6 1.5" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"/></svg>`,
  success: `<svg width="12" height="12" viewBox="0 0 12 12" fill="none" aria-hidden="true"><path d="M2.6 6.3 4.9 8.6 9.4 3.6" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"/></svg>`,
  error: `<svg width="12" height="12" viewBox="0 0 12 12" fill="none" aria-hidden="true"><path d="M6 2.9v3.5" stroke="currentColor" stroke-width="1.7" stroke-linecap="round"/><path d="M6 9.05h.01" stroke="currentColor" stroke-width="1.9" stroke-linecap="round"/></svg>`,
};

function asset(path) {
  const offset = document.querySelector('meta[name="quarto:offset"]')?.getAttribute("content") || "";
  return new URL(offset + path, document.baseURI).href;
}

function slugOk(value) {
  return SLUG.test(value || "");
}

function readCache(slug) {
  try {
    const text = sessionStorage.getItem(CACHE_PREFIX + slug);
    if (!text) return null;
    const payload = JSON.parse(text);
    return payload && payload.slug === slug ? payload : null;
  } catch (error) {
    return null;
  }
}

function writeCache(slug, payload) {
  try {
    sessionStorage.setItem(CACHE_PREFIX + slug, JSON.stringify(payload));
  } catch (error) {
    /* private mode or a full store */
  }
}

function formatNumber(value) {
  if (value === null || value === undefined || value === "") return null;
  const n = Number(value);
  if (Number.isNaN(n)) return null;
  if (Math.abs(n - Math.round(n)) < 1e-9) return Math.round(n).toLocaleString("en-US");
  return n.toLocaleString("en-US", { minimumFractionDigits: 1, maximumFractionDigits: 1 });
}

function withUnit(shown, unit) {
  if (!shown || shown === "Suppressed" || shown === "Not available") return shown;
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
  if (diff === "Not available") return "The number is suppressed and is not compared.";
  if (diff === "About the same") return `About the same as ${label}.`;
  if (diff === "No comparison reported") return "No comparison was reported for this indicator.";
  return `${diff} than ${label}.`;
}

function latest(points) {
  return points && points.length ? points[points.length - 1] : null;
}

function comparisonLabel(payload, point) {
  if (!point || point[3] === null || point[3] === undefined) return payload.comparison;
  return point[5] ? "New York State" : payload.comparison;
}

function el(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text != null) node.textContent = text;
  return node;
}

function fallbackAnimate(node, keyframes) {
  if (keyframes.opacity != null) node.style.opacity = String(keyframes.opacity);
  if (keyframes.filter != null) node.style.filter = keyframes.filter;
  if (keyframes.y != null) node.style.transform = `translateY(${keyframes.y}px)`;
  return { finished: Promise.resolve(), stop() {} };
}

async function motionAnimate() {
  const load = import("https://cdn.jsdelivr.net/npm/motion@14/+esm")
    .then((motion) => motion.animate)
    .catch(() => fallbackAnimate);
  const timed = new Promise((resolve) => {
    setTimeout(() => resolve(fallbackAnimate), 1200);
  });
  return Promise.race([load, timed]);
}

function loadingButton(button, { action, animate, pendingLabel, successLabel, errorLabel, resetAfter = 1400 }) {
  /* Ported from https://www.interior.dev/docs/loading-button (MIT) */
  const reduced = window.matchMedia("(prefers-reduced-motion: reduce)");
  const texts = {
    idle: "Next",
    pending: pendingLabel,
    success: successLabel,
    error: errorLabel,
  };
  button.type = "button";
  button.textContent = "";
  button.classList.add("ix-loading-btn");
  const stack = el("span", "ix-stack");
  stack.setAttribute("aria-hidden", "true");
  const faces = {};
  for (const key of ["idle", "pending", "success", "error"]) {
    const face = el("span", "ix-face");
    face.dataset.face = key;
    if (ICONS[key]) face.insertAdjacentHTML("beforeend", ICONS[key]);
    face.append(document.createTextNode(texts[key]));
    stack.append(face);
    faces[key] = face;
  }
  button.append(stack);
  const live = el("span", "visually-hidden");
  live.setAttribute("role", "status");
  live.setAttribute("aria-live", "polite");
  button.after(live);
  const spinner = faces.pending.querySelector("svg");
  let status = "idle";
  let runId = 0;
  let timer = null;

  function show(next, transition) {
    status = next;
    const t = transition || (reduced.matches ? INSTANT : CROSSFADE);
    for (const [key, face] of Object.entries(faces)) {
      animate(
        face,
        key === next
          ? { opacity: 1, y: 0, filter: "blur(0px)" }
          : { opacity: 0, y: 3, filter: "blur(3px)" },
        t,
      );
    }
    button.setAttribute("aria-label", texts[next]);
    if (next === "pending") button.setAttribute("aria-busy", "true");
    else button.removeAttribute("aria-busy");
    if (spinner) spinner.classList.toggle("ix-spin", next === "pending" && !reduced.matches);
    live.textContent = next === "success" ? successLabel : next === "error" ? errorLabel : "";
  }

  function run() {
    if (button.disabled || status === "pending") return;
    clearTimeout(timer);
    const id = ++runId;
    show("pending");
    const settle = (next) => {
      if (id !== runId) return;
      show(next);
      timer = setTimeout(() => { if (id === runId) show("idle"); }, resetAfter);
    };
    Promise.resolve()
      .then(() => action())
      .then(() => settle("success"), () => settle("error"));
  }

  const pressDown = () => {
    if (button.disabled || status === "pending" || reduced.matches) return;
    animate(button, { y: 1 }, CELL);
  };
  const pressUp = () => animate(button, { y: 0 }, reduced.matches ? INSTANT : CELL);
  button.addEventListener("pointerdown", pressDown);
  for (const type of ["pointerup", "pointerleave", "pointercancel", "lostpointercapture"]) {
    button.addEventListener(type, pressUp);
  }
  window.addEventListener("blur", pressUp);
  button.addEventListener("click", (event) => {
    if (button.disabled || status === "pending") {
      event.preventDefault();
      return;
    }
    run();
  });
  show("idle", INSTANT);
}

export async function initPlaceFlow() {
  const root = document.querySelector("[data-cha-flow]");
  if (!root || root.dataset.chaReady === "1") return;
  root.dataset.chaReady = "1";

  const pages = {
    pick: root.querySelector('[data-cha-page="pick"]'),
    loading: root.querySelector('[data-cha-page="loading"]'),
    dashboard: root.querySelector('[data-cha-page="dashboard"]'),
  };
  const input = root.querySelector("#cha-place-search");
  const list = root.querySelector("#cha-place-list");
  const select = root.querySelector("#cha-place-select");
  const next = root.querySelector("#cha-place-next");
  const form = root.querySelector("[data-cha-place-form]");
  const status = root.querySelector("#cha-place-status");
  const error = root.querySelector("[data-cha-place-error]");
  const loadingStatus = root.querySelector("#cha-loading-status");
  const loadingTitle = root.querySelector("#cha-loading-title");
  const baseTitle = document.title;
  let places = [];
  let dropdown = { all: [], county: [], region: [] };
  let shown = [];
  let active = -1;
  let selected = null;
  let open = false;

  function show(name) {
    document.documentElement.removeAttribute("data-cha-boot");
    for (const [key, node] of Object.entries(pages)) {
      const on = key === name;
      node.hidden = !on;
      if (on) node.removeAttribute("inert");
      else node.setAttribute("inert", "");
    }
  }

  function setStep(id) {
    const order = ["pull", "charts", "glance"];
    const labels = {
      pull: "Pulling indicators…",
      charts: "Building charts…",
      glance: "Writing at-a-glance…",
    };
    const index = order.indexOf(id);
    order.forEach((step, stepIndex) => {
      const item = root.querySelector(`[data-step="${step}"]`);
      const mark = item.querySelector("[data-mark]");
      if (stepIndex < index) {
        item.removeAttribute("aria-current");
        mark.textContent = "Done. ";
      } else if (stepIndex === index) {
        item.setAttribute("aria-current", "step");
        mark.textContent = "Current. ";
      } else {
        item.removeAttribute("aria-current");
        mark.textContent = "";
      }
    });
    loadingStatus.textContent = labels[id];
  }

  function focusHeading(node) {
    if (!node) return;
    node.tabIndex = -1;
    node.focus({ preventScroll: true });
    const page = node.closest("[data-cha-page]") || node;
    page.scrollIntoView({ block: "start" });
  }

  function setError(message) {
    if (!message) {
      error.hidden = true;
      error.textContent = "";
      return;
    }
    error.hidden = false;
    error.textContent = message;
  }

  function kindFilter() {
    return root.querySelector('input[name="cha-place-kind"]:checked')?.value || "all";
  }

  function placeForSlug(slug) {
    return places.find((place) => place.slug === slug || (place.aliases || []).includes(slug)) || null;
  }

  function searchText(place) {
    return [place.name, place.slug, ...(place.aliases || []), ...(place.spellings || [])]
      .join("\n")
      .toLowerCase();
  }

  function filtered() {
    const kind = kindFilter();
    const query = input.value.trim().toLowerCase();
    return places.filter((place) => {
      if (kind !== "all" && place.kind !== kind) return false;
      if (!query) return true;
      return searchText(place).includes(query);
    });
  }

  function closeList() {
    open = false;
    list.hidden = true;
    input.setAttribute("aria-expanded", "false");
    input.setAttribute("aria-activedescendant", "");
    active = -1;
  }

  function paintActive() {
    [...list.children].forEach((option, index) => {
      option.classList.toggle("cha-place-active", index === active);
    });
    const option = list.children[active];
    input.setAttribute("aria-activedescendant", option ? option.id : "");
    if (option) option.scrollIntoView({ block: "nearest" });
  }

  function openList() {
    open = true;
    list.hidden = false;
    input.setAttribute("aria-expanded", "true");
    if (active < 0 && shown.length) active = 0;
    paintActive();
  }

  function renderList() {
    const previous = status.textContent;
    shown = filtered();
    list.replaceChildren();
    shown.forEach((place, index) => {
      const option = el("li", "cha-place-option");
      option.id = `cha-place-opt-${index}`;
      option.setAttribute("role", "option");
      option.setAttribute("aria-selected", selected && selected.slug === place.slug ? "true" : "false");
      option.append(el("span", "", place.name));
      option.append(el("span", "cha-place-kind", place.kind === "region" ? "Region" : "County"));
      option.addEventListener("mousedown", (event) => event.preventDefault());
      option.addEventListener("click", () => choose(place));
      list.append(option);
    });
    if (active >= shown.length) active = shown.length - 1;
    if (open) paintActive();
    const nextStatus = shown.length === 0 ? "No matching places." : "";
    if (nextStatus !== previous) status.textContent = nextStatus;
  }

  function placeOption(place) {
    const node = document.createElement("option");
    node.value = place.slug;
    node.textContent = place.name;
    return node;
  }

  function renderSelect() {
    if (!select) return;
    const kind = kindFilter();
    const previous = selected ? selected.slug : select.value;
    select.replaceChildren();
    const blank = document.createElement("option");
    blank.value = "";
    blank.textContent = "Choose a place";
    select.append(blank);
    const model = dropdown[kind];
    if (kind === "all" && Array.isArray(model) && model.some((group) => group && group.options)) {
      model.forEach((group) => {
        const box = document.createElement("optgroup");
        box.label = group.label || "Other";
        (group.options || []).forEach((place) => box.append(placeOption(place)));
        select.append(box);
      });
    } else if (Array.isArray(model) && model.length && !model[0].options) {
      model.forEach((place) => select.append(placeOption(place)));
    } else {
      filtered().forEach((place) => select.append(placeOption(place)));
    }
    const allowed = previous && [...select.options].some((option) => option.value === previous);
    select.value = allowed ? previous : "";
    if (previous && !allowed) {
      selected = null;
      next.disabled = true;
      if (input.value && !filtered().some((place) => place.name === input.value)) input.value = "";
    }
  }

  function choose(place) {
    selected = place;
    input.value = place.name;
    next.disabled = false;
    setError("");
    if (select && [...select.options].some((option) => option.value === place.slug)) {
      select.value = place.slug;
    }
    renderList();
    closeList();
  }

  function syncTyped() {
    const query = input.value.trim().toLowerCase();
    const exact = places.filter((place) => {
      if (kindFilter() !== "all" && place.kind !== kindFilter()) return false;
      const names = [place.name, ...(place.spellings || [])].map((name) => name.toLowerCase());
      return names.includes(query);
    });
    if (exact.length === 1) {
      selected = exact[0];
      next.disabled = false;
    } else if (!selected || selected.name !== input.value) {
      selected = null;
      next.disabled = true;
    }
    if (select) {
      const slug = selected ? selected.slug : "";
      const allowed = slug && [...select.options].some((option) => option.value === slug);
      select.value = allowed ? slug : "";
    }
  }

  function move(delta) {
    if (!shown.length) return;
    if (!open) openList();
    if (active < 0) active = 0;
    else active = (active + delta + shown.length) % shown.length;
    paintActive();
  }

  input.addEventListener("input", () => {
    syncTyped();
    renderList();
    openList();
  });
  input.addEventListener("focus", () => {
    if (!input.value.trim()) return;
    renderList();
    openList();
  });
  input.addEventListener("keydown", (event) => {
    if (event.key === "ArrowDown") {
      event.preventDefault();
      move(1);
    } else if (event.key === "ArrowUp") {
      event.preventDefault();
      move(-1);
    } else if (event.key === "Home" && open) {
      event.preventDefault();
      active = 0;
      paintActive();
    } else if (event.key === "End" && open) {
      event.preventDefault();
      active = shown.length - 1;
      paintActive();
    } else if (event.key === "Escape") {
      closeList();
    } else if (event.key === "Enter") {
      event.preventDefault();
      if (open && active >= 0 && shown[active]) choose(shown[active]);
      else if (selected) next.click();
    }
  });
  root.querySelectorAll('input[name="cha-place-kind"]').forEach((radio) => {
    radio.addEventListener("change", () => {
      renderSelect();
      syncTyped();
      renderList();
    });
  });
  if (select) {
    select.addEventListener("change", () => {
      const slug = select.value;
      if (!slug) {
        selected = null;
        next.disabled = true;
        input.value = "";
        renderList();
        closeList();
        return;
      }
      const place = places.find((item) => item.slug === slug);
      if (place) choose(place);
    });
  }
  document.addEventListener("click", (event) => {
    if (!root.querySelector(".cha-combo").contains(event.target)) closeList();
  });
  form.addEventListener("submit", (event) => event.preventDefault());

  function bars(place, label, point, unit) {
    const wrap = el("div", "cha-bars");
    if (!point || point[4]) {
      const note = el("div", "cha-suppressed");
      note.setAttribute("role", "note");
      note.append(el("p", "", "Suppressed. The number is withheld. It is not zero."));
      return note;
    }
    if (point[2] === null) {
      const note = el("div", "cha-suppressed");
      note.setAttribute("role", "note");
      note.append(el("p", "", "Not available. This estimate was not published."));
      return note;
    }
    const rows = [{ name: place, value: point[2], pattern: "solid" }];
    if (point[3] !== null && point[3] !== undefined) {
      rows.push({ name: label, value: point[3], pattern: "stripe" });
    }
    const peak = Math.max(...rows.map((row) => Math.max(0, Number(row.value))), 1);
    rows.forEach((row) => {
      const line = el("div", "cha-bar-row");
      line.append(el("span", "cha-bar-name", row.name));
      const track = el("span", "cha-bar-track");
      track.setAttribute("aria-hidden", "true");
      const fill = el("span", `cha-bar-fill ${row.pattern === "stripe" ? "cha-fill-stripe" : "cha-fill-solid"}`);
      fill.style.width = `${(Math.max(0, Number(row.value)) / peak) * 100}%`;
      track.append(fill);
      line.append(track);
      line.append(el("span", "cha-bar-value", formatNumber(row.value)));
      wrap.append(line);
    });
    if (unit) wrap.append(el("p", "cha-axis", unit));
    return wrap;
  }

  function legend(place, label, point) {
    const items = [place];
    if (point && point[3] !== null && point[3] !== undefined && !point[4]) items.push(label);
    const listNode = el("ul", "cha-legend");
    items.forEach((name, index) => {
      const item = el("li");
      const swatch = el("span", `cha-swatch ${index === 0 ? "cha-swatch-solid" : "cha-swatch-stripe"}`);
      swatch.setAttribute("aria-hidden", "true");
      item.append(swatch, document.createTextNode(`${name} (${index === 0 ? "solid bar" : "striped bar"})`));
      listNode.append(item);
    });
    return listNode;
  }

  function yearsTable(place, payload, indicator) {
    const wrap = el("div", "cha-table-wrap");
    wrap.tabIndex = 0;
    wrap.setAttribute("role", "region");
    wrap.setAttribute("aria-label", `${indicator.name} all years`);
    const table = el("table", "cha-table");
    const caption = el("caption", "", `All years. ${indicator.name}`);
    const head = el("thead");
    const headRow = el("tr");
    const latestPoint = latest(indicator.points);
    const label = comparisonLabel(payload, latestPoint);
    ["Year", place, label].forEach((text) => headRow.append(el("th", "", text)));
    headRow.querySelectorAll("th").forEach((cell) => cell.scope = "col");
    head.append(headRow);
    const body = el("tbody");
    indicator.points.forEach((point) => {
      const row = el("tr");
      const year = el("th", "", point[1] || "Not reported");
      year.scope = "row";
      row.append(year);
      const placeCell = point[4] ? "Suppressed" : (formatNumber(point[2]) || "Not available");
      const compCell = point[3] === null || point[3] === undefined ? "Not reported" : formatNumber(point[3]);
      row.append(el("td", "", withUnit(placeCell, indicator.unit)));
      row.append(el("td", "", point[3] === null || point[3] === undefined ? compCell : withUnit(compCell, indicator.unit)));
      body.append(row);
    });
    table.append(caption, head, body);
    wrap.append(table);
    return wrap;
  }

  function reliabilityBadge(indicator, point) {
    const suppressed = Boolean(point && point[4]);
    const label = suppressed ? "Suppress" : (indicator.reliability || "Not assessed");
    const slug = {
      Reportable: "reportable",
      Caution: "caution",
      Suppress: "suppress",
      "Not assessed": "unknown",
    }[label] || "unknown";
    const wrap = el("p", "cha-stat-rating");
    const box = el("span", "cha-reliability");
    box.append(el("span", `cha-badge cha-badge-${slug}`, label));
    if (indicator.reliability_reason) {
      box.append(el("span", "cha-reliability-reason", indicator.reliability_reason));
    }
    wrap.append(box);
    return wrap;
  }

  function trendSeries(indicator) {
    const points = indicator.points || [];
    const placeValues = [];
    const comparisonValues = [];
    const years = [];
    points.forEach((point) => {
      years.push(point[1] || String(point[0] || ""));
      placeValues.push(!point[4] && point[2] !== null && point[2] !== undefined ? Number(point[2]) : null);
      comparisonValues.push(point[3] === null || point[3] === undefined ? null : Number(point[3]));
    });
    const placeCount = placeValues.filter((value) => value !== null).length;
    return { years, placeValues, comparisonValues, placeCount };
  }

  function trendSpec(place, payload, indicator) {
    const series = trendSeries(indicator);
    if (series.placeCount < 2) return null;
    const point = latest(indicator.points);
    const label = comparisonLabel(payload, point);
    const unit = indicator.unit || "";
    const first = indicator.points.find((item) => !item[4] && item[2] !== null);
    const last = [...indicator.points].reverse().find((item) => !item[4] && item[2] !== null);
    const hasComparison = series.comparisonValues.some((value) => value !== null);
    const alt = (
      `Trend of ${indicator.name} in ${place}` +
      (first && last ? `. ${first[1]}: ${formatNumber(first[2])}. ${last[1]}: ${formatNumber(last[2])}.` : ".") +
      (hasComparison ? ` The dashed line is ${label}.` : " No comparison was reported.") +
      " The table lists every year."
    );
    const data = [{
      type: "scatter",
      mode: "lines+markers",
      name: place,
      x: series.years,
      y: series.placeValues,
      line: { width: 3 },
      marker: { size: 8 },
      meta: { series: "a" },
      hovertemplate: `<b>${place}</b><br>Year: %{x}<br>Value: %{y}${unit ? ` ${unit}` : ""}<extra></extra>`,
      connectgaps: false,
    }];
    if (hasComparison) {
      data.push({
        type: "scatter",
        mode: "lines+markers",
        name: label,
        x: series.years,
        y: series.comparisonValues,
        line: { width: 3, dash: "dash" },
        marker: { size: 7, symbol: "diamond" },
        meta: { series: "b" },
        hovertemplate: `<b>${label}</b><br>Year: %{x}<br>Value: %{y}${unit ? ` ${unit}` : ""}<extra></extra>`,
        connectgaps: false,
      });
    }
    return {
      data,
      layout: {
        height: 280,
        margin: { l: 48, r: 16, t: 16, b: 56 },
        showlegend: true,
        legend: { orientation: "h", y: -0.28 },
        xaxis: { title: { text: "Year" }, tickangle: series.years.length > 8 ? -40 : 0, automargin: true },
        yaxis: { title: { text: unit || "Value" }, automargin: true, rangemode: "tozero" },
      },
      config: { responsive: true, displayModeBar: false },
      alt,
    };
  }

  function trendFallback(place, payload, indicator) {
    const series = trendSeries(indicator);
    if (series.placeCount < 2) return null;
    const width = 640;
    const height = 200;
    const padX = 36;
    const padY = 24;
    const values = series.placeValues.concat(series.comparisonValues).filter((value) => value !== null);
    const min = Math.min(...values);
    const max = Math.max(...values);
    const span = max - min || 1;
    const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    svg.setAttribute("class", "cha-trend-fallback");
    svg.setAttribute("viewBox", `0 0 ${width} ${height}`);
    svg.setAttribute("role", "img");
    const spec = trendSpec(place, payload, indicator);
    svg.setAttribute("aria-label", spec ? spec.alt : `Trend of ${indicator.name} in ${place}.`);
    const xAt = (index) => padX + (index * (width - padX * 2)) / Math.max(series.years.length - 1, 1);
    const yAt = (value) => height - padY - ((value - min) / span) * (height - padY * 2);
    function polyline(valuesForLine, stroke, dash) {
      const coords = [];
      valuesForLine.forEach((value, index) => {
        if (value === null) return;
        coords.push(`${xAt(index).toFixed(1)},${yAt(value).toFixed(1)}`);
      });
      if (coords.length < 2) return;
      const poly = document.createElementNS("http://www.w3.org/2000/svg", "polyline");
      poly.setAttribute("points", coords.join(" "));
      poly.setAttribute("fill", "none");
      poly.setAttribute("stroke", stroke);
      poly.setAttribute("stroke-width", "3");
      if (dash) poly.setAttribute("stroke-dasharray", "7 5");
      svg.append(poly);
    }
    polyline(series.placeValues, "var(--cha-series-a)");
    polyline(series.comparisonValues, "var(--cha-series-b)", true);
    const firstYear = series.years[0] || "";
    const lastYear = series.years[series.years.length - 1] || "";
    [[padX, firstYear, "start"], [width - padX, lastYear, "end"]].forEach(([x, text, anchor]) => {
      const label = document.createElementNS("http://www.w3.org/2000/svg", "text");
      label.setAttribute("x", String(x));
      label.setAttribute("y", String(height - 6));
      label.setAttribute("text-anchor", anchor);
      label.textContent = text;
      svg.append(label);
    });
    return svg;
  }

  function trend(place, payload, indicator) {
    const spec = trendSpec(place, payload, indicator);
    if (!spec) return null;
    const figure = el("figure", "cha-trend");
    const plot = el("div", "cha-plot cha-trend-plot");
    plot.tabIndex = 0;
    plot.setAttribute("role", "group");
    plot.setAttribute("aria-label", spec.alt);
    plot.setAttribute("data-cha-plotly", JSON.stringify(spec));
    const fallback = trendFallback(place, payload, indicator);
    if (fallback) plot.append(fallback);
    figure.append(plot);
    figure.append(el("figcaption", "", "Trend across the years in the file. The solid line is this place. The dashed line is the comparison when the file has it. The table lists every year."));
    return figure;
  }

  function chartToggle(latestPane, trendPane) {
    const wrap = el("div", "cha-chart-toggle");
    wrap.setAttribute("role", "group");
    wrap.setAttribute("aria-label", "Chart view");
    const latestBtn = el("button", "cha-chart-toggle-btn", "Latest year");
    const trendBtn = el("button", "cha-chart-toggle-btn", "Trend over time");
    latestBtn.type = "button";
    trendBtn.type = "button";
    function show(which) {
      const trendOn = which === "trend";
      latestPane.hidden = trendOn;
      trendPane.hidden = !trendOn;
      latestBtn.setAttribute("aria-pressed", trendOn ? "false" : "true");
      trendBtn.setAttribute("aria-pressed", trendOn ? "true" : "false");
      latestBtn.classList.toggle("is-selected", !trendOn);
      trendBtn.classList.toggle("is-selected", trendOn);
      if (trendOn) {
        trendPane.querySelectorAll("[data-cha-plotly]").forEach((host) => {
          if (window.Plotly && host.dataset.chaDrawn) window.Plotly.Plots.resize(host);
        });
      }
    }
    latestBtn.addEventListener("click", () => show("latest"));
    trendBtn.addEventListener("click", () => show("trend"));
    wrap.append(latestBtn, trendBtn);
    show("latest");
    return wrap;
  }

  function altText(place, indicator, point, label) {
    const year = point && point[1] ? ` in ${point[1]}` : "";
    const rating = point && point[4] ? "Suppress" : (indicator.reliability || "Not assessed");
    if (!point || point[4]) {
      return `${indicator.name}${year} is suppressed for ${place}. A suppressed value is not zero. Reliability: ${rating}.`;
    }
    const shown = withUnit(formatNumber(point[2]) || "Not available", indicator.unit);
    let text = `${indicator.name}${year}. ${place}: ${shown}.`;
    if (point[3] === null || point[3] === undefined) text += " No comparison was reported.";
    else {
      text += ` ${label}: ${withUnit(formatNumber(point[3]), indicator.unit)}. `;
      text += sentence(difference(point[2], point[3]), label);
    }
    text += ` Reliability: ${rating}.`;
    return text;
  }

  function narrativeParagraph(narrative, indicator) {
    if (!narrative || !Array.isArray(narrative.indicators)) return "";
    const id = indicator.indicator_id || indicator.id || "";
    const name = String(indicator.name || indicator.title || "").trim().toLowerCase();
    const hit = narrative.indicators.find((item) => {
      if (!item) return false;
      if (id && item.indicator_id === id) return true;
      return String(item.title || "").trim().toLowerCase() === name;
    });
    return hit && hit.paragraph ? String(hit.paragraph) : "";
  }

  function chapterFileSlug(chapterId) {
    return String(chapterId || "").replace(/^\d+-/, "");
  }

  async function fetchNarrative(slug, chapterId) {
    const chapter = chapterFileSlug(chapterId);
    const urls = [
      asset(`data/narratives/${slug}/${chapter}.json`),
      asset(`data/narratives/${slug}/${chapterId}.json`),
    ];
    if (slug === "orange-county") {
      urls.push(asset(`data/narratives/orange-county-ny/${chapter}.json`));
    }
    for (const url of urls) {
      try {
        const response = await fetch(url);
        if (!response.ok) continue;
        const data = await response.json();
        if (data && data.chapter_opening && Array.isArray(data.indicators)) return data;
      } catch (error) {
        /* missing narrative is the common case */
      }
    }
    return null;
  }

  async function attachNarratives(payload) {
    if (!payload || !Array.isArray(payload.chapters) || !payload.slug) return payload;
    await Promise.all(payload.chapters.map(async (chapter) => {
      if (chapter.narrative && chapter.narrative.chapter_opening) return;
      const narrative = await fetchNarrative(payload.slug, chapter.id);
      if (narrative) chapter.narrative = narrative;
    }));
    return payload;
  }

  function renderIndicator(place, payload, indicator, narrative) {
    const point = latest(indicator.points);
    const label = comparisonLabel(payload, point);
    const section = el("section", "cha-indicator");
    section.append(el("h3", "", indicator.name));
    const shown = !point || point[4]
      ? (point && point[4] ? "Suppressed" : "Not available")
      : withUnit(formatNumber(point[2]) || "Not available", indicator.unit);
    const yearBit = point && point[1] ? ` in ${point[1]}` : "";
    section.append(el("p", "cha-headline", `${place}: ${shown}${yearBit}`));
    section.append(reliabilityBadge(indicator, point));
    const diff = !point || point[4]
      ? "Not available"
      : difference(point ? point[2] : null, point ? point[3] : null);
    section.append(el("p", "cha-readout", sentence(diff, label)));
    const paragraph = narrativeParagraph(narrative, indicator);
    if (paragraph) section.append(el("p", "cha-narrative", paragraph));
    const latestPane = el("div", "cha-latest");
    const chart = el("div", "cha-plot");
    chart.tabIndex = 0;
    chart.setAttribute("role", "group");
    chart.setAttribute("aria-label", altText(place, indicator, point, label));
    chart.append(bars(place, label, point, indicator.unit || ""));
    latestPane.append(chart);
    if (point && !point[4] && point[2] !== null) latestPane.append(legend(place, label, point));
    const viz = el("div", "cha-viz");
    const line = trend(place, payload, indicator);
    if (line) {
      const trendPane = el("div", "cha-trend-pane");
      trendPane.append(line);
      viz.append(chartToggle(latestPane, trendPane));
      viz.append(latestPane, trendPane);
    } else {
      viz.append(latestPane);
    }
    viz.append(yearsTable(place, payload, indicator));
    section.append(viz);
    const bits = [];
    if (indicator.source) bits.push(`Source ${indicator.source}`);
    if (point && point[1]) bits.push(`Year ${point[1]}`);
    bits.push(`Place ${place}`);
    section.append(el("p", "cha-meta", bits.join(" · ")));
    return section;
  }

  function renderGlance(payload) {
    const section = root.querySelector("[data-cha-dash-glance]");
    section.replaceChildren();
    section.append(el("h2", "", "At a glance"));
    section.querySelector("h2").id = "cha-glance";
    section.append(el("p", "", payload.glance_note || ""));
    const row = el("div", "cha-stats");
    (payload.glance || []).forEach((card) => {
      const link = el("a", "cha-stat");
      link.href = `#cha-ch-${card.chapter}`;
      const year = card.year ? ` · ${card.year}` : "";
      link.append(el("p", "cha-stat-kicker", `${card.kicker}${year}`));
      const value = el("p", "cha-stat-value");
      const shown = card.suppressed ? "Suppressed" : (formatNumber(card.value) || "Not available");
      value.append(el("span", "cha-stat-num", shown));
      if (card.unit && !card.suppressed) value.append(el("span", "cha-stat-unit", ` ${card.unit}`));
      link.append(value);
      link.append(el("p", "cha-stat-name", card.name));
      const diff = card.suppressed ? "Not available" : difference(card.value, card.comparison);
      link.append(el("p", "cha-stat-delta", sentence(diff, card.comparison_label || payload.comparison)));
      link.append(el("p", "cha-stat-place", payload.place));
      row.append(link);
    });
    if (row.childElementCount) section.append(row);
    else section.append(el("p", "cha-empty", "No data loaded for this chapter yet."));
  }

  function groupedSubchapters(chapter) {
    const listed = Array.isArray(chapter.subchapters) ? chapter.subchapters : [];
    const byTitle = new Map();
    (chapter.indicators || []).forEach((indicator) => {
      const title = indicator.subchapter || "Other";
      if (!byTitle.has(title)) byTitle.set(title, []);
      byTitle.get(title).push(indicator);
    });
    const order = listed.length
      ? listed.map((item) => item.title)
      : [...byTitle.keys()];
    const seen = new Set();
    const groups = [];
    order.forEach((title) => {
      const indicators = byTitle.get(title) || [];
      if (!indicators.length || seen.has(title)) return;
      seen.add(title);
      const meta = listed.find((item) => item.title === title) || {};
      const subsections = Array.isArray(meta.subsections) && meta.subsections.length
        ? meta.subsections.map((item) => item.title).filter(Boolean)
        : [...new Set(indicators.map((item) => item.subsection).filter(Boolean))];
      groups.push({
        id: meta.id || title.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "") || "topic",
        title,
        indicators,
        subsections,
      });
    });
    byTitle.forEach((indicators, title) => {
      if (seen.has(title) || !indicators.length) return;
      groups.push({
        id: title.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "") || "topic",
        title,
        indicators,
        subsections: [...new Set(indicators.map((item) => item.subsection).filter(Boolean))],
      });
    });
    return groups;
  }

  function topicFromHash() {
    const hash = (location.hash || "").replace(/^#/, "");
    if (!hash || hash === "overview" || hash === "lhi-overview") return "overview";
    if (hash.startsWith("lhi-")) return hash.slice(4) || "overview";
    return hash;
  }

  function fillOverview(panel, payload, groups, onOpen) {
    panel.replaceChildren();
    const total = groups.reduce((sum, group) => sum + group.indicators.length, 0);
    panel.append(el("h3", "cha-subchapter", "What this chapter covers"));
    panel.append(el(
      "p",
      "",
      `Leading health issues covers the major chronic, infectious, maternal and child, and occupational health conditions tracked for ${payload.place}. The chapter holds ${total} indicators, grouped into health topics. Choose a topic to see its subsections and charts.`,
    ));
    const grid = el("div", "cha-lhi-cards");
    groups.forEach((group) => {
      const card = el("button", "cha-lhi-card");
      card.type = "button";
      card.dataset.lhi = group.id;
      card.append(el("h3", "", group.title));
      const count = group.indicators.length;
      card.append(el("p", "cha-lhi-card-count", `${count} ${count === 1 ? "indicator" : "indicators"}`));
      const list = el("ul", "cha-lhi-card-subs");
      (group.subsections || []).forEach((name) => list.append(el("li", "", name)));
      card.append(list);
      card.addEventListener("click", () => onOpen(group.id));
      grid.append(card);
    });
    panel.append(grid);
  }

  function fillSubchapter(panel, payload, group, narrative) {
    panel.replaceChildren();
    panel.append(el("h3", "cha-subchapter", group.title));
    let subsection = "";
    group.indicators.forEach((indicator) => {
      if (indicator.subsection && indicator.subsection !== subsection) {
        subsection = indicator.subsection;
        panel.append(el("h3", "cha-subsection", subsection));
      }
      panel.append(renderIndicator(payload.place, payload, indicator, narrative));
    });
    paintCharts();
  }

  function renderLeadingHealthIssues(section, chapter, payload, animate) {
    /* Ported from https://www.interior.dev/docs/tabs (MIT) */
    const INDICATOR = { type: "spring", stiffness: 620, damping: 42, mass: 0.35 };
    const LEAVE = { duration: 0.12, ease: "easeOut" };
    const ARRIVE = { duration: 0.2, ease: "easeOut", delay: 0.04 };
    const INSTANT_TAB = { duration: 0 };
    const reduced = window.matchMedia("(prefers-reduced-motion: reduce)");
    const groups = groupedSubchapters(chapter);
    if (!groups.length) {
      let subsection = "";
      chapter.indicators.forEach((indicator) => {
        if (indicator.subsection && indicator.subsection !== subsection) {
          subsection = indicator.subsection;
          section.append(el("h2", "cha-subsection", subsection));
        }
        section.append(renderIndicator(payload.place, payload, indicator, chapter.narrative));
      });
      if (chapter.narrative && chapter.narrative.closing_takeaway) {
        section.append(el("p", "cha-narrative cha-narrative-takeaway", chapter.narrative.closing_takeaway));
      }
      return;
    }

    const wrap = el("div", "cha-lhi");
    const views = [{ id: "overview", title: "Overview", indicators: [], subsections: [] }, ...groups];
    const selectWrap = el("div", "cha-lhi-select");
    const selectId = "cha-lhi-topic";
    const selectLabel = el("label", "", "Health topic");
    selectLabel.htmlFor = selectId;
    const select = document.createElement("select");
    select.id = selectId;
    views.forEach((group) => {
      const option = document.createElement("option");
      option.value = group.id;
      option.textContent = group.id === "overview"
        ? "Overview"
        : `${group.title} (${group.indicators.length})`;
      select.append(option);
    });
    selectWrap.append(selectLabel, select);

    const tablist = el("div", "cha-lhi-tabs");
    tablist.setAttribute("role", "tablist");
    tablist.setAttribute("aria-label", "Leading health issues topics");
    tablist.setAttribute("aria-orientation", "horizontal");
    const ink = el("span", "cha-lhi-ink");
    ink.setAttribute("aria-hidden", "true");
    tablist.append(ink);

    const live = el("p", "visually-hidden");
    live.setAttribute("aria-live", "polite");

    const panel = el("div", "cha-lhi-panel");
    panel.setAttribute("role", "tabpanel");
    panel.tabIndex = 0;

    const tabs = [];
    views.forEach((group, index) => {
      const tab = el("button", "cha-lhi-tab");
      tab.type = "button";
      tab.id = `cha-lhi-tab-${group.id}`;
      tab.setAttribute("role", "tab");
      tab.setAttribute("aria-controls", "cha-lhi-panel");
      tab.dataset.index = String(index);
      const label = group.id === "overview"
        ? "Overview"
        : `${group.title} (${group.indicators.length})`;
      const stack = el("span", "cha-lhi-tab-label");
      const ghost = el("span", "cha-lhi-tab-ghost", label);
      ghost.setAttribute("aria-hidden", "true");
      const shown = el("span", "", label);
      stack.append(ghost, shown);
      tab.append(stack);
      tablist.append(tab);
      tabs.push(tab);
    });
    panel.id = "cha-lhi-panel";

    let current = 0;
    let moved = false;

    function moveInk() {
      const tab = tabs[current];
      if (!tab) return;
      ink.style.top = `${tab.offsetTop}px`;
      ink.style.height = `${tab.offsetHeight}px`;
      const next = {
        x: tab.offsetLeft,
        width: tab.offsetWidth,
        opacity: 1,
      };
      animate(
        ink,
        next,
        reduced.matches || !moved ? INSTANT_TAB : INDICATOR,
      );
    }

    function announce(topic) {
      document.dispatchEvent(new CustomEvent("cha-lhi-state", {
        detail: {
          topic,
          topics: groups.map((group) => ({ id: group.id, title: group.title })),
        },
      }));
    }

    function show(index, { focusTab } = { focusTab: false }) {
      const group = views[index];
      if (!group) return;
      current = index;
      tabs.forEach((tab, tabIndex) => {
        const on = tabIndex === index;
        tab.setAttribute("aria-selected", on ? "true" : "false");
        tab.tabIndex = on ? 0 : -1;
        tab.classList.toggle("is-selected", on);
      });
      select.value = group.id;
      panel.setAttribute("aria-labelledby", tabs[index].id);
      const paint = () => {
        if (group.id === "overview") {
          fillOverview(panel, payload, groups, (id) => {
            const next = views.findIndex((item) => item.id === id);
            if (next < 0) return;
            moved = true;
            show(next);
          });
          live.textContent = `Leading health issues overview, ${groups.reduce((sum, item) => sum + item.indicators.length, 0)} indicators.`;
        } else {
          fillSubchapter(panel, payload, group, chapter.narrative);
          live.textContent = `${group.title}, ${group.indicators.length} indicators.`;
        }
        moveInk();
        announce(group.id);
        const dash = root.querySelector('[data-cha-page="dashboard"]');
        if (dash && !dash.hidden) {
          const url = new URL(location.href);
          const next = group.id === "overview" ? "lhi-overview" : `lhi-${group.id}`;
          if (url.hash.replace(/^#/, "") !== next) {
            url.hash = next;
            history.replaceState(history.state, "", url);
          }
        }
      };
      if (reduced.matches || !moved) {
        paint();
      } else {
        animate(panel, { opacity: 0 }, LEAVE).finished.then(() => {
          paint();
          animate(panel, { opacity: 1 }, ARRIVE);
        });
      }
      if (focusTab) tabs[index].focus();
    }

    function openTopic(id) {
      const index = views.findIndex((item) => item.id === id);
      if (index < 0) return;
      if (index !== current) moved = true;
      show(index);
    }

    tabs.forEach((tab, index) => {
      tab.addEventListener("click", () => {
        if (index === current) return;
        moved = true;
        show(index);
      });
      tab.addEventListener("keydown", (event) => {
        let next = index;
        if (event.key === "ArrowRight") next = (index + 1) % tabs.length;
        else if (event.key === "ArrowLeft") next = (index - 1 + tabs.length) % tabs.length;
        else if (event.key === "Home") next = 0;
        else if (event.key === "End") next = tabs.length - 1;
        else if (event.key === "Enter" || event.key === " ") {
          event.preventDefault();
          if (index !== current) {
            moved = true;
            show(index);
          }
          return;
        } else return;
        event.preventDefault();
        tabs[next].focus();
      });
    });
    select.addEventListener("change", () => {
      const index = views.findIndex((group) => group.id === select.value);
      if (index < 0 || index === current) return;
      moved = true;
      show(index);
    });
    window.addEventListener("resize", moveInk);
    section._chaLhiOpen = openTopic;

    wrap.append(selectWrap, tablist, live, panel);
    section.append(wrap);
    const start = views.findIndex((item) => item.id === topicFromHash());
    show(start >= 0 ? start : 0);
    requestAnimationFrame(moveInk);
  }

  function renderChapters(payload) {
    const host = root.querySelector("[data-cha-dash-chapters]");
    host.replaceChildren();
    (payload.chapters || []).forEach((chapter) => {
      const section = el("section", "cha-section cha-chapter-block");
      section.id = `cha-ch-${chapter.id}`;
      section.append(el("h2", "", chapter.title));
      const narrative = chapter.narrative && typeof chapter.narrative === "object" ? chapter.narrative : null;
      if (narrative && narrative.chapter_opening) {
        section.append(el("p", "cha-narrative cha-narrative-opening", narrative.chapter_opening));
      } else if (chapter.intro) {
        section.append(el("p", "", chapter.intro));
      }
      if (!chapter.indicators || !chapter.indicators.length) {
        section.append(el("p", "cha-empty", "No data loaded for this chapter yet."));
        if (narrative && narrative.closing_takeaway) {
          section.append(el("p", "cha-narrative cha-narrative-takeaway", narrative.closing_takeaway));
        }
        host.append(section);
        return;
      }
      if (chapter.id === "08-leading-health-issues") {
        if (narrative && narrative.closing_takeaway) {
          section.dataset.chaTakeaway = narrative.closing_takeaway;
        }
        host.append(section);
        renderLeadingHealthIssues(section, chapter, payload, host._chaAnimate || ((node, keyframes) => {
          if (keyframes.opacity != null) node.style.opacity = String(keyframes.opacity);
          if (keyframes.x != null || keyframes.width != null) {
            if (keyframes.x != null) node.style.transform = `translateX(${keyframes.x}px)`;
            if (keyframes.width != null) node.style.width = `${keyframes.width}px`;
          }
          if (keyframes.opacity != null) node.style.opacity = String(keyframes.opacity);
          return { finished: Promise.resolve(), stop() {} };
        }));
        if (narrative && narrative.closing_takeaway) {
          section.append(el("p", "cha-narrative cha-narrative-takeaway", narrative.closing_takeaway));
        }
        return;
      }
      let subsection = "";
      chapter.indicators.forEach((indicator) => {
        if (indicator.subsection && indicator.subsection !== subsection) {
          subsection = indicator.subsection;
          section.append(el("h2", "cha-subsection", subsection));
        }
        section.append(renderIndicator(payload.place, payload, indicator, narrative));
      });
      if (narrative && narrative.closing_takeaway) {
        section.append(el("p", "cha-narrative cha-narrative-takeaway", narrative.closing_takeaway));
      }
      host.append(section);
    });
  }

  function renderHero(payload) {
    const hero = root.querySelector("[data-cha-dash-hero]");
    hero.replaceChildren();
    const cycle = root.dataset.cycle || "";
    hero.append(el("p", "cha-eyebrow", cycle ? `Community Health Assessment · ${cycle}` : "Community Health Assessment"));
    const title = el("h1", "", payload.place);
    title.id = "cha-dash-title";
    title.tabIndex = -1;
    hero.append(title);
    if (root.dataset.description) hero.append(el("p", "cha-lede", root.dataset.description));
    const meta = el("dl", "cha-hero-meta");
    const homeCounty = (root.dataset.county || "").trim().toLowerCase();
    const fields = [
      ["Place", payload.place],
      ["Updated", root.dataset.updated || ""],
    ];
    if (homeCounty && payload.place.trim().toLowerCase() === homeCounty && root.dataset.department) {
      fields.unshift(["Prepared by", root.dataset.department]);
    }
    if (payload.region && payload.kind === "county") {
      const at = fields.findIndex((field) => field[0] === "Updated");
      fields.splice(at < 0 ? fields.length : at, 0, ["Region", payload.region]);
    }
    fields.forEach(([label, value]) => {
      if (!value) return;
      const group = el("div");
      group.append(el("dt", "", label));
      const dd = el("dd");
      if (label === "Prepared by" && root.dataset.website) {
        const link = el("a", "", value);
        link.href = root.dataset.website;
        dd.append(link);
      } else dd.textContent = value;
      group.append(dd);
      meta.append(group);
    });
    hero.append(meta);
  }

  async function paintCharts() {
    try {
      const charts = await import("./cha-charts.js");
      await charts.loadPlotly();
      charts.paintAll();
    } catch (error) {
      /* SVG trend lines and the year table remain. */
    }
  }

  function render(payload, steps) {
    if (steps) setStep("charts");
    renderHero(payload);
    const host = root.querySelector("[data-cha-dash-chapters]");
    host._chaAnimate = animate;
    renderChapters(payload);
    if (steps) setStep("glance");
    renderGlance(payload);
    document.title = `${payload.place} · Community Health Assessment`;
    paintCharts();
  }

  async function openPlace(slug) {
    const known = placeForSlug(slug);
    const fileSlug = known ? known.slug : slug;
    if (!slugOk(fileSlug)) throw new Error("That place is not in the list.");
    const cached = readCache(fileSlug);
    if (cached) {
      await attachNarratives(cached);
      render(cached, false);
      show("dashboard");
      focusHeading(root.querySelector("#cha-dash-title"));
      return;
    }
    show("loading");
    focusHeading(loadingTitle);
    setStep("pull");
    const response = await fetch(asset(`assets/places/${fileSlug}.json`));
    if (!response.ok) throw new Error("That report could not be loaded.");
    const text = await response.text();
    const payload = JSON.parse(text);
    if (!payload || payload.slug !== fileSlug) throw new Error("That report could not be read.");
    await attachNarratives(payload);
    writeCache(fileSlug, payload);
    render(payload, true);
    show("dashboard");
    focusHeading(root.querySelector("#cha-dash-title"));
  }

  function placeUrl(slug) {
    const url = new URL(location.href);
    if (slug) url.searchParams.set("place", slug);
    else url.searchParams.delete("place");
    url.hash = "";
    return url;
  }

  async function go(slug, { historyMode } = { historyMode: "push" }) {
    setError("");
    if (!slug && places.length === 1 && places[0] && slugOk(places[0].slug)) {
      slug = places[0].slug;
    }
    const url = placeUrl(slug);
    if (historyMode === "push") history.pushState({ place: slug || "" }, "", url);
    else if (historyMode === "replace") history.replaceState({ place: slug || "" }, "", url);
    if (!slug) {
      show("pick");
      document.title = baseTitle;
      input.focus();
      return;
    }
    try {
      await openPlace(slug);
    } catch (failure) {
      show("pick");
      document.title = baseTitle;
      setError(failure.message || "The report did not load. Try again.");
      input.focus();
      throw failure;
    }
  }

  document.addEventListener("cha-lhi-request", (event) => {
    if (pages.dashboard.hidden) return;
    const topic = event.detail?.topic || "overview";
    const section = root.querySelector("#cha-ch-08-leading-health-issues");
    if (section && typeof section._chaLhiOpen === "function") section._chaLhiOpen(topic);
    section?.scrollIntoView({ block: "start" });
  });
  root.querySelector("[data-cha-change]").addEventListener("click", () => {
    go("", { historyMode: "push" }).catch(() => {});
  });
  window.addEventListener("popstate", () => {
    const slug = new URLSearchParams(location.search).get("place") || "";
    go(slugOk(slug) ? slug : "", { historyMode: "none" }).catch(() => {});
  });

  const indexPromise = fetch(asset("assets/places/index.json"));
  const animate = await motionAnimate();
  loadingButton(next, {
    animate,
    pendingLabel: "Loading…",
    successLabel: "Open",
    errorLabel: "Try again",
    action: () => {
      if (!selected) throw new Error("Choose a place first.");
      return go(selected.slug, { historyMode: "push" });
    },
  });

  try {
    input.setAttribute("aria-busy", "true");
    const response = await indexPromise;
    if (!response.ok) throw new Error("index");
    const index = await response.json();
    places = Array.isArray(index.places) ? index.places : [];
    dropdown = index.dropdown && typeof index.dropdown === "object" ? index.dropdown : dropdown;
    renderSelect();
    input.removeAttribute("aria-busy");
  } catch (failure) {
    input.removeAttribute("aria-busy");
    setError("The place list did not load. The published Orange County chapters are in the menu.");
  }

  const singlePlace = places.length === 1 ? places[0] : null;
  if (singlePlace) {
    const changeBtn = root.querySelector("[data-cha-change]");
    const changeWrap = changeBtn && changeBtn.closest(".cha-change");
    if (changeWrap) changeWrap.hidden = true;
  }

  const initial = new URLSearchParams(location.search).get("place") || "";
  if (slugOk(initial)) {
    const known = Boolean(placeForSlug(initial));
    if (!known && places.length) {
      if (singlePlace) {
        try {
          await openPlace(singlePlace.slug);
          history.replaceState({ place: singlePlace.slug }, "", placeUrl(singlePlace.slug));
        } catch (failure) {
          show("loading");
          loadingStatus.textContent = failure.message || "The report did not load. Try again.";
        }
        return;
      }
      show("pick");
      setError("That place is not in the list.");
      history.replaceState({ place: "" }, "", placeUrl(""));
      input.focus();
      return;
    }
    try {
      await openPlace(initial);
      history.replaceState({ place: initial }, "", placeUrl(initial));
    } catch (failure) {
      if (singlePlace) {
        show("loading");
        loadingStatus.textContent = failure.message || "The report did not load. Try again.";
        return;
      }
      show("pick");
      setError(failure.message || "The report did not load. Try again.");
      input.focus();
    }
    return;
  }
  if (singlePlace && slugOk(singlePlace.slug)) {
    try {
      await openPlace(singlePlace.slug);
      history.replaceState({ place: singlePlace.slug }, "", placeUrl(singlePlace.slug));
    } catch (failure) {
      show("loading");
      loadingStatus.textContent = failure.message || "The report did not load. Try again.";
    }
    return;
  }
  show("pick");
  input.focus();
}
