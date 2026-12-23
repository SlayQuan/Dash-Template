"""
render_helpers.py — import these in any chapter to draw consistent
tables and figures straight from the JSON the converter produced.

In a chapter .qmd Python cell:

    import sys; sys.path.append("../scripts")
    from render_helpers import load, figure, table
    data = load("06-mortality")          # loads data/json/06-mortality.json
    table(data, number=1)                # renders table #1 for this chapter
    figure(data, number=1)               # renders figure #1 for this chapter

`table()` and `figure()` return HTML that Quarto wraps with the cell's
tbl-cap / fig-cap, so cross-references keep working. Figure colors come
from county-config.yml. Captions and alt text come from each data row
through caption_for() and alt_text_for().

A figure is an interactive Plotly comparison chart plus a real HTML data
table of the same numbers (the table is what screen readers and keyboard
users get). "Higher" and "lower" describe the county number. They are
not a grade.
"""

import html
import json
import math
from pathlib import Path

import yaml

import geographies
import lhi_structure
import narrative_gen
import reliability

ROOT = Path(__file__).resolve().parent.parent
JSON_DIR = ROOT / "data" / "json"
CONFIG_PATH = ROOT / "county-config.yml"
# Written by `python scripts/chapter_gen.py pages` when the county has a chapter
# plan. When it exists, the home page lists the plan's chapters instead of 05-09.
PLAN_CHAPTERS_PATH = ROOT / "chapters" / "assessment" / "_chapters.json"
NOT_SORTED = "not-yet-sorted"

SUPPRESSED_LABEL = "Suppressed"   # shown when the value was hidden for a small count

# Home-page chapter index. Keep this aligned with the sidebar in _quarto.yml.
# With a chapter plan, "The assessment" comes from PLAN_CHAPTERS_PATH instead
# (see _chapter_groups), and the cards are numbered in order.
CHAPTERS = [
    ("About", [
        ("chapters/00-acknowledgments.html", "00", "Acknowledgments", "People and partners who built this assessment."),
        ("chapters/01-letter.html", "01", "Letter from the director", "Why this assessment matters, in the director's words."),
        ("chapters/02-data-sources.html", "02", "Data sources", "Where the numbers come from and how to read them."),
        ("chapters/03-executive-summary.html", "03", "Executive summary", "The county's health story in a few pages."),
        ("chapters/04-health-department.html", "04", "The health department", "What the department does, and how to reach it."),
    ]),
    ("The assessment", [
        ("chapters/05-demographics.html", "05", "Demographics", "Who lives here."),
        ("chapters/06-mortality.html", "06", "Mortality", "How long residents live, and the leading causes of death."),
        ("chapters/07-sdoh.html", "07", "Social determinants of health", "Conditions where people live, work, and learn."),
        ("chapters/08-leading-health-issues.html", "08", "Leading health issues", "Illnesses that affect the most people."),
        ("chapters/09-health-behaviors.html", "09", "Health behaviors", "Smoking, activity, drinking, and weight."),
    ]),
    ("Prioritization", [
        ("chapters/10-hanlon-method.html", "10", "Hanlon method", "How health issues were scored."),
        ("chapters/11-health-summit.html", "11", "Health summit", "What partners chose together."),
        ("chapters/12-community-input.html", "12", "Community input", "What residents said matters."),
        ("chapters/13-triangulate-data.html", "13", "Bringing the data together", "Where the sources agree."),
    ]),
    ("Next steps", [
        ("chapters/14-improvement-foundation.html", "14", "Foundation for improvement", "The starting line for the community health plan."),
        ("chapters/15-appendices.html", "15", "Appendices", "Methods, tables, and extra detail."),
    ]),
]

SPOTLIGHTS = [
    ("06-mortality", "Mortality", "chapters/06-mortality.html"),
    ("07-sdoh", "Social determinants", "chapters/07-sdoh.html"),
    ("08-leading-health-issues", "Health issues", "chapters/08-leading-health-issues.html"),
    ("09-health-behaviors", "Health behaviors", "chapters/09-health-behaviors.html"),
]


class _Html:
    """Quarto displays this as HTML, then applies tbl-cap / fig-cap on the cell."""

    def __init__(self, markup, plain=""):
        self._html = markup
        self._text = plain

    def _repr_html_(self):
        return self._html

    def __str__(self):
        return self._text or self._html


EMPTY_NOTE = "No data loaded for this chapter yet."


def _empty_note():
    return f'<p class="cha-empty" role="note">{EMPTY_NOTE}</p>'


def default_place():
    """county.name from county-config.yml. This site starts on Orange County."""
    county = _config().get("county") or {}
    name = " ".join(str(county.get("name") or "").split())
    return name or "Orange County"


def select_published_geography(data, default=None):
    """Keep one geography for the static page.

    A chapter file with several counties would otherwise print every county
    in a stack. The default county is shown. If it is missing, the first
    geography in the file is shown so the chapter is not blank. The geography
    menu, when assets/geographies.json exists, swaps the numbers in the browser.
    """
    if not data:
        return data
    seen = []
    for item in data:
        geo = " ".join(str(item.get("geography") or "").split())
        if geo and geo.casefold() not in {name.casefold() for name in seen}:
            seen.append(geo)
    if len(seen) <= 1:
        return data
    wanted = (default if default is not None else default_place()).casefold()
    chosen = [
        item for item in data
        if " ".join(str(item.get("geography") or "").split()).casefold() == wanted
    ]
    if chosen:
        return chosen
    first = seen[0].casefold()
    return [
        item for item in data
        if " ".join(str(item.get("geography") or "").split()).casefold() == first
    ]


