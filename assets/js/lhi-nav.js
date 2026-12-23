/**
 * Leading health issues sidebar control.
 * The chapter link opens the overview. The chevron opens the topic list.
 * Ported caret timing from https://www.interior.dev/docs/dropdown (MIT).
 */

const CHAPTER_HREF = "08-leading-health-issues";
const TOPICS = [
  { id: "cancer", title: "Cancer" },
  { id: "cardiovascular-disease", title: "Cardiovascular disease" },
  { id: "maternal-infant-child-health", title: "Maternal, infant, and child health" },
  { id: "respiratory-disease", title: "Respiratory disease" },
  { id: "diabetes-metabolic-chronic", title: "Diabetes and metabolic disease" },
  { id: "infectious-diseases-stis", title: "Infectious diseases and STIs" },
  { id: "occupational-health", title: "Occupational health" },
];

const CHEVRON = `<svg class="cha-lhi-nav-chevron" width="12" height="12" viewBox="0 0 12 12" fill="none" aria-hidden="true"><path d="M3 4.75 6 7.75 9 4.75" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round"/></svg>`;

function chapterHref(fromLink) {
  const href = fromLink.getAttribute("href") || "";
  return href.split("#")[0];
}

function dashboardOpen() {
  const dash = document.querySelector('[data-cha-page="dashboard"]');
  return Boolean(dash && !dash.hidden);
}

function onChapterPage() {
  return Boolean(document.querySelector("[data-lhi-home]"));
}

