#!/usr/bin/env python3
"""
build_theme.py — turn county-config.yml colors and fonts into the site theme.

Writes (do not edit these by hand):
  theme/_tokens-light.scss   Bootstrap variables for the light theme
  theme/_tokens-dark.scss    Bootstrap variables for the dark theme
  theme/tokens.css           Runtime CSS variables for both modes

Quarto runs this before every render (see _quarto.yml pre-render).
A client rebrands by editing `colors` and `look` in county-config.yml
and replacing assets/logos/county-logo.svg. This script then derives
link, chart, and navbar colors that meet WCAG 2.1 AA contrast.
"""

from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
CONFIG = ROOT / "county-config.yml"
THEME = ROOT / "theme"

# Surfaces are fixed so body text stays AA no matter which brand colors a
# county sends. Brand colors are tuned against these surfaces.
LIGHT_BG = "#F4F1EA"
LIGHT_SURFACE = "#FFFCF8"
LIGHT_INK = "#1B2431"
LIGHT_MUTED = "#3E4A5A"
LIGHT_LINE = "#E4DCD0"
DARK_BG = "#101820"
DARK_SURFACE = "#1A2430"
DARK_INK = "#E8EEF5"
DARK_MUTED = "#C5D0DC"
DARK_LINE = "#2C3A48"
NAV_INK = "#F7F4EC"

DEFAULT_PRIMARY = "#0C3C5C"
DEFAULT_SECONDARY = "#0E6B62"
DEFAULT_ACCENT = "#9A4518"
DEFAULT_DISPLAY = "Fraunces"
DEFAULT_BODY = "Source Sans 3"


def _rgb(value):
    value = value.strip().lstrip("#")
    if len(value) == 3:
        value = "".join(ch * 2 for ch in value)
    return tuple(int(value[i:i + 2], 16) for i in (0, 2, 4))


def _hex(rgb):
    return "#{:02X}{:02X}{:02X}".format(*(max(0, min(255, round(c))) for c in rgb))


def _mix(a, b, t):
    ar, ag, ab = _rgb(a)
    br, bg, bb = _rgb(b)
    return _hex((ar + (br - ar) * t, ag + (bg - ag) * t, ab + (bb - ab) * t))


def _lin(channel):
    c = channel / 255
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def _lum(value):
    r, g, b = _rgb(value)
    return 0.2126 * _lin(r) + 0.7152 * _lin(g) + 0.0722 * _lin(b)


def contrast(a, b):
    hi, lo = max(_lum(a), _lum(b)), min(_lum(a), _lum(b))
    return (hi + 0.05) / (lo + 0.05)


def tune_fg(fg, bg, minimum, toward):
    """Move fg toward `toward` until it clears `minimum` contrast on bg."""
    if contrast(fg, bg) >= minimum:
        return fg
    best = toward
    lo, hi = 0.0, 1.0
    for _ in range(24):
        mid = (lo + hi) / 2
        mixed = _mix(fg, toward, mid)
        if contrast(mixed, bg) >= minimum:
            best = mixed
            hi = mid
        else:
            lo = mid
    return best if contrast(best, bg) >= minimum else toward


def tune_bg(ink, bg, minimum, toward="#000000"):
    """Move bg toward `toward` until `ink` clears `minimum` contrast."""
    if contrast(ink, bg) >= minimum:
        return bg
    best = toward
    lo, hi = 0.0, 1.0
    for _ in range(24):
        mid = (lo + hi) / 2
        mixed = _mix(bg, toward, mid)
        if contrast(ink, mixed) >= minimum:
            best = mixed
            hi = mid
        else:
            lo = mid
    return best if contrast(ink, best) >= minimum else toward


def _worse_light_text_bg():
    """Light text fails first on the lighter of two dark surfaces."""
    return DARK_BG if _lum(DARK_BG) > _lum(DARK_SURFACE) else DARK_SURFACE


def _worse_dark_text_bg():
    """Dark text fails first on the lighter of two light surfaces."""
    return LIGHT_BG if _lum(LIGHT_BG) > _lum(LIGHT_SURFACE) else LIGHT_SURFACE


