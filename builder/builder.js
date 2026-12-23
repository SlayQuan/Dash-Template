const CHAPTERS = [
  { slug: "demographics", id: "05-demographics", title: "Demographics" },
  { slug: "mortality", id: "06-mortality", title: "Mortality" },
  { slug: "social-determinants", id: "07-sdoh", title: "Social determinants of health" },
  { slug: "leading-health-issues", id: "08-leading-health-issues", title: "Leading health issues" },
  { slug: "health-behaviors", id: "09-health-behaviors", title: "Health behaviors" },
];

const LHI_FALLBACK = [
  { id: "cancer", title: "Cancer" },
  { id: "cardiovascular-disease", title: "Cardiovascular disease" },
  { id: "maternal-infant-child-health", title: "Maternal, infant, and child health" },
  { id: "respiratory-disease", title: "Respiratory disease" },
  { id: "diabetes-metabolic-chronic", title: "Diabetes and metabolic disease" },
  { id: "infectious-diseases-stis", title: "Infectious diseases and STIs" },
  { id: "occupational-health", title: "Occupational health" },
];

const state = {
  places: [],
  dropdown: { all: [] },
  payload: null,
  slug: "",
  countyName: "",
  chaptersOn: new Set(CHAPTERS.map((item) => item.slug)),
  lhiOn: new Set(LHI_FALLBACK.map((item) => item.id)),
  indicatorsOn: new Set(),
  collapsed: new Set(),
};

const els = {
  search: document.querySelector("#county-search"),
  select: document.querySelector("#county-select"),
  department: document.querySelector("#department-name"),
  hosted: document.querySelector("#hosted-url"),
  primary: document.querySelector("#primary-color"),
  accent: document.querySelector("#accent-color"),
  save: document.querySelector("#save-manifest"),
  build: document.querySelector("#build-bundle"),
  cli: document.querySelector("#cli-command"),
  copy: document.querySelector("#copy-cli"),
  status: document.querySelector("#status"),
  indicatorSearch: document.querySelector("#indicator-search"),
  list: document.querySelector("#chapter-list"),
  statChapters: document.querySelector("#stat-chapters"),
  statLhi: document.querySelector("#stat-lhi"),
  statIncluded: document.querySelector("#stat-included"),
  statExcluded: document.querySelector("#stat-excluded"),
};

function setStatus(message, isError) {
  els.status.textContent = message || "";
  els.status.style.color = isError ? "#9A4518" : "";
}

function chapterSlug(chapter) {
  const id = String(chapter.id || "");
  const found = CHAPTERS.find((item) => item.id === id || item.slug === id);
  if (found) return found.slug;
  return id.replace(/^\d+-/, "") || id;
}

function indicatorKey(indicator) {
  return String(indicator.indicator_id || indicator.id || indicator.name || "").trim();
}

function lhiId(value) {
  const text = String(value || "").trim();
  const found = LHI_FALLBACK.find((item) => item.id === text || item.title === text);
  if (found) return found.id;
  return text.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "");
}

function countyOptions() {
  const query = els.search.value.trim().toLowerCase();
  const groups = Array.isArray(state.dropdown.all) ? state.dropdown.all : [];
  if (groups.length) return groups;
  const counties = state.places.filter((place) => place.kind === "county");
  return [{ label: "Counties", options: counties }];
}

function renderCountySelect() {
  const previous = state.slug || els.select.value;
  const query = els.search.value.trim().toLowerCase();
  els.select.replaceChildren();
  const blank = document.createElement("option");
  blank.value = "";
  blank.textContent = "Choose a county";
  els.select.append(blank);
  countyOptions().forEach((group) => {
    const options = (group.options || []).filter((place) => {
      const hay = `${place.name} ${place.slug} ${group.label}`.toLowerCase();
      return !query || hay.includes(query);
    }).filter((place) => {
      const full = state.places.find((item) => item.slug === place.slug);
      return !full || full.kind === "county";
    });
    if (!options.length) return;
    const box = document.createElement("optgroup");
    box.label = group.label || "Counties";
    options.forEach((place) => {
      const option = document.createElement("option");
      option.value = place.slug;
      option.textContent = place.name;
      box.append(option);
    });
    els.select.append(box);
  });
  if (previous && [...els.select.options].some((option) => option.value === previous)) {
    els.select.value = previous;
  }
}