def load(chapter):
    """Load a chapter's indicator list from JSON written by fetch_from_athena.py."""
    path = JSON_DIR / f"{chapter}.json"
    if not path.exists():
        return []
    data = json.loads(path.read_text(encoding="utf-8")) or []
    return select_published_geography(data)


def geography_picker():
    """Retired. The home page is the place search, then a per-place dashboard.

    The old dropdown swapped the latest year in place. assets/places/<slug>.json
    is the report for a county or region now.
    """
    return ""


def _config():
    if not CONFIG_PATH.exists():
        return {}
    return yaml.safe_load(CONFIG_PATH.read_text(encoding="utf-8")) or {}


def _pick(data, number, kind):
    matches = [d for d in data if d.get("type") == kind and int(d["number"]) == int(number)]
    if not matches:
        raise ValueError(f"No {kind} #{number} found in this chapter's data.")
    return matches[0]


def _esc(value):
    if value is None:
        return ""
    return html.escape(str(value), quote=True)


def _blank_reason(value):
    if value is None:
        return ""
    if isinstance(value, float) and math.isnan(value):
        return ""
    text = str(value).strip()
    if text.lower() in {"", "none", "nan"}:
        return ""
    return text


def reliability_of(item):
    """Stored rating from fetch, or a fresh rating when the row still has inputs."""
    stored = _blank_reason(item.get("reliability"))
    if stored in reliability.LABELS:
        return reliability.Rating(stored, _blank_reason(item.get("reliability_reason")))
    return reliability.rate_estimate(item, _config())


def _is_suppressed(item):
    return reliability_of(item).label == "Suppress"


def _number(value):
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        try:
            return float(text)
        except ValueError:
            return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if number != number:  # NaN
        return None
    return number


def fmt_number(value):
    """Display a measure without trailing float noise (12.500000)."""
    number = _number(value)
    if number is None:
        return None
    if abs(number - round(number)) < 1e-9:
        return f"{int(round(number)):,}"
    return f"{number:,.1f}"


def _blank(value):
    """True when a JSON field has no text to show (null, NaN, or blank)."""
    if value is None:
        return True
    if isinstance(value, float) and math.isnan(value):
        return True
    text = str(value).strip()
    return text == "" or text.lower() in {"none", "nan"}


def _shown(item):
    """The value to display: the number, or a withheld / missing label."""
    if _is_suppressed(item):
        return SUPPRESSED_LABEL
    shown = fmt_number(item.get("value"))
    return shown if shown is not None else "Not available"


def _comparison_number(item):
    return _number(item.get("comparison_value"))


def _difference(item):
    """Neutral wording. Higher means the county number is larger, not better or worse."""
    if _is_suppressed(item):
        return "Not available"
    county = _number(item.get("value"))
    other = _comparison_number(item)
    if county is None or other is None:
        return "No comparison reported"
    delta = county - other
    shown = fmt_number(abs(delta))
    if shown in {None, "0"}:
        return "About the same"
    return f"{shown} higher" if delta > 0 else f"{shown} lower"


def _difference_sentence(item):
    label = (item.get("comparison_label") or "the comparison").strip()
    if _is_suppressed(item):
        return "The county number is suppressed and is not compared."
    if _comparison_number(item) is None:
        return "No comparison was reported for this indicator."
    diff = _difference(item)
    if diff == "About the same":
        return f"About the same as {label}."
    if diff == "No comparison reported":
        return "No comparison was reported for this indicator."
    return f"{diff} than {label}."


def _unit(item):
    unit = item.get("unit")
    if unit is None:
        return ""
    text = str(unit).strip()
    return "" if text.lower() in {"", "none", "nan"} else text


def _with_unit(shown, item):
    if shown in {SUPPRESSED_LABEL, "Not available"}:
        return shown
    unit = _unit(item)
    return f"{shown} {unit}".strip() if unit else shown


def _as_item(data, number, kind):
    """caption_for(data, number, kind) or caption_for(item) from inside a helper."""
    if number is None and isinstance(data, dict):
        return data
    return _pick(data, number, kind)


def caption_for(data, number=None, kind=None):
    """Caption from the data row: caption, or the indicator name when caption is blank."""
    item = _as_item(data, number, kind)
    if _blank(item.get("caption")):
        return str(item.get("indicator_name") or "Figure")
    return str(item["caption"]).strip()


def alt_text_for(data, number=None, kind=None):
    """Alt text from the data row. A blank alt_text falls back to a description of that row."""
    item = _as_item(data, number, kind)
    if _blank(item.get("alt_text")):
        return _generated_alt(item)
    text = str(item["alt_text"]).strip()
    rating = reliability_of(item).label
    if "Reliability:" not in text:
        text = f"{text} Reliability: {rating}."
    return text


