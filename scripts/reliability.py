"""
reliability.py — rate one published estimate.

Reportable, Caution, or Suppress, using the thresholds in county-config.yml
under `reliability`. When the row does not include the inputs a rule needs,
the rating is Not assessed. Missing inputs are not treated as a pass.

Rules, in short:
  * A count under suppress_count is Suppress.
  * A rate whose event count (numerator) is under suppress_count is Suppress.
  * A rate whose event count is under unstable_events is Caution.
  * Relative standard error above rse_caution is Caution, and above
    rse_suppress is Suppress. RSE is SE / estimate. From a 95% confidence
    interval, SE is (upper - lower) / (2 * 1.96).
  * A source note that the rate is unstable is Caution when no count, SE,
    or interval is available to judge the row directly.
"""

import re

LABELS = ("Reportable", "Caution", "Suppress", "Not assessed")

DEFAULTS = {
    "suppress_count": 10,
    "unstable_events": 20,
    "rse_caution": 0.30,
    "rse_suppress": 0.50,
}

# 95% interval width is about 3.92 standard errors (2 * 1.96).
_Z95 = 1.96

_SE_KEYS = ("se", "standard_error", "std_error", "standard_error_value")
_CI_LOW_KEYS = ("ci_lower", "ci_low", "lower_ci", "lower_95", "ci_95_lower", "lci")
_CI_HIGH_KEYS = ("ci_upper", "ci_high", "upper_ci", "upper_95", "ci_95_upper", "uci")
_NUMERATOR_KEYS = ("numerator", "events")

_RATE = re.compile(
    r"\bper\s+\d|rate\b|percent|percentage|\bratio\b",
    re.IGNORECASE,
)
_CONTINUOUS = re.compile(
    r"\bmedian\b|\bmean\b|\baverage\b|\bindex\b|\bminutes\b|\bdollars\b|\bincome\b|\brent\b",
    re.IGNORECASE,
)
_COUNT = re.compile(
    r"\bpopulation\b|\bcount\b|^number of\b|\bpersons\b|\bpeople\b",
    re.IGNORECASE,
)
_UNSTABLE_NOTE = re.compile(r"unstable rate", re.IGNORECASE)


class Rating:
    def __init__(self, label, reason):
        if label not in LABELS:
            raise ValueError(f"Unknown reliability label {label!r}")
        self.label = label
        self.reason = reason

    def __eq__(self, other):
        return isinstance(other, Rating) and self.label == other.label and self.reason == other.reason

    def __repr__(self):
        return f"Rating({self.label!r}, {self.reason!r})"


def thresholds(config):
    raw = {}
    if isinstance(config, dict):
        raw = config.get("reliability") or {}
    out = dict(DEFAULTS)
    for key, default in DEFAULTS.items():
        if key not in raw or raw[key] is None or str(raw[key]).strip() == "":
            continue
        out[key] = float(raw[key])
    return out


def _number(value):
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, str):
        text = value.strip().replace(",", "")
        if not text or text.lower() in {"nan", "none", "null"}:
            return None
        try:
            value = float(text)
        except ValueError:
            return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if number != number:  # NaN
        return None
    return number


def _first(item, keys):
    for key in keys:
        if key not in item:
            continue
        number = _number(item.get(key))
        if number is not None:
            return number
    return None


def _flag(value):
    if isinstance(value, str):
        return value.strip().lower() in {"true", "1", "yes", "y"}
    return bool(value)


def estimate_kind(item):
    """count, rate, continuous, or unknown. Rates are checked before counts.

    'Number of dentists per 100,000' is a rate. 'Total population' is a count.
    """
    name = str(item.get("indicator_name") or "")
    unit = str(item.get("unit") or "")
    blob = f"{name} {unit}".strip()
    if _RATE.search(blob):
        return "rate"
    if _CONTINUOUS.search(blob):
        return "continuous"
    if _COUNT.search(blob):
        return "count"
    unit_key = unit.strip().lower()
    if unit_key in {"count", "counts", "population", "people", "persons"}:
        return "count"
    return "unknown"


def relative_standard_error(estimate, se=None, ci_low=None, ci_high=None):
    """SE / |estimate|. SE may be derived from a 95% confidence interval."""
    if estimate is None or estimate == 0:
        return None
    sigma = None
    if se is not None and se >= 0:
        sigma = se
    elif ci_low is not None and ci_high is not None and ci_high >= ci_low:
        sigma = (ci_high - ci_low) / (2 * _Z95)
    if sigma is None:
        return None
    return sigma / abs(estimate)


