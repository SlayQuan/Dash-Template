/**
 * Site-wide behavior: reading progress, chart loader, chat contrast.
 * Plotly loads only on pages that have a comparison chart.
 */

import { initReadingProgress } from "./reading-progress.js";

initReadingProgress();

const style = document.createElement("style");
style.textContent = `
  #cha-chat-toggle {
    background: var(--cha-nav);
    color: var(--cha-nav-ink);
    min-height: 44px;
    font-family: var(--cha-font-body);
    font-weight: 600;
  }
  #cha-chat-toggle:focus-visible {
    outline: 3px solid var(--cha-focus);
    outline-offset: 3px;
  }
  #cha-chat-panel {
    background: var(--cha-surface);
    color: var(--cha-ink);
    border-color: var(--cha-line);
  }
  #cha-chat-log .user,
  #cha-chat-log .assistant {
    color: var(--cha-ink);
    background: var(--cha-bg);
  }
  .cha-chat-note { color: var(--cha-muted); }
  #cha-chat-input { color: var(--cha-ink); background: var(--cha-surface); }
`;
document.body.appendChild(style);

const lhiNav = await import("./lhi-nav.js");
lhiNav.initStaticLhiPage();
lhiNav.initLhiNav();

if (document.querySelector("[data-cha-flow]")) {
  const flow = await import("./place-flow.js");
  await flow.initPlaceFlow();
}

if (document.querySelector("[data-cha-geo]")) {
  const geography = await import("./geography.js");
  await geography.initGeography();
}

if (document.querySelector("[data-cha-plotly]")) {
  await import("./cha-charts.js");
}