def _generated_alt(item):
    name = str(item.get("indicator_name") or "Indicator").strip()
    year = item.get("year")
    year_bit = f" in {year}" if year not in (None, "") else ""
    place = str(item.get("geography") or "The county").strip()
    if _is_suppressed(item):
        reason = reliability_of(item).reason
        detail = f" {reason}" if reason else ""
        return (
            f"{name}{year_bit} is suppressed for {place}.{detail} "
            "A suppressed value is not zero. Reliability: Suppress."
        )
    county = _with_unit(_shown(item), item)
    sentence = f"{name}{year_bit}. {place}: {county}."
    other = _comparison_number(item)
    if other is not None:
        label = str(item.get("comparison_label") or "Comparison").strip()
        sentence += f" {label}: {_with_unit(fmt_number(other), item)}."
        sentence += " " + _difference_sentence(item)
    else:
        sentence += " No comparison was reported."
    sentence += f" Reliability: {reliability_of(item).label}."
    return sentence


def _source_html(item):
    """The source name. When a citation URL is present, the name is the link text."""
    source = item.get("source")
    if not source or str(source).strip().lower() in {"", "nan", "none"}:
        return ""
    label = _esc(source)
    url = str(item.get("source_url") or "").strip()
    if url.startswith("https://") or url.startswith("http://"):
        return f'<a href="{_esc(url)}">{label}</a>'
    return label


def _meta_html(item):
    bits = []
    source_html = _source_html(item)
    if source_html:
        bits.append(f'<span class="cha-meta-label">Source</span> {source_html}')
    year = item.get("year")
    if year not in (None, ""):
        bits.append(f'<span class="cha-meta-label">Year</span> <span data-cha-role="year">{_esc(year)}</span>')
    place = item.get("geography")
    if place:
        bits.append(f'<span class="cha-meta-label">Place</span> <span data-cha-role="place">{_esc(place)}</span>')
    sep = ' <span class="cha-meta-dot" aria-hidden="true">·</span> '
    html_bits = f'<p class="cha-meta">{sep.join(bits)}</p>' if bits else ""
    notes = item.get("notes")
    notes_html = ""
    if notes and str(notes).strip() and str(notes).strip().lower() not in {"nan", "none"}:
        notes_html = f'<p class="cha-notes"><span class="cha-meta-label">Notes</span> {_esc(notes)}</p>'
    return html_bits + notes_html


def _reliability_html(item):
    """Text label plus color. The reason is in the cell, not only in the color."""
    rating = reliability_of(item)
    slug = {
        "Reportable": "reportable",
        "Caution": "caution",
        "Suppress": "suppress",
        "Not assessed": "unknown",
    }[rating.label]
    reason = f'<span class="cha-reliability-reason">{_esc(rating.reason)}</span>' if rating.reason else ""
    return (
        f'<span class="cha-reliability">'
        f'<span class="cha-badge cha-badge-{slug}">{_esc(rating.label)}</span>'
        f"{reason}</span>"
    )


def _rows(item):
    """County row, and a comparison row when one was reported."""
    rows = [{
        "key": "place",
        "label": str(item.get("geography") or "County"),
        "pattern": "solid",
        "value": None if _is_suppressed(item) else _number(item.get("value")),
        "text": _shown(item),
    }]
    other = _comparison_number(item)
    if other is not None:
        rows.append({
            "key": "comparison",
            "label": str(item.get("comparison_label") or "Comparison"),
            "pattern": "stripe",
            "value": other,
            "text": fmt_number(other),
        })
    return rows


def _table_html(item, standalone, charted=False, region_id="", caption_text=None):
    rows = _rows(item)
    place = rows[0]["label"]
    has_comparison = len(rows) > 1
    name = str(item.get("indicator_name") or "Indicator")
    # Quarto strips classes on <caption>, so the wrapper class carries the style.
    if standalone:
        wrap = "cha-table-wrap"
        caption_text = str(item.get("caption") or name)
        caption = f"<caption>{_esc(caption_text)}</caption>"
    elif charted:
        wrap = "cha-table-wrap cha-caption-label"
        label = caption_text or name
        caption = f"<caption>Data table. {_esc(label)}</caption>"
    else:
        wrap = "cha-table-wrap cha-caption-sr"
        caption = f"<caption>{_esc(name)}</caption>"

    place_note = ' <span class="visually-hidden">(solid bar)</span>' if charted else ""
    comp_note = ' <span class="visually-hidden">(striped bar)</span>' if charted else ""
    head = [
        "<thead><tr>",
        '<th scope="col">Measure</th>',
        f'<th scope="col" data-cha-role="place-label">{_esc(place)}{place_note}</th>',
    ]
    if has_comparison:
        comp = rows[1]["label"]
        head.append(f'<th scope="col" data-cha-role="comparison-label">{_esc(comp)}{comp_note}</th>')
        unit = _unit(item)
        unit_sr = f' <span class="visually-hidden">in {_esc(unit)}</span>' if unit else ""
        head.append(f"<th scope=\"col\">Difference{unit_sr}</th>")
    head.append('<th scope="col">Reliability</th>')
    head.append("</tr></thead>")

    def cell(label, text, markup=False, role=""):
        content = text if markup else _esc(text)
        role_attr = f' data-cha-role="{role}"' if role else ""
        return (
            f'<td><span class="cha-cell-label" aria-hidden="true">{_esc(label)}</span>'
            f'<span class="cha-cell-value"{role_attr}>{content}</span></td>'
        )

    place_cell = _esc(_with_unit(rows[0]["text"], item))
    body = [
        "<tbody><tr>",
        f'<th scope="row">{_esc(name)}</th>',
        cell(place, place_cell, role="place-value"),
    ]
    if has_comparison:
        body.append(cell(rows[1]["label"], _esc(_with_unit(rows[1]["text"], item)), role="comparison-value"))
        body.append(cell("Difference", _esc(_difference(item)), role="difference"))
    elif not _is_suppressed(item):
        # Keep a single explicit statement so a missing comparison is not a blank cell.
        pass
    body.append(cell("Reliability", _reliability_html(item), markup=True))
    body.append("</tr></tbody>")

    region = _esc(f"{name} data")
    note = ""
    if not has_comparison and not _is_suppressed(item):
        note = '<p class="cha-notes">No comparison was reported for this indicator.</p>'
    if _is_suppressed(item):
        note = (
            '<p class="cha-notes">Suppressed withholds this number. '
            "It is not a value of zero.</p>"
        )
    id_attr = f' id="{_esc(region_id)}"' if region_id else ""
    return (
        f'<div class="{wrap}"{id_attr} tabindex="0" role="region" aria-label="{region}">'
        f'<table class="cha-table">{caption}{"".join(head)}{"".join(body)}</table>'
        f"</div>{note}{_meta_html(item)}"
    )