def derive(primary, secondary, accent):
    paper = _worse_dark_text_bg()
    night = _worse_light_text_bg()
    light = {
        "bg": LIGHT_BG,
        "surface": LIGHT_SURFACE,
        "ink": LIGHT_INK,
        "muted": LIGHT_MUTED,
        "line": LIGHT_LINE,
        "grid": "#E7E1D6",
        "link": tune_fg(primary, paper, 4.5, "#000000"),
        "nav": tune_bg(NAV_INK, primary, 4.5, "#000000"),
        "nav_ink": NAV_INK,
        "series_a": tune_fg(primary, paper, 3.0, "#000000"),
        "series_b": tune_fg(accent, paper, 3.0, "#000000"),
        "accent": tune_fg(accent, paper, 4.5, "#000000"),
        "secondary": tune_fg(secondary, paper, 3.0, "#000000"),
    }
    light["focus"] = light["link"]
    light["link_hover"] = tune_fg(light["link"], paper, 7.0, "#000000")
    dark = {
        "bg": DARK_BG,
        "surface": DARK_SURFACE,
        "ink": DARK_INK,
        "muted": DARK_MUTED,
        "line": DARK_LINE,
        "grid": "#2A3846",
        # Aim above the minimum so dark-mode links and bars stay vivid,
        # not a muddy color that only just clears the ratio.
        "link": tune_fg(primary, night, 7.0, "#FFFFFF"),
        "nav": tune_bg(NAV_INK, primary, 4.5, "#000000"),
        "nav_ink": NAV_INK,
        "series_a": tune_fg(primary, night, 4.5, "#FFFFFF"),
        "series_b": tune_fg(accent, night, 4.5, "#FFFFFF"),
        "accent": tune_fg(accent, night, 5.5, "#FFFFFF"),
        "secondary": tune_fg(secondary, night, 4.5, "#FFFFFF"),
    }
    dark["focus"] = dark["link"]
    dark["link_hover"] = tune_fg(dark["link"], night, 7.0, "#FFFFFF")
    return light, dark


def _font_stack(name, fallback):
    cleaned = " ".join(str(name or "").split()) or fallback
    return f'"{cleaned}", {fallback}'


def _scss_fonts(display, body):
    display_stack = _font_stack(display, 'Georgia, "Iowan Old Style", serif')
    body_stack = _font_stack(body, '"Segoe UI", sans-serif')
    return display_stack, body_stack


def _tokens_scss(tokens, display_stack, body_stack, sidebar):
    return f"""// Generated by scripts/build_theme.py from county-config.yml. Do not edit.
$county-primary: {tokens["link"]};
$county-secondary: {tokens["secondary"]};
$county-accent: {tokens["accent"]};

$primary: {tokens["link"]};
$body-bg: {tokens["bg"]};
$body-color: {tokens["ink"]};
$link-color: {tokens["link"]};
$link-hover-color: {tokens["link_hover"]};
$navbar-bg: {tokens["nav"]};
$footer-bg: {tokens["bg"]};
$sidebar-bg: {sidebar};
$font-family-sans-serif: {body_stack};
$headings-font-family: {display_stack};
$headings-color: {tokens["ink"]};
$headings-font-weight: 560;
$font-size-base: 1.0625rem;
$line-height-base: 1.6;
$h1-font-size: 2.6rem;
$h2-font-size: 1.7rem;
$headings-line-height: 1.15;
"""


# Badge text on badge fill. Checked below so a palette edit cannot ship
# a rating that is color without a passing contrast pair.
BADGE_COLORS = {
    "light": {
        "reportable": ("#083C30", "#D8F3E8"),
        "caution": ("#5C3200", "#FDE7C2"),
        "suppress": ("#6A1F16", "#F8D9D2"),
        "unknown": ("#243044", "#E7E1D6"),
    },
    "dark": {
        "reportable": ("#D8F3E8", "#0A3F32"),
        "caution": ("#FDE7C2", "#4A2800"),
        "suppress": ("#F8D9D2", "#5C1A14"),
        "unknown": ("#E8EEF5", "#1E2A3A"),
    },
}


def _with_badges(tokens, mode):
    for name, (fg, bg) in BADGE_COLORS[mode].items():
        tokens[f"badge_{name}_fg"] = fg
        tokens[f"badge_{name}_bg"] = bg
    return tokens


def _css_block(selector, tokens, display_stack, body_stack):
    lines = [f"{selector} {{"]
    mapping = {
        "bg": "--cha-bg",
        "surface": "--cha-surface",
        "ink": "--cha-ink",
        "muted": "--cha-muted",
        "line": "--cha-line",
        "grid": "--cha-grid",
        "link": "--cha-link",
        "link_hover": "--cha-link-hover",
        "nav": "--cha-nav",
        "nav_ink": "--cha-nav-ink",
        "series_a": "--cha-series-a",
        "series_b": "--cha-series-b",
        "accent": "--cha-accent",
        "secondary": "--cha-secondary",
        "focus": "--cha-focus",
        "badge_reportable_fg": "--cha-badge-reportable-fg",
        "badge_reportable_bg": "--cha-badge-reportable-bg",
        "badge_caution_fg": "--cha-badge-caution-fg",
        "badge_caution_bg": "--cha-badge-caution-bg",
        "badge_suppress_fg": "--cha-badge-suppress-fg",
        "badge_suppress_bg": "--cha-badge-suppress-bg",
        "badge_unknown_fg": "--cha-badge-unknown-fg",
        "badge_unknown_bg": "--cha-badge-unknown-bg",
    }
    for key, var in mapping.items():
        lines.append(f"  {var}: {tokens[key]};")
    lines.append(f"  --cha-font-display: {display_stack};")
    lines.append(f"  --cha-font-body: {body_stack};")
    lines.append("  --cha-radius: 18px;")
    lines.append("  --cha-shadow: 0 18px 40px rgba(16, 24, 32, 0.08);")
    lines.append("}")
    return "\n".join(lines)