function allIndicators() {
  const rows = [];
  (state.payload?.chapters || []).forEach((chapter) => {
    (chapter.indicators || []).forEach((indicator) => {
      rows.push({ chapter, indicator });
    });
  });
  return rows;
}

function applyManifest(manifest) {
  if (!manifest) return;
  els.department.value = manifest.department_name || els.department.value;
  els.hosted.value = manifest.hosted_url || els.hosted.value;
  if (manifest.theme?.primary_color) els.primary.value = manifest.theme.primary_color;
  if (manifest.theme?.accent_color) els.accent.value = manifest.theme.accent_color;
  state.chaptersOn = new Set(manifest.include_chapters || CHAPTERS.map((item) => item.slug));
  state.lhiOn = new Set(manifest.include_lhi_subchapters || LHI_FALLBACK.map((item) => item.id));
  const excluded = new Set((manifest.exclude_indicators || []).map((item) => String(item).toLowerCase()));
  state.indicatorsOn = new Set();
  allIndicators().forEach(({ indicator }) => {
    const key = indicatorKey(indicator);
    const title = String(indicator.name || "").toLowerCase();
    if (!excluded.has(key.toLowerCase()) && !excluded.has(title)) state.indicatorsOn.add(key);
  });
}

function enableAllFromPayload() {
  state.chaptersOn = new Set(CHAPTERS.map((item) => item.slug));
  const lhi = new Set();
  (state.payload?.chapters || []).forEach((chapter) => {
    (chapter.subchapters || []).forEach((sub) => lhi.add(lhiId(sub.id || sub.title)));
    (chapter.indicators || []).forEach((indicator) => {
      if (indicator.subchapter) lhi.add(lhiId(indicator.subchapter));
    });
  });
  state.lhiOn = lhi.size ? lhi : new Set(LHI_FALLBACK.map((item) => item.id));
  state.indicatorsOn = new Set(allIndicators().map(({ indicator }) => indicatorKey(indicator)));
}

function currentManifest() {
  const exclude = [];
  allIndicators().forEach(({ indicator }) => {
    if (!state.indicatorsOn.has(indicatorKey(indicator))) exclude.push(indicator.name);
  });
  return {
    place_slug: state.slug,
    county_name: state.countyName,
    department_name: els.department.value.trim() || `${state.countyName} Department of Health`,
    hosted_url: els.hosted.value.trim() || `https://${state.slug}.thruline.io`,
    theme: {
      primary_color: els.primary.value,
      accent_color: els.accent.value,
      logo_path: "assets/logos/county-logo.svg",
    },
    include_chapters: CHAPTERS.map((item) => item.slug).filter((slug) => state.chaptersOn.has(slug)),
    include_lhi_subchapters: [...state.lhiOn],
    exclude_indicators: exclude,
    include_narratives: true,
  };
}

function updateCli() {
  if (!state.slug) {
    els.cli.value = "python3 scripts/county_builder.py serve --from-live";
    return;
  }
  els.cli.value = `python3 scripts/county_builder.py build --config client-builds/${state.slug}.yml --out builds/${state.slug} --from-live`;
}

function updateStats() {
  const chapters = CHAPTERS.filter((item) => state.chaptersOn.has(item.slug)).length;
  const lhi = [...state.lhiOn].length;
  let included = 0;
  let excluded = 0;
  allIndicators().forEach(({ chapter, indicator }) => {
    const slug = chapterSlug(chapter);
    const chapterOn = state.chaptersOn.has(slug);
    const lhiOk = slug !== "leading-health-issues" || state.lhiOn.has(lhiId(indicator.subchapter));
    const on = chapterOn && lhiOk && state.indicatorsOn.has(indicatorKey(indicator));
    if (on) included += 1;
    else excluded += 1;
  });
  els.statChapters.textContent = String(chapters);
  els.statLhi.textContent = String(state.chaptersOn.has("leading-health-issues") ? lhi : 0);
  els.statIncluded.textContent = String(included);
  els.statExcluded.textContent = String(excluded);
}

