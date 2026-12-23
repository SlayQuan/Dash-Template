/**
 * Draw comparison charts with Plotly.
 * The figure JSON is built in Python (render_helpers.figure) from the
 * data row and county-config.yml. This file only paints it, then
 * restyles it when the page switches between light and dark.
 * HTML bars stay in the container until Plotly loads. The data table
 * under the chart is the keyboard and screen-reader alternative.
 */

function cssVar(name, fallback) {
  const value = getComputedStyle(document.body).getPropertyValue(name).trim();
  return value || fallback;
}

function themeColors() {
  return {
    a: cssVar("--cha-series-a", "#0C3C5C"),
    b: cssVar("--cha-series-b", "#9A4518"),
    ink: cssVar("--cha-ink", "#1B2431"),
    grid: cssVar("--cha-grid", "#E7E1D6"),
    surface: cssVar("--cha-surface", "#FFFCF8"),
    line: cssVar("--cha-line", "#E4DCD0"),
    font: cssVar("--cha-font-body", '"Source Sans 3", "Segoe UI", sans-serif'),
  };
}

function seriesColor(color, key) {
  return key === "b" ? color.b : color.a;
}

function themed(spec) {
  const color = themeColors();
  const data = (spec.data || []).map((trace) => {
    const series = (trace.meta && trace.meta.series) || [];
    const lineTrace = trace.type === "scatter" || Boolean(trace.mode);
    if (lineTrace) {
      const key = Array.isArray(series) ? series[0] : series;
      const stroke = seriesColor(color, key || "a");
      return Object.assign({}, trace, {
        line: Object.assign({}, trace.line || {}, { color: stroke }),
        marker: Object.assign({}, trace.marker || {}, { color: stroke }),
      });
    }
    const marker = Object.assign({}, trace.marker || {});
    if (series.length) {
      marker.color = series.map((key) => seriesColor(color, key));
    }
    marker.pattern = Object.assign({}, marker.pattern || {}, { fgcolor: color.ink });
    return Object.assign({}, trace, {
      marker,
      textfont: Object.assign({}, trace.textfont || {}, {
        color: color.ink,
        family: color.font,
      }),
    });
  });
  const layout = Object.assign({}, spec.layout || {});
  layout.font = Object.assign({}, layout.font || {}, {
    color: color.ink,
    family: color.font,
  });
  layout.paper_bgcolor = "rgba(0,0,0,0)";
  layout.plot_bgcolor = "rgba(0,0,0,0)";
  const xaxis = Object.assign({}, layout.xaxis || {});
  xaxis.gridcolor = color.grid;
  xaxis.tickfont = { color: color.ink, family: color.font, size: 14 };
  if (xaxis.title && typeof xaxis.title === "object") {
    xaxis.title = Object.assign({}, xaxis.title, {
      font: { color: color.ink, family: color.font, size: 14 },
    });
  }
  layout.xaxis = xaxis;
  const yaxis = Object.assign({}, layout.yaxis || {});
  yaxis.tickfont = { color: color.ink, family: color.font, size: 15 };
  layout.yaxis = yaxis;
  layout.hoverlabel = {
    bgcolor: color.surface,
    bordercolor: color.line,
    font: { color: color.ink, family: color.font, size: 14 },
    align: "left",
  };
  return { data, layout, config: spec.config || { responsive: true, displayModeBar: false } };
}

function paint(host) {
  const raw = host.getAttribute("data-cha-plotly");
  if (!raw || !window.Plotly) return;
  let spec;
  try {
    spec = JSON.parse(raw);
  } catch (error) {
    return;
  }
  const figure = themed(spec);
  const alt = spec.alt || host.getAttribute("aria-label") || "";
  host.querySelectorAll(".cha-bars, .cha-axis, svg.cha-trend-fallback").forEach((node) => node.remove());
  const draw = host.dataset.chaDrawn ? window.Plotly.react : window.Plotly.newPlot;
  draw(host, figure.data, figure.layout, figure.config).then(() => {
    host.dataset.chaDrawn = "1";
    host.setAttribute("role", "group");
    host.setAttribute("aria-label", alt);
    const plot = host.querySelector(".svg-container");
    if (plot) plot.setAttribute("aria-hidden", "true");
  });
}

export function repaint(host) {
  if (host) paint(host);
  else paintAll();
}

export function loadPlotly() {
  if (window.Plotly) return Promise.resolve();
  return new Promise((resolve, reject) => {
    const script = document.createElement("script");
    script.src = new URL("./plotly.min.js", import.meta.url).href;
    script.async = true;
    script.onload = () => resolve();
    script.onerror = () => reject(new Error("Could not load plotly.js"));
    document.head.appendChild(script);
  });
}

export function paintAll() {
  document.querySelectorAll("[data-cha-plotly]").forEach(paint);
}

const hosts = document.querySelectorAll("[data-cha-plotly]");
if (hosts.length) {
  loadPlotly()
    .then(() => {
      paintAll();
      if (document.fonts && document.fonts.ready) {
        document.fonts.ready.then(paintAll);
      }
    })
    .catch(() => {
      /* HTML bars and the data table remain. */
    });

  const observer = new MutationObserver(paintAll);
  observer.observe(document.body, { attributes: true, attributeFilter: ["class"] });
  observer.observe(document.documentElement, {
    attributes: true,
    attributeFilter: ["class", "data-bs-theme"],
  });

  let resizeTimer = 0;
  window.addEventListener("resize", () => {
    window.clearTimeout(resizeTimer);
    resizeTimer = window.setTimeout(() => {
      if (!window.Plotly) return;
      document.querySelectorAll("[data-cha-plotly]").forEach((host) => {
        window.Plotly.Plots.resize(host);
      });
    }, 150);
  });
}
