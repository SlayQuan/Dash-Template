"""
render_helpers.py — import these in any chapter to draw consistent
tables and figures straight from the JSON the converter produced.

In a chapter .qmd Python cell:

    import sys; sys.path.append("../scripts")
    from render_helpers import load, figure, table
    data = load("06-mortality")          # loads data/json/06-mortality.json
    table(data, number=1)                # renders table #1 for this chapter
    figure(data, number=1)               # renders figure #1 for this chapter
"""

import json
import math
from pathlib import Path

import pandas as pd
import matplotlib.pyplot as plt

# One brand palette used everywhere. Mirror these in county-config.yml / SCSS.
PRIMARY = "#1f5c99"
SECONDARY = "#3a9d8f"
ACCENT = "#e8a13a"

JSON_DIR = Path(__file__).resolve().parent.parent / "data" / "json"


def load(chapter):
    """Load a chapter's indicator list from JSON."""
    path = JSON_DIR / f"{chapter}.json"
    return json.loads(path.read_text())


def _pick(data, number, kind):
    matches = [d for d in data if d["type"] == kind and int(d["number"]) == int(number)]
    if not matches:
        raise ValueError(f"No {kind} #{number} found in this chapter's data.")
    return matches[0]


def _blank(value):
    """True when a JSON field has no text to show (null, NaN, or blank)."""
    if value is None:
        return True
    if isinstance(value, float) and math.isnan(value):
        return True
    text = str(value).strip()
    return text == "" or text.lower() in {"none", "nan"}


def caption_for(data, number, kind):
    """Caption for a table or figure: the row's caption, or its indicator name."""
    item = _pick(data, number, kind)
    if _blank(item.get("caption")):
        return str(item["indicator_name"])
    return str(item["caption"]).strip()


def alt_text_for(data, number, kind):
    """Alt text for a figure: the row's alt text, or the caption when alt text is blank."""
    item = _pick(data, number, kind)
    if _blank(item.get("alt_text")):
        return caption_for(data, number, kind)
    return str(item["alt_text"]).strip()


SUPPRESSED_LABEL = "Suppressed"   # shown when the value was hidden for a small count


def _shown(item):
    """The value to display: the number, or the suppressed label."""
    if item.get("suppressed") or item.get("value") is None:
        return SUPPRESSED_LABEL
    return item["value"]


def table(data, number):
    """Render a styled table. Returns a pandas Styler (displays in Quarto)."""
    item = _pick(data, number, "table")
    # Minimal example: a two-row value vs. comparison table.
    rows = {item["geography"]: _shown(item)}
    if item.get("comparison_value") is not None:
        rows[item.get("comparison_label", "Comparison")] = item["comparison_value"]
    df = pd.DataFrame({item["indicator_name"]: rows})
    caption = caption_for(data, number, "table")
    return (
        df.style
        .set_caption(caption)
        .set_table_styles([
            {"selector": "caption", "props": [("caption-side", "top"),
                                              ("font-weight", "600"),
                                              ("color", PRIMARY)]},
            {"selector": "th", "props": [("background-color", PRIMARY),
                                         ("color", "white")]},
        ])
    )


def figure(data, number):
    """Render a styled bar figure. Returns a matplotlib fig (displays in Quarto)."""
    item = _pick(data, number, "figure")
    hidden = _shown(item) == SUPPRESSED_LABEL
    labels, values = [item["geography"]], [0 if hidden else item["value"]]
    if item.get("comparison_value") is not None:
        labels.append(item.get("comparison_label", "Comparison"))
        values.append(item["comparison_value"])

    fig, ax = plt.subplots(figsize=(6, 3.5))
    ax.bar(labels, values, color=[PRIMARY, SECONDARY][: len(labels)])
    if hidden:
        ax.annotate(SUPPRESSED_LABEL, (0, 0), ha="center", va="bottom", color="#555")
    ax.set_title(item["indicator_name"], color=PRIMARY, fontweight="bold")
    if item.get("unit"):
        ax.set_ylabel(item["unit"])
    ax.spines[["top", "right"]].set_visible(False)
    fig.tight_layout()
    # Close so the inline backend does not also emit a second copy of the figure.
    plt.close(fig)
    return fig