function matchesQuery(indicator) {
  const query = els.indicatorSearch.value.trim().toLowerCase();
  if (!query) return true;
  return String(indicator.name || "").toLowerCase().includes(query);
}

function indicatorRow(indicator) {
  const key = indicatorKey(indicator);
  const row = document.createElement("label");
  row.className = "indicator";
  const box = document.createElement("input");
  box.type = "checkbox";
  box.checked = state.indicatorsOn.has(key);
  box.addEventListener("change", () => {
    if (box.checked) state.indicatorsOn.add(key);
    else state.indicatorsOn.delete(key);
    updateStats();
  });
  const text = document.createElement("span");
  text.textContent = indicator.name;
  row.append(box, text);
  return row;
}

function chapterCard(meta, chapter) {
  const card = document.createElement("article");
  card.className = "chapter-card";
  const head = document.createElement("div");
  head.className = "chapter-head";
  const toggle = document.createElement("button");
  toggle.type = "button";
  toggle.className = "toggle";
  const collapsed = state.collapsed.has(meta.slug);
  toggle.textContent = `${collapsed ? "▸" : "▾"} ${meta.title}`;
  toggle.addEventListener("click", () => {
    if (state.collapsed.has(meta.slug)) state.collapsed.delete(meta.slug);
    else state.collapsed.add(meta.slug);
    renderChapters();
  });
  const on = document.createElement("label");
  const box = document.createElement("input");
  box.type = "checkbox";
  box.checked = state.chaptersOn.has(meta.slug);
  box.addEventListener("change", () => {
    if (box.checked) state.chaptersOn.add(meta.slug);
    else state.chaptersOn.delete(meta.slug);
    updateStats();
  });
  on.append(box, document.createTextNode(" Include chapter"));
  head.append(toggle, on);
  card.append(head);
  if (collapsed) return card;

  const body = document.createElement("div");
  body.className = "chapter-body";
  const actions = document.createElement("div");
  actions.className = "row-actions";
  const selectAll = document.createElement("button");
  selectAll.type = "button";
  selectAll.textContent = "Select all";
  const clear = document.createElement("button");
  clear.type = "button";
  clear.textContent = "Clear";
  const keys = (chapter.indicators || []).map(indicatorKey);
  selectAll.addEventListener("click", () => {
    keys.forEach((key) => state.indicatorsOn.add(key));
    renderChapters();
  });
  clear.addEventListener("click", () => {
    keys.forEach((key) => state.indicatorsOn.delete(key));
    renderChapters();
  });
  actions.append(selectAll, clear);
  body.append(actions);

  if (meta.slug === "leading-health-issues") {
    const groups = new Map();
    (chapter.indicators || []).forEach((indicator) => {
      const id = lhiId(indicator.subchapter || "other");
      if (!groups.has(id)) groups.set(id, { id, title: indicator.subchapter || id, indicators: [] });
      groups.get(id).indicators.push(indicator);
    });
    const listed = (chapter.subchapters || []).map((sub) => lhiId(sub.id || sub.title));
    const order = listed.length ? listed : [...groups.keys()];
    order.forEach((id) => {
      const group = groups.get(id) || { id, title: id, indicators: [] };
      const sub = document.createElement("div");
      sub.className = "sub-card";
      const subHead = document.createElement("div");
      subHead.className = "sub-head";
      const title = document.createElement("strong");
      title.textContent = group.title;
      const subOn = document.createElement("label");
      const subBox = document.createElement("input");
      subBox.type = "checkbox";
      subBox.checked = state.lhiOn.has(id);
      subBox.addEventListener("change", () => {
        if (subBox.checked) state.lhiOn.add(id);
        else state.lhiOn.delete(id);
        updateStats();
      });
      subOn.append(subBox, document.createTextNode(" Include topic"));
      subHead.append(title, subOn);
      sub.append(subHead);
      const subBody = document.createElement("div");
      subBody.className = "sub-body";
      const subActions = document.createElement("div");
      subActions.className = "row-actions";
      const subAll = document.createElement("button");
      subAll.type = "button";
      subAll.textContent = "Select all";
      const subClear = document.createElement("button");
      subClear.type = "button";
      subClear.textContent = "Clear";
      const subKeys = group.indicators.map(indicatorKey);
      subAll.addEventListener("click", () => {
        subKeys.forEach((key) => state.indicatorsOn.add(key));
        renderChapters();
      });
      subClear.addEventListener("click", () => {
        subKeys.forEach((key) => state.indicatorsOn.delete(key));
        renderChapters();
      });
      subActions.append(subAll, subClear);
      subBody.append(subActions);
      group.indicators.filter(matchesQuery).forEach((indicator) => subBody.append(indicatorRow(indicator)));
      sub.append(subBody);
      body.append(sub);
    });
  } else {
    (chapter.indicators || []).filter(matchesQuery).forEach((indicator) => body.append(indicatorRow(indicator)));
  }
  card.append(body);
  return card;
}