function topicFromHash() {
  const hash = (location.hash || "").replace(/^#/, "");
  if (!hash || hash === "overview" || hash === "lhi-overview") return "overview";
  if (hash.startsWith("lhi-")) return hash.slice(4) || "overview";
  if (TOPICS.some((topic) => topic.id === hash) || document.getElementById(hash)) return hash;
  return "";
}

function emit(topic) {
  document.dispatchEvent(new CustomEvent("cha-lhi-request", { detail: { topic } }));
}

export function initLhiNav() {
  const sidebar = document.querySelector("#quarto-sidebar");
  if (!sidebar || sidebar.dataset.chaLhiNav === "1") return;
  const link = [...sidebar.querySelectorAll("a.sidebar-link")].find((node) =>
    (node.getAttribute("href") || "").includes(CHAPTER_HREF),
  );
  if (!link) return;
  sidebar.dataset.chaLhiNav = "1";

  const item = link.closest(".sidebar-item");
  const row = link.closest(".sidebar-item-container") || link.parentElement;
  item.classList.add("cha-lhi-nav-item");
  row.classList.add("cha-lhi-nav-row");

  const toggle = document.createElement("button");
  toggle.type = "button";
  toggle.className = "cha-lhi-nav-toggle";
  toggle.setAttribute("aria-expanded", "false");
  toggle.setAttribute("aria-controls", "cha-lhi-nav-menu");
  toggle.setAttribute("aria-label", "Show Leading health issues topics");
  toggle.innerHTML = CHEVRON;
  row.append(toggle);

  const menu = document.createElement("ul");
  menu.id = "cha-lhi-nav-menu";
  menu.className = "cha-lhi-nav-menu list-unstyled";
  menu.hidden = true;
  menu.setAttribute("role", "list");
  item.append(menu);

  const live = document.createElement("p");
  live.className = "visually-hidden";
  live.setAttribute("aria-live", "polite");
  item.append(live);

  let topics = TOPICS.slice();
  let current = "";
  let open = false;

  function topicHref(id) {
    const base = chapterHref(link);
    if (dashboardOpen()) {
      const url = new URL(location.href);
      url.hash = id === "overview" ? "lhi-overview" : `lhi-${id}`;
      return url.pathname + url.search + url.hash;
    }
    return `${base}#${id === "overview" ? "overview" : id}`;
  }

  function paint() {
    menu.querySelectorAll("[data-lhi]").forEach((node) => {
      const on = node.dataset.lhi === current;
      node.classList.toggle("is-selected", on);
      if (on) node.setAttribute("aria-current", "true");
      else node.removeAttribute("aria-current");
    });
    const chapterOn = current === "overview" || Boolean(current);
    link.classList.toggle("cha-lhi-nav-open", chapterOn && (dashboardOpen() || onChapterPage()));
  }

  function fillMenu() {
    menu.replaceChildren();
    const rows = [{ id: "overview", title: "Overview" }, ...topics];
    rows.forEach((topic) => {
      const li = document.createElement("li");
      const a = document.createElement("a");
      a.href = topicHref(topic.id);
      a.dataset.lhi = topic.id;
      a.textContent = topic.title;
      a.addEventListener("click", (event) => {
        if (dashboardOpen() || onChapterPage()) {
          event.preventDefault();
          choose(topic.id);
        }
      });
      li.append(a);
      menu.append(li);
    });
    paint();
  }

  function setOpen(next, { focusFirst } = { focusFirst: false }) {
    open = next;
    menu.hidden = !open;
    toggle.setAttribute("aria-expanded", open ? "true" : "false");
    toggle.setAttribute("aria-label", open ? "Hide Leading health issues topics" : "Show Leading health issues topics");
    item.classList.toggle("is-open", open);
    if (open && focusFirst) {
      const first = menu.querySelector("a");
      if (first) first.focus();
    }
  }

  function choose(topic) {
    current = topic || "overview";
    paint();
    emit(current);
    live.textContent = current === "overview"
      ? "Leading health issues overview."
      : `${(topics.find((item) => item.id === current) || {}).title || current}.`;
    setOpen(false);
    if (window.matchMedia("(max-width: 991.98px)").matches) {
      const sidebar = document.querySelector("#quarto-sidebar");
      if (sidebar?.classList.contains("show")) {
        document.querySelector('[aria-controls="quarto-sidebar"]')?.click();
      }
    }
    if (dashboardOpen()) {
      const url = new URL(location.href);
      url.hash = current === "overview" ? "lhi-overview" : `lhi-${current}`;
      history.replaceState(history.state, "", url);
      document.querySelector("#cha-ch-08-leading-health-issues")?.scrollIntoView({ block: "start" });
    } else if (onChapterPage()) {
      const url = new URL(location.href);
      url.hash = current === "overview" ? "overview" : current;
      history.replaceState(history.state, "", url);
    }
  }

  toggle.addEventListener("click", (event) => {
    event.preventDefault();
    event.stopPropagation();
    setOpen(!open);
  });
  toggle.addEventListener("keydown", (event) => {
    if (event.key === "ArrowDown" || event.key === "Enter" || event.key === " ") {
      event.preventDefault();
      setOpen(true, { focusFirst: true });
    } else if (event.key === "Escape") {
      setOpen(false);
      toggle.focus();
    }
  });
  menu.addEventListener("keydown", (event) => {
    const links = [...menu.querySelectorAll("a")];
    const index = links.indexOf(document.activeElement);
    if (event.key === "Escape") {
      event.preventDefault();
      setOpen(false);
      toggle.focus();
      return;
    }
    if (event.key === "ArrowDown" || event.key === "ArrowUp" || event.key === "Home" || event.key === "End") {
      event.preventDefault();
      let next = index;
      if (event.key === "ArrowDown") next = index < 0 ? 0 : (index + 1) % links.length;
      if (event.key === "ArrowUp") next = index < 0 ? links.length - 1 : (index - 1 + links.length) % links.length;
      if (event.key === "Home") next = 0;
      if (event.key === "End") next = links.length - 1;
      links[next]?.focus();
    }
  });
  link.addEventListener("click", (event) => {
    if (dashboardOpen() || onChapterPage()) {
      event.preventDefault();
      choose("overview");
    }
  });
  document.addEventListener("click", (event) => {
    if (!open) return;
    if (!item.contains(event.target)) setOpen(false);
  });
  document.addEventListener("cha-lhi-state", (event) => {
    const detail = event.detail || {};
    if (Array.isArray(detail.topics) && detail.topics.length) {
      topics = detail.topics.map((topic) => ({ id: topic.id, title: topic.title }));
      fillMenu();
    }
    if (detail.topic) {
      current = detail.topic;
      paint();
    }
  });
  window.addEventListener("hashchange", () => {
    if (!(dashboardOpen() || onChapterPage())) return;
    const topic = topicFromHash();
    if (topic) choose(topic);
  });

  fillMenu();
  if (onChapterPage()) {
    current = topicFromHash() || "overview";
    paint();
    emit(current);
  }
}

function showStatic(topic) {
  const home = document.querySelector("[data-lhi-home]");
  if (!home) return;
  const id = topic && topic !== "overview" ? topic : "overview";
  const overview = id === "overview";
  home.hidden = !overview;
  document.querySelectorAll("[data-lhi-topic]").forEach((section) => {
    section.hidden = section.dataset.lhiTopic !== id;
  });
  document.querySelectorAll("[data-lhi-home] .cha-lhi-card").forEach((card) => {
    const on = card.dataset.lhi === id;
    card.classList.toggle("is-selected", on);
  });
  const heading = overview ? home.querySelector("h2") : document.querySelector(`[data-lhi-topic="${id}"] h2`);
  if (heading) {
    heading.tabIndex = -1;
    heading.focus({ preventScroll: true });
  }
  const target = overview ? home : document.querySelector(`[data-lhi-topic="${id}"]`);
  target?.scrollIntoView({ block: "start" });
  document.dispatchEvent(new CustomEvent("cha-lhi-state", {
    detail: {
      topic: id,
      topics: [...document.querySelectorAll("[data-lhi-topic]")].map((section) => ({
        id: section.dataset.lhiTopic,
        title: section.querySelector("h2")?.textContent?.trim() || section.dataset.lhiTopic,
      })),
    },
  }));
}

export function initStaticLhiPage() {
  const home = document.querySelector("[data-lhi-home]");
  if (!home || home.dataset.chaReady === "1") return;
  home.dataset.chaReady = "1";
  home.querySelectorAll(".cha-lhi-card").forEach((card) => {
    card.addEventListener("click", (event) => {
      event.preventDefault();
      const topic = card.dataset.lhi;
      const url = new URL(location.href);
      url.hash = topic;
      history.replaceState(history.state, "", url);
      showStatic(topic);
    });
  });
  document.addEventListener("cha-lhi-request", (event) => {
    if (dashboardOpen()) return;
    showStatic(event.detail?.topic || "overview");
  });
  showStatic(topicFromHash() || "overview");
}