def _legend_html(rows):
    items = []
    for row in rows:
        kind = "striped bar" if row["pattern"] == "stripe" else "solid bar"
        swatch = "cha-swatch-stripe" if row["pattern"] == "stripe" else "cha-swatch-solid"
        items.append(
            "<li>"
            f'<span class="cha-swatch {swatch}" aria-hidden="true"></span>'
            f"{_esc(row['label'])} ({kind})"
            "</li>"
        )
    if not items:
        return ""
    return f'<ul class="cha-legend">{"".join(items)}</ul>'


def _bars_html(item, rows):
    """HTML bars are the chart when JavaScript is off. Plot replaces them when it loads."""
    if _is_suppressed(item):
        reason = reliability_of(item).reason or "The number is withheld."
        return (
            '<div class="cha-suppressed" role="note">'
            f"<p><strong>Suppressed.</strong> {_esc(reason)} "
            "It is not zero.</p>"
            "</div>"
        )
    if not rows or rows[0]["value"] is None:
        return (
            '<div class="cha-suppressed" role="note">'
            "<p><strong>Not available.</strong> This estimate was not published.</p>"
            "</div>"
        )
    values = [row["value"] for row in rows if row["value"] is not None]
    peak = max(max(values), 0) or 1
    year = item.get("year") or ""
    unit = _unit(item)
    bars = []
    for row in rows:
        if row["value"] is None:
            continue
        width = max(0, row["value"]) / peak * 100
        kind = "striped bar" if row["pattern"] == "stripe" else "solid bar"
        fill = "cha-fill-stripe" if row["pattern"] == "stripe" else "cha-fill-solid"
        tip = f"{row['label']}: {row['text']}"
        if unit:
            tip += f" {unit}"
        if year:
            tip += f", {year}"
        tip += f". {kind.capitalize()}."
        role = "bar-place" if row["key"] == "place" else "bar-comparison"
        bars.append(
            '<div class="cha-bar-row">'
            f'<span class="cha-bar-name" data-cha-role="{role}">{_esc(row["label"])}</span>'
            '<span class="cha-bar-track" aria-hidden="true">'
            f'<span class="cha-bar-fill {fill}" style="width:{width:.4f}%"></span>'
            "</span>"
            f'<span class="cha-bar-value" data-cha-role="{role}-value">{_esc(row["text"])}</span>'
            f'<span class="cha-tip" role="tooltip">{_esc(tip)}</span>'
            "</div>"
        )
    axis = f'<p class="cha-axis">{_esc(unit)}</p>' if unit else ""
    return f'<div class="cha-bars">{"".join(bars)}{axis}</div>'


def _year_text(item):
    year = item.get("year")
    if year in (None, ""):
        return "Not reported"
    number = _number(year)
    if number is not None and abs(number - round(number)) < 1e-9:
        return str(int(round(number)))
    return str(year).strip()


def _comparison_phrase(item, rows):
    """County vs comparison, using the geography names on the row."""
    place = rows[0]["label"]
    place_value = _with_unit(rows[0]["text"], item)
    if len(rows) < 2:
        return "No comparison reported"
    other = rows[1]["label"]
    other_value = _with_unit(rows[1]["text"], item)
    return f"{place} {place_value} compared with {other} {other_value}"


def _chart_font():
    look = _config().get("look") or {}
    name = " ".join(str(look.get("font_body") or "Source Sans 3").split()) or "Source Sans 3"
    return f'"{name}", "Segoe UI", sans-serif'


def _series_colors():
    """Light-mode series colors derived from county-config.yml (WCAG-checked)."""
    from build_theme import derive

    colors = _config().get("colors") or {}
    primary = str(colors.get("primary") or "#0C3C5C")
    secondary = str(colors.get("secondary") or "#0E6B62")
    accent = str(colors.get("accent") or "#9A4518")
    light, _dark = derive(primary, secondary, accent)
    return light