def _whole(number):
    if abs(number - round(number)) < 1e-9:
        return str(int(round(number)))
    return f"{number:g}"


def rate_estimate(item, config=None):
    """Rate the county estimate on one indicator row."""
    limits = thresholds(config)
    if _flag(item.get("suppressed")):
        return Rating("Suppress", "The count is too small to show.")

    kind = estimate_kind(item)
    value = _number(item.get("value"))
    numerator = _first(item, _NUMERATOR_KEYS)
    se = _first(item, _SE_KEYS)
    ci_low = _first(item, _CI_LOW_KEYS)
    ci_high = _first(item, _CI_HIGH_KEYS)
    rse = relative_standard_error(value, se, ci_low, ci_high)

    suppress = []
    caution = []
    judged = False
    count_limit = limits["suppress_count"]
    event_limit = limits["unstable_events"]

    if kind == "count" and value is not None:
        judged = True
        if value < count_limit:
            suppress.append(f"Count is under {_whole(count_limit)}.")

    if numerator is not None:
        judged = True
        if numerator < count_limit:
            suppress.append(f"Fewer than {_whole(count_limit)} events.")
        elif kind != "count" and numerator < event_limit:
            caution.append(
                f"Fewer than {_whole(event_limit)} events, so the rate is unstable."
            )

    if rse is not None:
        judged = True
        shown = f"{rse * 100:.0f}%"
        if rse > limits["rse_suppress"]:
            suppress.append(
                f"Relative standard error is {shown}, above {_whole(limits['rse_suppress'] * 100)}%."
            )
        elif rse > limits["rse_caution"]:
            caution.append(
                f"Relative standard error is {shown}, above {_whole(limits['rse_caution'] * 100)}%."
            )

    notes = str(item.get("notes") or "")
    if not judged and _UNSTABLE_NOTE.search(notes):
        judged = True
        caution.append("The source marked this rate unstable because the count is small.")

    if suppress:
        return Rating("Suppress", " ".join(suppress))
    if not judged:
        return Rating(
            "Not assessed",
            "No event count, standard error, or confidence interval was available to rate this estimate.",
        )
    if caution:
        return Rating("Caution", " ".join(caution))
    return Rating("Reportable", "This estimate cleared the reliability checks its inputs support.")


def apply_to_row(row, config=None):
    """Store the rating. A Suppress rating blanks the published value.

    The event count and the standard error stay off the row that is written
    to JSON. They are inputs, not numbers the site should display.
    """
    rating = rate_estimate(row, config)
    row["reliability"] = rating.label
    row["reliability_reason"] = rating.reason
    if rating.label == "Suppress":
        row["suppressed"] = True
        row["value"] = None
    for key in _NUMERATOR_KEYS + _SE_KEYS + _CI_LOW_KEYS + _CI_HIGH_KEYS:
        row.pop(key, None)
    return row


def methods_paragraphs(config=None):
    """Plain-language rules, with this county's thresholds filled in."""
    limits = thresholds(config)
    count = _whole(limits["suppress_count"])
    events = _whole(limits["unstable_events"])
    caution = _whole(limits["rse_caution"] * 100)
    suppress = _whole(limits["rse_suppress"] * 100)
    return [
        "The reliability label on each county estimate is Reportable, Caution, Suppress, or Not assessed. The word is the rating. Color only repeats it.",
        (
            f"A count under {count} is Suppress, and it is not plotted. "
            f"A rate based on fewer than {count} events is Suppress. "
            f"A rate based on at least {count} and fewer than {events} events is Caution, "
            f"because a rate from a small count is unstable."
        ),
        (
            f"When the file includes a standard error, or a 95% confidence interval, "
            f"the relative standard error is the standard error divided by the estimate. "
            f"From a 95% interval, the standard error is the width of the interval divided by 3.92. "
            f"A relative standard error above {caution}% is Caution. Above {suppress}% is Suppress."
        ),
        (
            "When the file has no event count, standard error, or confidence interval, the rating is Not assessed. "
            "A source note that the rate is unstable is read as Caution. "
            "Suppress withholds the number. It is not a measured zero."
        ),
    ]