def _report(label, pairs):
    print(f"  {label}")
    for name, fg, bg, minimum in pairs:
        ratio = contrast(fg, bg)
        flag = "ok" if ratio >= minimum else "FAIL"
        print(f"    {flag:4} {ratio:5.2f}:1  {name} ({fg} on {bg}, need {minimum})")
        if ratio < minimum:
            raise SystemExit(f"Contrast check failed for {name}")


def build(config_path=CONFIG):
    data = yaml.safe_load(Path(config_path).read_text(encoding="utf-8")) or {}
    colors = data.get("colors") or {}
    # `look`, not `theme`: county-config.yml is Quarto metadata, and Quarto
    # reserves `theme` for its HTML theme files.
    theme = data.get("look") or {}
    primary = str(colors.get("primary") or DEFAULT_PRIMARY)
    secondary = str(colors.get("secondary") or DEFAULT_SECONDARY)
    accent = str(colors.get("accent") or DEFAULT_ACCENT)
    display = str(theme.get("font_display") or DEFAULT_DISPLAY)
    body = str(theme.get("font_body") or DEFAULT_BODY)
    light, dark = derive(primary, secondary, accent)
    _with_badges(light, "light")
    _with_badges(dark, "dark")
    display_stack, body_stack = _scss_fonts(display, body)

    THEME.mkdir(parents=True, exist_ok=True)
    (THEME / "_tokens-light.scss").write_text(
        _tokens_scss(light, display_stack, body_stack, light["surface"]),
        encoding="utf-8",
    )
    (THEME / "_tokens-dark.scss").write_text(
        _tokens_scss(dark, display_stack, body_stack, "#16202B"),
        encoding="utf-8",
    )
    css = "\n".join([
        "/* Generated by scripts/build_theme.py from county-config.yml. Do not edit. */",
        _css_block(":root", light, display_stack, body_stack),
        _css_block('body.quarto-dark, html[data-bs-theme="dark"]', dark, display_stack, body_stack),
        "",
    ])
    (THEME / "tokens.css").write_text(css, encoding="utf-8")

    print("Theme tokens written from county-config.yml")
    _report("light", [
        ("body text", light["ink"], light["bg"], 4.5),
        ("body text on cards", light["ink"], light["surface"], 4.5),
        ("muted text", light["muted"], light["bg"], 4.5),
        ("muted text on cards", light["muted"], light["surface"], 4.5),
        ("link", light["link"], light["surface"], 4.5),
        ("nav text", light["nav_ink"], light["nav"], 4.5),
        ("accent text", light["accent"], light["bg"], 4.5),
        ("county bar", light["series_a"], light["bg"], 3.0),
        ("comparison bar", light["series_b"], light["bg"], 3.0),
        ("focus", light["focus"], light["bg"], 3.0),
        ("reportable badge", light["badge_reportable_fg"], light["badge_reportable_bg"], 4.5),
        ("caution badge", light["badge_caution_fg"], light["badge_caution_bg"], 4.5),
        ("suppress badge", light["badge_suppress_fg"], light["badge_suppress_bg"], 4.5),
        ("not assessed badge", light["badge_unknown_fg"], light["badge_unknown_bg"], 4.5),
    ])
    _report("dark", [
        ("body text", dark["ink"], dark["bg"], 4.5),
        ("body text on cards", dark["ink"], dark["surface"], 4.5),
        ("muted text", dark["muted"], dark["bg"], 4.5),
        ("muted text on cards", dark["muted"], dark["surface"], 4.5),
        ("link", dark["link"], dark["surface"], 4.5),
        ("nav text", dark["nav_ink"], dark["nav"], 4.5),
        ("accent text", dark["accent"], dark["bg"], 4.5),
        ("county bar", dark["series_a"], dark["bg"], 3.0),
        ("comparison bar", dark["series_b"], dark["bg"], 3.0),
        ("focus", dark["focus"], dark["bg"], 3.0),
        ("reportable badge", dark["badge_reportable_fg"], dark["badge_reportable_bg"], 4.5),
        ("caution badge", dark["badge_caution_fg"], dark["badge_caution_bg"], 4.5),
        ("suppress badge", dark["badge_suppress_fg"], dark["badge_suppress_bg"], 4.5),
        ("not assessed badge", dark["badge_unknown_fg"], dark["badge_unknown_bg"], 4.5),
    ])
    return light, dark


def _vendor_plotly():
    """Copy plotly.js next to the chart loader so GitHub Pages does not need a CDN."""
    dest = ROOT / "assets" / "js" / "plotly.min.js"
    try:
        import plotly
    except ImportError:
        print("plotly is not installed; comparison charts keep the HTML fallback.")
        return
    src = Path(plotly.__file__).resolve().parent / "package_data" / "plotly.min.js"
    if not src.exists():
        print(f"plotly.js was not found at {src}")
        return
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists() and dest.stat().st_size == src.stat().st_size:
        return
    dest.write_bytes(src.read_bytes())
    print(f"Copied plotly.js ({dest.stat().st_size} bytes)")


def main():
    build()
    _vendor_plotly()


if __name__ == "__main__":
    main()