function renderChapters() {
  els.list.replaceChildren();
  if (!state.payload) {
    const empty = document.createElement("p");
    empty.className = "empty";
    empty.textContent = "Choose a county to load its chapters.";
    els.list.append(empty);
    updateStats();
    return;
  }
  CHAPTERS.forEach((meta) => {
    const chapter = (state.payload.chapters || []).find((item) => chapterSlug(item) === meta.slug) || {
      id: meta.id,
      indicators: [],
      subchapters: [],
    };
    els.list.append(chapterCard(meta, chapter));
  });
  updateStats();
}

async function loadCounty(slug) {
  if (!slug) return;
  setStatus("Loading county…");
  const place = state.places.find((item) => item.slug === slug);
  state.slug = slug;
  state.countyName = place ? place.name : slug;
  const response = await fetch(`/api/place/${slug}`);
  const payload = await response.json();
  if (!response.ok) throw new Error(payload.error || "Could not load that county.");
  state.payload = payload;
  els.department.value = `${state.countyName} Department of Health`;
  els.hosted.value = `https://${slug}.thruline.io`;
  enableAllFromPayload();
  try {
    const manifestResponse = await fetch(`/api/manifest/${slug}`);
    if (manifestResponse.ok) applyManifest(await manifestResponse.json());
  } catch (error) {
    /* no saved manifest yet */
  }
  updateCli();
  renderChapters();
  setStatus(`Loaded ${state.countyName}.`);
}

async function saveManifest() {
  if (!state.slug) throw new Error("Choose a county first.");
  const response = await fetch("/api/manifest/save", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(currentManifest()),
  });
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || "Save failed.");
  setStatus(`Saved ${data.saved}.`);
}

async function buildBundle() {
  await saveManifest();
  const response = await fetch("/api/build", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ place_slug: state.slug, from_live: true }),
  });
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || "Build failed.");
  setStatus(`Built ${data.output}. Included ${data.indicators.included} indicators.`);
}

async function boot() {
  updateCli();
  try {
    const response = await fetch("/api/places");
    const index = await response.json();
    if (!response.ok) throw new Error(index.error || "Place list did not load.");
    state.places = Array.isArray(index.places) ? index.places : [];
    state.dropdown = index.dropdown && typeof index.dropdown === "object" ? index.dropdown : { all: [] };
    renderCountySelect();
    setStatus(`${state.places.filter((place) => place.kind === "county").length} counties available.`);
  } catch (error) {
    setStatus(error.message || "Could not load places. Start the server with --from-live if assets/places is empty.", true);
  }
}

els.search.addEventListener("input", renderCountySelect);
els.select.addEventListener("change", () => {
  loadCounty(els.select.value).catch((error) => setStatus(error.message, true));
});
els.indicatorSearch.addEventListener("input", renderChapters);
els.save.addEventListener("click", () => {
  saveManifest().catch((error) => setStatus(error.message, true));
});
els.build.addEventListener("click", () => {
  buildBundle().catch((error) => setStatus(error.message, true));
});
els.copy.addEventListener("click", async () => {
  try {
    await navigator.clipboard.writeText(els.cli.value);
    setStatus("Copied CLI command.");
  } catch (error) {
    els.cli.select();
    setStatus("Select the command and copy it.");
  }
});

boot();