def _plotly_spec(item, rows):
    """Plotly figure JSON. Names, caption, and alt text all come from the row."""
    import plotly.graph_objects as go

    light = _series_colors()
    font = _chart_font()
    rating_label = reliability_of(item).label
    plotted = [row for row in rows if row["value"] is not None]
    labels = [row["label"] for row in plotted]
    values = [row["value"] for row in plotted]
    year = _year_text(item)
    comparison = _comparison_phrase(item, rows)
    unit = _unit(item)
    customdata = []
    series = []
    shapes = []
    solidity = []
    colors = []
    for row in plotted:
        kind = "striped bar" if row["pattern"] == "stripe" else "solid bar"
        shown = _with_unit(row["text"], item)
        customdata.append([shown, comparison, year, kind, rating_label])
        series.append("b" if row["pattern"] == "stripe" else "a")
        shapes.append("/" if row["pattern"] == "stripe" else "")
        solidity.append(0.42 if row["pattern"] == "stripe" else 0)
        colors.append(light["series_b"] if row["pattern"] == "stripe" else light["series_a"])

    hover = (
        "<b>%{y}</b> (%{customdata[3]})<br>"
        "Value: %{customdata[0]}<br>"
        "Comparison: %{customdata[1]}<br>"
        "Year: %{customdata[2]}<br>"
        "Reliability: %{customdata[4]}<extra></extra>"
    )
    fig = go.Figure(go.Bar(
        orientation="h",
        y=labels,
        x=values,
        text=[row["text"] for row in plotted],
        textposition="outside",
        textfont=dict(color=light["ink"], family=font, size=15),
        cliponaxis=False,
        marker=dict(
            color=colors,
            line=dict(width=0),
            pattern=dict(
                shape=shapes,
                solidity=solidity,
                fgcolor=light["ink"],
                fillmode="overlay",
                size=8,
            ),
        ),
        customdata=customdata,
        hovertemplate=hover,
        meta={"series": series},
        showlegend=False,
    ))
    xaxis = dict(
        rangemode="tozero",
        automargin=True,
        fixedrange=True,
        zeroline=False,
        gridcolor=light["grid"],
        tickfont=dict(color=light["ink"], family=font, size=14),
    )
    if unit:
        xaxis["title"] = dict(text=unit, font=dict(color=light["ink"], family=font, size=14))
    fig.update_layout(
        template=None,
        autosize=True,
        height=max(200, 96 + 72 * len(plotted)),
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        font=dict(family=font, size=15, color=light["ink"]),
        margin=dict(l=4, r=64, t=8, b=28),
        bargap=0.38,
        showlegend=False,
        xaxis=xaxis,
        yaxis=dict(
            automargin=True,
            fixedrange=True,
            autorange="reversed",
            tickfont=dict(color=light["ink"], family=font, size=15),
        ),
        hoverlabel=dict(
            bgcolor=light["surface"],
            bordercolor=light["line"],
            font=dict(color=light["ink"], family=font, size=14),
            align="left",
        ),
    )
    payload = fig.to_plotly_json()
    layout = payload.get("layout") or {}
    layout.pop("template", None)
    return {
        "data": payload.get("data") or [],
        "layout": layout,
        "config": {
            "responsive": True,
            "displayModeBar": False,
            "displaylogo": False,
            "staticPlot": False,
        },
        "alt": alt_text_for(item),
    }


def _figure_html(item, standalone):
    rows = _rows(item)
    alt = alt_text_for(item)
    chart_id = f"cha-plot-{item.get('chapter')}-{item.get('number')}"
    table_id = f"{chart_id}-data"
    caption = ""
    if standalone:
        caption = f"<figcaption>{_esc(caption_for(item))}</figcaption>"
    table = _table_html(
        item,
        standalone=False,
        charted=True,
        region_id=table_id,
        caption_text=caption_for(item),
    )
    legend = "" if _is_suppressed(item) else _legend_html(rows)
    described = f' aria-describedby="{_esc(table_id)}"'
    hidden = _is_suppressed(item) or not rows or rows[0]["value"] is None
    if hidden:
        plot = (
            f'<div class="cha-plot" id="{_esc(chart_id)}" role="group" tabindex="0" '
            f'aria-label="{_esc(alt)}"{described}>{_bars_html(item, rows)}</div>'
        )
    else:
        spec = html.escape(
            json.dumps(_plotly_spec(item, rows), ensure_ascii=False, separators=(",", ":")),
            quote=True,
        )
        plot = (
            f'<div class="cha-plot" id="{_esc(chart_id)}" data-cha-plotly="{spec}" '
            f'role="group" tabindex="0" aria-label="{_esc(alt)}"{described}>'
            f"{_bars_html(item, rows)}</div>"
        )
    block = f'<div class="cha-viz">{plot}{legend}{table}</div>'
    if standalone:
        return f'<figure class="cha-figure">{block}{caption}</figure>'
    return block


def table(data, number):
    """Render a comparison table for Quarto to caption with tbl-cap."""
    item = _pick(data, number, "table")
    return _Html(_table_html(item, standalone=False), _generated_alt(item))


def figure(data, number):
    """Render a Plotly comparison chart plus its data table for Quarto to caption with fig-cap."""
    item = _pick(data, number, "figure")
    return _Html(_figure_html(item, standalone=False), alt_text_for(item))


def sample_banner():
    """A banner when county-config.yml sets sample_data: true. Empty otherwise."""
    if not _config().get("sample_data"):
        return ""
    return (
        '<p class="cha-sample" role="note"><strong>Sample data.</strong> '
        "These figures are a preview of the template. They are not official "
        "county statistics. Replace them before publishing.</p>"
    )


