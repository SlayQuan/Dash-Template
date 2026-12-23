"""Picker, loading, and dashboard shell for the place report.

The markup is empty unless assets/places/index.json exists, which is how a
failed CHIRS query still publishes the current county home page.
"""

import html
from pathlib import Path

import yaml

import place_payloads

ROOT = Path(__file__).resolve().parent.parent
CONFIG_PATH = ROOT / "county-config.yml"


def _config():
    if not CONFIG_PATH.exists():
        return {}
    return yaml.safe_load(CONFIG_PATH.read_text(encoding="utf-8")) or {}


def _attr(value):
    return html.escape(" ".join(str(value or "").split()), quote=True)


def _date_label(value):
    text = str(value or "").strip()
    parts = text.split("-")
    months = [
        "January", "February", "March", "April", "May", "June",
        "July", "August", "September", "October", "November", "December",
    ]
    if len(parts) == 3 and all(part.isdigit() for part in parts):
        month = int(parts[1])
        if 1 <= month <= 12:
            return f"{months[month - 1]} {int(parts[2])}, {parts[0]}"
    return text


def markup(index_path=None):
    """The three-page shell, or "" when this build has no place index."""
    path = place_payloads.PLACES_DIR / "index.json" if index_path is None else Path(index_path)
    if not path.exists():
        return ""
    cfg = _config()
    county = cfg.get("county") or {}
    department = cfg.get("department") or {}
    attrs = " ".join([
        f'data-county="{_attr(county.get("name") or "")}"',
        f'data-cycle="{_attr(county.get("cycle") or "")}"',
        f'data-description="{_attr(cfg.get("description") or "")}"',
        f'data-department="{_attr(department.get("name") or "")}"',
        f'data-website="{_attr(department.get("website") or "")}"',
        f'data-email="{_attr(department.get("contact_email") or "")}"',
        f'data-updated="{_attr(_date_label(cfg.get("updated")))}"',
    ])
    raw = f"""
<script>
(function () {{
  var params = new URLSearchParams(location.search);
  var place = params.get("place") || "";
  if (!/^[a-z0-9]+(?:-[a-z0-9]+)*$/.test(place)) return;
  var cached = null;
  try {{ cached = sessionStorage.getItem("cha-place-v2:" + place); }} catch (e) {{}}
  document.documentElement.setAttribute("data-cha-boot", cached ? "dashboard" : "loading");
}})();
</script>
<div class="cha-flow" data-cha-flow {attrs}>
<section class="cha-hero cha-pick" data-cha-page="pick" aria-labelledby="cha-pick-title">
<p class="cha-eyebrow">Community Health Assessment</p>
<h1 id="cha-pick-title">Pick a place</h1>
<p class="cha-lede">Choose a New York county or region. The report uses the 2026 Community Health Indicator Reports. Search both, or limit the list to counties or regions. You can also choose a place from the list, then press Next.</p>
<p class="cha-place-error" data-cha-place-error role="alert" hidden></p>
<form class="cha-place-form" data-cha-place-form>
<fieldset class="cha-segment" role="radiogroup">
<legend>Place type</legend>
<label><input type="radio" name="cha-place-kind" value="all" checked> <span>All</span></label>
<label><input type="radio" name="cha-place-kind" value="county"> <span>Counties</span></label>
<label><input type="radio" name="cha-place-kind" value="region"> <span>Regions</span></label>
</fieldset>
<div class="cha-combo">
<label for="cha-place-search">Search counties and regions</label>
<input id="cha-place-search" class="cha-combo-input" type="text" role="combobox" autocomplete="off" spellcheck="false" aria-autocomplete="list" aria-expanded="false" aria-controls="cha-place-list" aria-haspopup="listbox">
<ul id="cha-place-list" class="cha-combo-list" role="listbox" hidden></ul>
</div>
<p id="cha-place-status" class="visually-hidden" aria-live="polite"></p>
<div class="cha-place-select">
<label for="cha-place-select">Choose from the list</label>
<select id="cha-place-select" name="place">
<option value="">Choose a place</option>
</select>
</div>
<button type="button" class="cha-place-next" id="cha-place-next" disabled>Next</button>
</form>
</section>
<section data-cha-page="loading" hidden aria-labelledby="cha-loading-title">
<h1 id="cha-loading-title" tabindex="-1">Generating the report</h1>
<p id="cha-loading-status" aria-live="polite" aria-atomic="true">Pulling indicators…</p>
<ol class="cha-steps">
<li data-step="pull"><span class="visually-hidden" data-mark>Current. </span>Pulling indicators</li>
<li data-step="charts"><span class="visually-hidden" data-mark></span>Building charts</li>
<li data-step="glance"><span class="visually-hidden" data-mark></span>Writing at-a-glance</li>
</ol>
</section>
<div data-cha-page="dashboard" hidden>
<p class="cha-change"><button type="button" data-cha-change>Choose another place</button></p>
<header class="cha-hero" data-cha-dash-hero></header>
<section class="cha-section" data-cha-dash-glance></section>
<section class="cha-section" aria-labelledby="cha-dash-howto">
<h2 id="cha-dash-howto">How to read the charts</h2>
<ul class="cha-howto">
<li><span class="cha-swatch cha-swatch-solid" aria-hidden="true"></span><span><strong>Solid bars</strong> are this place. <strong>Striped bars</strong> are the comparison, usually New York State excluding New York City. The name is written on the chart and in the table, not only by color. When the file has more than one year, Trend over time draws this place as a solid line and the comparison as a dashed line.</span></li>
<li><span class="cha-howto-mark" aria-hidden="true">vs</span><span><strong>Higher and lower</strong> mean this place's number is larger or smaller than the comparison. They are not a grade.</span></li>
<li><span class="cha-howto-mark" aria-hidden="true">*</span><span><strong>Suppressed</strong> withholds a number. It is not zero. These charts do not have an event count, so a shown number is marked Not assessed.</span></li>
</ul>
</section>
<div data-cha-dash-chapters></div>
</div>
<noscript><p>This place search needs JavaScript. The published Orange County chapters are in the menu.</p></noscript>
</div>
"""
    return "\n".join(line.lstrip() for line in raw.strip().splitlines())