def _stat_card(item, kicker, href):
    shown = _shown(item)
    unit = _unit(item)
    sentence = _difference_sentence(item)
    year = item.get("year")
    year_html = (
        f' · <span data-cha-role="year">{_esc(year)}</span>' if year not in (None, "") else ""
    )
    value_html = _esc(shown)
    unit_html = f' <span class="cha-stat-unit">{_esc(unit)}</span>' if unit and shown != SUPPRESSED_LABEL else ""
    key = geographies.indicator_key(item.get("indicator_name"))
    attrs = f' data-cha-indicator="{_esc(key)}" data-cha-unit="{_esc(unit)}"'
    inner = (
        f'<p class="cha-stat-kicker">{_esc(kicker)}{year_html}</p>'
        f'<p class="cha-stat-value"><span class="cha-stat-num" data-cha-role="value">{value_html}</span>{unit_html}</p>'
        f'<p class="cha-stat-name">{_esc(item.get("indicator_name") or "")}</p>'
        f'<p class="cha-stat-rating">{_reliability_html(item)}</p>'
        f'<p class="cha-stat-delta" data-cha-role="delta">{_esc(sentence)}</p>'
        f'<p class="cha-stat-place" data-cha-role="place">{_esc(item.get("geography") or "")}</p>'
    )
    if href:
        return f'<a class="cha-stat" href="{_esc(href)}"{attrs}>{inner}</a>'
    return f'<article class="cha-stat"{attrs}>{inner}</article>'


def stat_row(data, href="", limit=3):
    """Big-number cards for the first indicators in a chapter."""
    picked = []
    seen = set()
    for item in data:
        if len(picked) >= limit:
            break
        name = str(item.get("indicator_name") or "")
        if name in seen:
            continue
        seen.add(name)
        picked.append(item)
    if not picked:
        return ""
    cards = "".join(_stat_card(item, "At a glance", href or "#") for item in picked)
    return f'<div class="cha-stats">{cards}</div>'


def _indicator_groups(data):
    """One group per indicator name, in file order. Figure is preferred for display."""
    groups = []
    index = {}
    for item in data:
        name = str(item.get("indicator_name") or "")
        if name not in index:
            index[name] = len(groups)
            groups.append([])
        groups[index[name]].append(item)
    return groups


def _md_heading(title, anchor):
    """A Markdown section heading, so Quarto numbers it and lists it under "On this page"."""
    text = str(title or "Other").strip()
    for ch in "\\`*_[]<>#":
        text = text.replace(ch, "\\" + ch)
    ident = "".join(c for c in str(anchor or "") if c.isalnum() or c in "-_")
    return f"## {text}" + (f" {{#{ident}}}" if ident else "")


def _lhi_unique_rows(data):
    seen = set()
    rows = []
    for item in data:
        name = " ".join(str(item.get("indicator_name") or "").split())
        key = name.casefold()
        if not name or key in seen:
            continue
        seen.add(key)
        rows.append(item)
    return rows


def _lhi_overview(data):
    """Chapter homepage: plain-language summary and a card for each topic."""
    tree = lhi_structure.tree_from_placements(_lhi_unique_rows(data))
    place = ((_config().get("county") or {}).get("name") or "this county").strip()
    total = sum(item["indicators"] for item in tree)
    cards = []
    for item in tree:
        subsections = "".join(
            f"<li>{_esc(child['title'])}</li>" for child in item.get("subsections") or []
        )
        count = item["indicators"]
        label = "indicator" if count == 1 else "indicators"
        cards.append(
            f'<a class="cha-lhi-card" href="#{_esc(item["id"])}" data-lhi="{_esc(item["id"])}">'
            f'<h3>{_esc(item["title"])}</h3>'
            f'<p class="cha-lhi-card-count">{count} {label}</p>'
            f'<ul class="cha-lhi-card-subs">{subsections}</ul>'
            f"</a>"
        )
    return (
        '<section class="cha-lhi-home" id="overview" data-lhi-home>'
        '<h2>What this chapter covers</h2>'
        f"<p>Leading health issues covers the major chronic, infectious, "
        f"maternal and child, and occupational health conditions tracked for "
        f"{_esc(place)}. The chapter holds {total} indicators, grouped into "
        f"health topics. Choose a topic to see its subsections and charts.</p>"
        f'<div class="cha-lhi-cards">{"".join(cards)}</div>'
        "</section>"
    )


def render_chapter(chapter, href=""):
    """Every indicator in a chapter, in file order. Empty when Athena wrote no rows.

    Each indicator is stored as a table and a figure. The figure already
    includes the data table, so the page shows the figure once.

    Rows sorted by a chapter plan carry a "section"; each new section starts
    with a Markdown heading, and the indicator headings move one level down.
    With no plan, a lookup subchapter or subsection is an HTML heading instead.
    A heading is written only when a row in the file has that section, so a
    source that is not in the file leaves no empty heading.
    """
    data = load(chapter)
    if not data:
        return _empty_note()
    parts = []
    picker = geography_picker()
    if picker:
        parts.append(picker)
    narrative = narrative_gen.load_default_narrative(chapter)
    if narrative and narrative.get("chapter_opening"):
        parts.append(narrative_gen.narrative_html(narrative["chapter_opening"], "opening"))
    sectioned = any(item.get("section") for item in data)
    lhi_home = (
        chapter == lhi_structure.CHAPTER_ID
        and not sectioned
        and any(_blank_reason(item.get("subchapter")) for item in data)
    )
    if lhi_home:
        parts.append(_lhi_overview(data))
    else:
        parts.append(stat_row(data, href=href or f"{chapter}.html", limit=3))
    current_section = None
    current_subchapter = None
    current_sub = None
    topic_open = False
    for items in _indicator_groups(data):
        figure = next((item for item in items if item.get("type") == "figure"), None)
        table_row = next((item for item in items if item.get("type") == "table"), None)
        item = figure or table_row or items[0]
        if sectioned:
            key = (item.get("section"), item.get("section_id"))
            if key != current_section:
                current_section = key
                # Blank lines around the heading so Pandoc reads it as Markdown, not HTML.
                parts.append("\n" + _md_heading(item.get("section"), item.get("section_id")) + "\n")
            heading = "h3"
        else:
            group = next(
                (_blank_reason(row.get("subchapter")) for row in items if _blank_reason(row.get("subchapter"))),
                "",
            )
            sub = next(
                (_blank_reason(row.get("subsection")) for row in items if _blank_reason(row.get("subsection"))),
                "",
            )
            if group and group != current_subchapter:
                if topic_open:
                    parts.append("</section>")
                    topic_open = False
                if lhi_home:
                    slug = lhi_structure.slug_for(group)
                    parts.append(
                        f'<section class="cha-lhi-topic" id="{_esc(slug)}" data-lhi-topic="{_esc(slug)}">'
                    )
                    topic_open = True
                parts.append(f'<h2 class="cha-subchapter">{_esc(group)}</h2>')
                current_subchapter = group
                current_sub = None
            if sub and sub != current_sub:
                level = "h3" if group else "h2"
                parts.append(f'<{level} class="cha-subsection">{_esc(sub)}</{level}>')
                current_sub = sub
            if group:
                heading = "h4" if sub else "h3"
            else:
                heading = "h3" if sub else "h2"
        name = str(item.get("indicator_name") or "Indicator")
        kind = item.get("type") or "figure"
        anchor = _esc(f'{chapter}-{kind}-{item.get("number")}')
        if figure is not None:
            body = _figure_html(figure, standalone=True)
        else:
            body = _table_html(item, standalone=True)
        readout = _esc(_difference_sentence(item))
        key = geographies.indicator_key(name)
        paragraph = narrative_gen.paragraph_for(
            narrative,
            indicator_id=site_plan_id(name),
            title=name,
        )
        narrative_block = narrative_gen.narrative_html(paragraph) if paragraph else ""
        parts.append(
            f'<section class="cha-indicator" id="{anchor}" '
            f'data-cha-indicator="{_esc(key)}" data-cha-unit="{_esc(_unit(item))}">'
            f"<{heading}>{_esc(name)}</{heading}>"
            f'<p class="cha-readout" data-cha-role="readout">{readout}</p>'
            f"{narrative_block}"
            f"{body}</section>"
        )
    if topic_open:
        parts.append("</section>")
    if narrative and narrative.get("closing_takeaway"):
        parts.append(narrative_gen.narrative_html(narrative["closing_takeaway"], "takeaway"))
    return "\n".join(parts)


def site_plan_id(name):
    """Stable indicator id used by generated narratives."""
    import site_plan
    return site_plan.indicator_id(name)


def reliability_note():
    """Methods note for the data-sources chapter. Thresholds come from county config."""
    paragraphs = "".join(f"<p>{_esc(text)}</p>" for text in reliability.methods_paragraphs(_config()))
    return f'<section class="cha-methods" aria-label="Reliability rules">{paragraphs}</section>'


def _fmt_date(value):
    text = str(value or "").strip()
    parts = text.split("-")
    months = ["January", "February", "March", "April", "May", "June",
              "July", "August", "September", "October", "November", "December"]
    if len(parts) == 3 and parts[0].isdigit() and parts[1].isdigit() and parts[2].isdigit():
        month = int(parts[1])
        if 1 <= month <= 12:
            return f"{months[month - 1]} {int(parts[2])}, {parts[0]}", text
    return text, ""


def _plan_chapters():
    """The chapter plan's chapter list, or None when the county has no plan."""
    if not PLAN_CHAPTERS_PATH.exists():
        return None
    return json.loads(PLAN_CHAPTERS_PATH.read_text(encoding="utf-8")).get("chapters") or []


def _spotlights():
    planned = _plan_chapters()
    if planned is None:
        return SPOTLIGHTS
    return [(c["chapter_id"], c["title"], c["href"]) for c in planned if c.get("spotlight")]


def _spotlight_cards():
    cards = []
    for chapter, kicker, href in _spotlights():
        path = JSON_DIR / f"{chapter}.json"
        if not path.exists():
            continue
        data = load(chapter)
        item = next((row for row in data if row.get("type") == "table" and not _is_suppressed(row)), None)
        if item is None:
            item = next((row for row in data if not _is_suppressed(row)), None)
        if item is None and data:
            item = data[0]
        if item is None:
            continue
        cards.append(_stat_card(item, kicker, href))
    if not cards:
        return ""
    return f'<div class="cha-stats">{"".join(cards)}</div>'


def _glance_parts():
    """(prose under the heading, stat cards). Cards are empty when Athena wrote nothing."""
    cards = _spotlight_cards()
    if not cards:
        return _empty_note(), ""
    import place_payloads
    prose = f"<p>{_esc(place_payloads.GLANCE_PROSE)}</p>"
    return prose, cards


def _chapter_groups():
    """CHAPTERS, with the plan's chapters in "The assessment" when there is a plan.

    Cards are numbered 00, 01, ... in order. The "Not yet sorted" card shows
    only when a build put rows there, and it has no number.
    """
    planned = _plan_chapters()
    groups = []
    for section, items in CHAPTERS:
        if planned is not None and section == "The assessment":
            items = [(c["href"], "", c["title"], c.get("description") or "") for c in planned]
            if (JSON_DIR / f"{NOT_SORTED}.json").exists():
                items.append((f"chapters/assessment/{NOT_SORTED}.html", None, "Not yet sorted",
                              "Numbers the chapter plan does not cover yet."))
        groups.append((section, items))
    count = 0
    numbered = []
    for section, items in groups:
        out = []
        for href, number, title, desc in items:
            if number is None:
                out.append((href, "", title, desc))
                continue
            out.append((href, f"{count:02d}", title, desc))
            count += 1
        numbered.append((section, out))
    return numbered


def _chapter_nav():
    groups = []
    for section, items in _chapter_groups():
        cards = []
        for href, number, title, desc in items:
            num = f'<span class="cha-chapter-num">{_esc(number)}</span>' if number else ""
            cards.append(
                f'<a class="cha-chapter" href="{_esc(href)}">'
                f"{num}"
                f'<span class="cha-chapter-title">{_esc(title)}</span>'
                f'<span class="cha-chapter-desc">{_esc(desc)}</span>'
                "</a>"
            )
        groups.append(
            f'<section class="cha-group"><h2>{_esc(section)}</h2>'
            f'<div class="cha-chapters">{"".join(cards)}</div></section>'
        )
    return "".join(groups)


def render_home():
    """The home page: who the report is for, headline comparisons, and the chapters."""
    cfg = _config()
    county = cfg.get("county") or {}
    department = cfg.get("department") or {}
    name = str(county.get("name") or "This county")
    state = str(county.get("state") or "")
    cycle = str(county.get("cycle") or "")
    description = str(cfg.get("description") or "")
    dept = str(department.get("name") or "")
    website = str(department.get("website") or "")
    email = str(department.get("contact_email") or "")
    director = str(department.get("director") or "")
    director_title = str(department.get("director_title") or "")
    updated_label, updated_iso = _fmt_date(cfg.get("updated"))
    place = name if not state else f"{name}, {state}"
    time = f'<time datetime="{_esc(updated_iso)}">{_esc(updated_label)}</time>' if updated_iso else _esc(updated_label)
    dept_html = f'<a href="{_esc(website)}">{_esc(dept)}</a>' if website and dept else _esc(dept)
    email_html = f'<a href="mailto:{_esc(email)}">{_esc(email)}</a>' if email else ""
    director_html = ""
    if director:
        director_html = f'<p class="cha-director">{_esc(director)}'
        if director_title:
            director_html += f', {_esc(director_title)}'
        director_html += "</p>"

    glance_prose, glance_cards = _glance_parts()
    picker = geography_picker()
    markup = f"""
<header class="cha-hero">
  <p class="cha-eyebrow">Community Health Assessment <span aria-hidden="true">·</span> {_esc(cycle)}</p>
  <h1>{_esc(name)}</h1>
  <p class="cha-lede">{_esc(description)}</p>
  <dl class="cha-hero-meta">
    <div><dt>Prepared by</dt><dd>{dept_html}</dd></div>
    <div><dt>Place</dt><dd>{_esc(place)}</dd></div>
    <div><dt>Updated</dt><dd>{time}</dd></div>
  </dl>
</header>
{picker}
<section class="cha-section" aria-labelledby="cha-glance">
  <div class="cha-section-head">
    <h2 id="cha-glance">At a glance</h2>
    {glance_prose}
  </div>
  {glance_cards}
</section>
<section class="cha-section" aria-labelledby="cha-howto">
  <h2 id="cha-howto">How to read the charts</h2>
  <ul class="cha-howto">
    <li><span class="cha-swatch cha-swatch-solid" aria-hidden="true"></span><span><strong>Solid bars</strong> are this county. <strong>Striped bars</strong> are the comparison, usually the state. The name is written on the chart and in the table, not only by color. Point at a bar to see the value, the comparison, and the year.</span></li>
    <li><span class="cha-howto-mark" aria-hidden="true">vs</span><span><strong>Higher and lower</strong> mean this county's number is larger or smaller than the comparison. They are not a grade.</span></li>
    <li><span class="cha-howto-mark" aria-hidden="true">*</span><span><strong>Reliability</strong> is Reportable, Caution, Suppress, or Not assessed. The word is written on the table. Suppress is not plotted, and it is not zero. The rules are in Data sources.</span></li>
  </ul>
</section>
<nav class="cha-toc" aria-label="Chapters">
  {_chapter_nav()}
</nav>
<footer class="cha-contact">
  <h2>Contact</h2>
  {director_html}
  <p>{dept_html}</p>
  <p>{email_html}</p>
</footer>
"""
    # Left-align every line. A 4-space indent makes Pandoc treat the line as code.
    return "\n".join(line.lstrip() for line in markup.strip().splitlines())
