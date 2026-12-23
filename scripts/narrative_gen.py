#!/usr/bin/env python3
"""Write one CHA chapter's narrative, then check it against the house rules.

Plain-language guide: chapter-gen/README.md

Commands (run from the repo root):

  python scripts/narrative_gen.py prompt --place orange-county-ny --chapter demographics --from-live
      Print the full prompt. Zero cost. Paste it into Claude by hand.

  python scripts/narrative_gen.py generate --place orange-county-ny --chapter demographics --from-live
      Ask Claude for the chapter JSON, run check, and write
      data/narratives/<place>/<chapter>.json.
      Needs `pip install anthropic` and ANTHROPIC_API_KEY
      (or AWS sign-in for --provider bedrock).

  python scripts/narrative_gen.py check --place orange-county-ny --chapter demographics --from-live
      Check a narrative JSON against the MUST rules. Exit code 1 if it breaks one.

Rows come from --payload FILE, else data/places/<place>.json, else
assets/places/<place>.json, else the published GitHub Pages JSON when
--from-live is passed. No Athena sign-in is required.
"""
from __future__ import annotations

import argparse
import datetime as _dt
import json
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import site_plan  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
GEN_DIR = ROOT / "chapter-gen"
RULES_PATH = GEN_DIR / "NARRATIVE-RULES.md"
SCHEMA_PATH = GEN_DIR / "schema" / "chapter_narrative.schema.json"
NARRATIVES_DIR = ROOT / "data" / "narratives"
DATA_PLACES_DIR = ROOT / "data" / "places"
ASSETS_PLACES_DIR = ROOT / "assets" / "places"

DEFAULT_MODEL = "claude-sonnet-4-5"
DEFAULT_BEDROCK_MODEL = "anthropic.claude-sonnet-4-5-20250929-v1:0"
LIVE_BASE = "https://slayquan.github.io/Dash-Template"
USER_AGENT = "Dash-Template-narrative-gen/1.0"

# USD per million tokens for Claude Sonnet 4.5. Verify against
# https://platform.claude.com/docs/en/about-claude/pricing before trusting a
# dollar figure. A different --model, or Bedrock, can charge something else.
TOKEN_PRICES_USD_PER_MILLION = {
    "input": 3.0,
    "output": 15.0,
    "cache_read": 0.30,
    "cache_write_5m": 3.75,
    "cache_write_1h": 6.0,
}

CHAPTER_ALIASES = {
    "demographics": "05-demographics",
    "05-demographics": "05-demographics",
    "community-profile": "05-demographics",
    "mortality": "06-mortality",
    "06-mortality": "06-mortality",
    "sdoh": "07-sdoh",
    "07-sdoh": "07-sdoh",
    "social-determinants": "07-sdoh",
    "social-determinants-of-health": "07-sdoh",
    "leading-health-issues": "08-leading-health-issues",
    "08-leading-health-issues": "08-leading-health-issues",
    "health-behaviors": "09-health-behaviors",
    "09-health-behaviors": "09-health-behaviors",
}

CHAPTER_FILE_SLUGS = {
    "05-demographics": "demographics",
    "06-mortality": "mortality",
    "07-sdoh": "sdoh",
    "08-leading-health-issues": "leading-health-issues",
    "09-health-behaviors": "health-behaviors",
}

PLACE_ALIASES = {
    "orange-county-ny": ("orange-county-ny", "orange-county"),
    "orange-county": ("orange-county", "orange-county-ny"),
}

# Voice and banned wording from chapter-gen/NARRATIVE-RULES.md.
_FIRST_PERSON = re.compile(
    r"\b(we|we're|we've|we'll|we'd|our county|this department)\b",
    re.IGNORECASE,
)
_BANNED_PHRASES = (
    "alarming",
    "crisis",
    "skyrocketed",
    "plummeted",
    "shocking",
    "devastating",
    "statistically significant",
    "significant increase",
    "significant decrease",
    "clearly",
    "obviously",
    "undoubtedly",
    "it is important to note",
    "it is worth noting",
    "leverage",
    "robust",
    "landscape",
    "delve",
    "tapestry",
    "underscore",
    "residents should",
    "the county must",
    "we recommend",
    "stakeholders must",
    "worse than the state",
    "better than the state",
)
_HEDGE_BEFORE_NUMBER = re.compile(
    r"\b(about|approximately|roughly)\s+\$?\d",
    re.IGNORECASE,
)
_RATIO_PHRASE = re.compile(
    r"\b(times higher|times as likely|percent higher)\b",
    re.IGNORECASE,
)
_JUDGMENT = re.compile(r"\b(improved|deteriorated)\b", re.IGNORECASE)
_RECOMMENDATION = re.compile(
    r"\b(residents should|the county must|we recommend|stakeholders must|"
    r"should|recommend|recommendation|must)\b",
    re.IGNORECASE,
)
_SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+")
_WITHHELD = re.compile(r"\bwithheld\b", re.IGNORECASE)
_NOT_ZERO = re.compile(r"\bnot(?:\s+a)?\s+zero\b", re.IGNORECASE)
_CAUTION_CAVEAT = re.compile(r"\b(caution|unstable)\b", re.IGNORECASE)
_NOT_ASSESSED_BAN = re.compile(r"\b(unreliable|unstable|suppressed)\b", re.IGNORECASE)
_SUPPRESS_ZERO = re.compile(
    r"\b(no cases|zero deaths|zero events|measured zero)\b",
    re.IGNORECASE,
)


def load_json(path: Path | str) -> dict | list:
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def load_schema() -> dict:
    return load_json(SCHEMA_PATH)


def canonical_chapter(chapter: str) -> str:
    key = str(chapter or "").strip().lower()
    if key in CHAPTER_ALIASES:
        return CHAPTER_ALIASES[key]
    if re.fullmatch(r"\d{2}-[a-z0-9-]+", key):
        return key
    return key


def chapter_file_slug(chapter: str) -> str:
    cid = canonical_chapter(chapter)
    return CHAPTER_FILE_SLUGS.get(cid, cid)


def place_candidates(place: str) -> list[str]:
    slug = str(place or "").strip().lower()
    found = []
    for item in PLACE_ALIASES.get(slug, (slug,)):
        if item and item not in found:
            found.append(item)
    if slug.endswith("-ny"):
        short = slug[: -len("-ny")]
        if short and short not in found:
            found.append(short)
    elif slug and f"{slug}-ny" not in found:
        found.append(f"{slug}-ny")
    return found


def default_out_path(place: str, chapter: str) -> Path:
    return NARRATIVES_DIR / str(place).strip().lower() / f"{chapter_file_slug(chapter)}.json"


def narrative_search_paths(place: str, chapter: str, narratives_dir: Path | None = None) -> list[Path]:
    root = Path(narratives_dir) if narratives_dir is not None else NARRATIVES_DIR
    chapter_names = []
    for name in (chapter_file_slug(chapter), canonical_chapter(chapter), str(chapter).strip().lower()):
        if name and name not in chapter_names:
            chapter_names.append(name)
    paths = []
    for slug in place_candidates(place):
        for name in chapter_names:
            path = root / slug / f"{name}.json"
            if path not in paths:
                paths.append(path)
    return paths


def find_narrative_file(place: str, chapter: str, narratives_dir: Path | None = None) -> Path | None:
    for path in narrative_search_paths(place, chapter, narratives_dir):
        if path.exists():
            return path
    return None


def load_narrative(place: str, chapter: str, narratives_dir: Path | None = None) -> dict | None:
    path = find_narrative_file(place, chapter, narratives_dir)
    if path is None:
        return None
    data = load_json(path)
    return data if isinstance(data, dict) else None


def default_place_slugs() -> list[str]:
    slugs = []
    try:
        import yaml
        config = yaml.safe_load((ROOT / "county-config.yml").read_text(encoding="utf-8")) or {}
    except Exception:
        config = {}
    client = str((config.get("pipeline") or {}).get("client_id") or "").strip()
    name = str((config.get("county") or {}).get("name") or "Orange County")
    place_slug = re.sub(r"[^a-z0-9]+", "-", name.casefold()).strip("-")
    for item in (client, place_slug, "orange-county-ny", "orange-county"):
        if item and item not in slugs:
            slugs.append(item)
    return slugs


def load_default_narrative(chapter: str, narratives_dir: Path | None = None) -> dict | None:
    for slug in default_place_slugs():
        narrative = load_narrative(slug, chapter, narratives_dir)
        if narrative:
            return narrative
    return None


# ── payload loading ──────────────────────────────────────────────────

def _http_get_json(url: str) -> dict | list:
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.loads(response.read().decode("utf-8"))


def local_payload_paths(place: str) -> list[Path]:
    paths = []
    for slug in place_candidates(place):
        for folder in (DATA_PLACES_DIR, ASSETS_PLACES_DIR):
            path = folder / f"{slug}.json"
            if path not in paths:
                paths.append(path)
    return paths


def live_payload_urls(place: str) -> list[str]:
    urls = []
    for slug in place_candidates(place):
        for url in (
            f"{LIVE_BASE}/data/places/{slug}.json",
            f"{LIVE_BASE}/assets/places/{slug}.json",
        ):
            if url not in urls:
                urls.append(url)
    return urls


def load_place_payload(place: str | None = None, payload: str | Path | None = None,
                       from_live: bool = False) -> dict:
    """Load a place payload from a file, a local places folder, or the live site."""
    if payload:
        path = Path(payload)
        if not path.exists():
            raise FileNotFoundError(f"No payload file at {path}")
        data = load_json(path)
        if not isinstance(data, dict):
            raise ValueError(f"{path} is not a place payload object.")
        return data
    if not place:
        raise ValueError("Pass --place or --payload.")
    for path in local_payload_paths(place):
        if path.exists():
            data = load_json(path)
            if isinstance(data, dict):
                return data
    if from_live:
        errors = []
        for url in live_payload_urls(place):
            try:
                data = _http_get_json(url)
            except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, json.JSONDecodeError, OSError, ValueError) as exc:
                errors.append(f"{url}: {exc}")
                continue
            if isinstance(data, dict):
                return data
        detail = "; ".join(errors[:4]) if errors else "no URL tried"
        raise FileNotFoundError(
            f"Could not fetch a live payload for {place}. {detail}"
        )
    tried = ", ".join(str(p) for p in local_payload_paths(place))
    raise FileNotFoundError(
        f"No local payload for {place}. Looked in {tried}. "
        "Pass --payload FILE, or --from-live to read the published site."
    )


def _chapter_matches(chapter: dict, wanted: str) -> bool:
    cid = str(chapter.get("id") or chapter.get("chapter_id") or "").strip().lower()
    title = str(chapter.get("title") or "").strip().lower()
    target = canonical_chapter(wanted)
    aliases = {wanted.strip().lower(), target, chapter_file_slug(wanted), chapter_file_slug(target)}
    if cid in aliases or cid == target:
        return True
    title_slug = re.sub(r"[^a-z0-9]+", "-", title).strip("-")
    return title_slug in aliases or title in aliases


def find_chapter(payload: dict, chapter: str) -> dict:
    chapters = payload.get("chapters") or []
    for item in chapters:
        if isinstance(item, dict) and _chapter_matches(item, chapter):
            return item
    # A chapter JSON file from fetch_from_athena.py is a list of rows, wrapped
    # by the caller. Also accept a payload that is already one chapter.
    if payload.get("id") or payload.get("indicators"):
        if _chapter_matches(payload, chapter) or not payload.get("id"):
            return payload
    known = [str(item.get("id") or item.get("title") or "") for item in chapters if isinstance(item, dict)]
    raise KeyError(
        f"Chapter '{chapter}' is not in this payload. Chapters: {', '.join(known) or 'none'}."
    )


def _comparison_label(payload: dict, point) -> str:
    if isinstance(point, (list, tuple)) and len(point) > 5 and point[5]:
        return "New York State"
    return str(payload.get("comparison") or "New York State excluding NYC")


def _reliability_from_row(row: dict, suppressed: bool) -> tuple[str, str]:
    stored = str(row.get("reliability") or "").strip()
    reason = str(row.get("reliability_reason") or "").strip()
    if stored in {"Reportable", "Caution", "Suppress", "Not assessed"}:
        return stored, reason
    if suppressed or row.get("suppressed") in {True, 1, "1", "true", "True"}:
        return "Suppress", reason or "The number is withheld."
    return "Not assessed", reason or (
        "No event count, standard error, or confidence interval was available to rate this estimate."
    )


def _point_dict(payload: dict, indicator: dict, point) -> dict:
    if isinstance(point, dict):
        suppressed = bool(point.get("suppressed"))
        label, reason = _reliability_from_row({**indicator, **point}, suppressed)
        return {
            "year": point.get("year") or "",
            "year_end": point.get("year_end"),
            "value": None if suppressed else point.get("value"),
            "comparison_value": point.get("comparison_value", point.get("comparison")),
            "comparison_label": point.get("comparison_label") or payload.get("comparison") or "",
            "suppressed": suppressed,
            "reliability": label,
            "reliability_reason": reason,
        }
    year_end = point[0] if len(point) > 0 else None
    year = point[1] if len(point) > 1 else ""
    value = point[2] if len(point) > 2 else None
    comparison = point[3] if len(point) > 3 else None
    suppressed = bool(point[4]) if len(point) > 4 else False
    label, reason = _reliability_from_row(indicator, suppressed)
    return {
        "year": year or "",
        "year_end": year_end,
        "value": None if suppressed else value,
        "comparison_value": comparison,
        "comparison_label": _comparison_label(payload, point),
        "suppressed": suppressed,
        "reliability": label,
        "reliability_reason": reason,
    }


def indicator_rows(payload: dict, chapter: str) -> list[dict]:
    """One narrative row per indicator in the chapter, latest year first-class."""
    chapter_obj = find_chapter(payload, chapter)
    place = str(payload.get("place") or payload.get("geography") or "")
    rows = []
    raw_indicators = chapter_obj.get("indicators")
    if raw_indicators is None and isinstance(payload.get("indicators"), list):
        raw_indicators = payload["indicators"]
    if raw_indicators is None and isinstance(chapter_obj, list):
        raw_indicators = chapter_obj
    # fetch_from_athena chapter files are a list of table/figure rows.
    if raw_indicators is None:
        return rows
    seen = set()
    grouped: dict[str, list] = {}
    order = []
    looks_like_rows = raw_indicators and isinstance(raw_indicators[0], dict) and (
        "indicator_name" in raw_indicators[0] or "type" in raw_indicators[0]
    ) and "points" not in raw_indicators[0]
    if looks_like_rows:
        for item in raw_indicators:
            name = str(item.get("indicator_name") or item.get("name") or "").strip()
            if not name:
                continue
            if name not in grouped:
                grouped[name] = []
                order.append(name)
            grouped[name].append(item)
        for name in order:
            items = grouped[name]
            sample = next((item for item in items if item.get("type") == "figure"), items[0])
            suppressed = bool(sample.get("suppressed")) or str(sample.get("reliability") or "") == "Suppress"
            label, reason = _reliability_from_row(sample, suppressed)
            iid = str(sample.get("indicator_id") or sample.get("id") or site_plan.indicator_id(name))
            rows.append({
                "indicator_id": iid,
                "title": name,
                "unit": sample.get("unit") or "",
                "source": sample.get("source") or "",
                "place": sample.get("geography") or place,
                "year": sample.get("year") or "",
                "value": None if suppressed else sample.get("value"),
                "comparison_value": sample.get("comparison_value"),
                "comparison_label": sample.get("comparison_label") or payload.get("comparison") or "",
                "notes": sample.get("notes") or "",
                "reliability": label,
                "reliability_reason": reason,
                "suppressed": suppressed,
                "years": [{
                    "year": sample.get("year") or "",
                    "value": None if suppressed else sample.get("value"),
                    "comparison_value": sample.get("comparison_value"),
                    "comparison_label": sample.get("comparison_label") or "",
                    "suppressed": suppressed,
                    "reliability": label,
                    "reliability_reason": reason,
                }],
            })
        return rows

    for indicator in raw_indicators:
        if not isinstance(indicator, dict):
            continue
        name = str(indicator.get("name") or indicator.get("indicator_name") or indicator.get("title") or "").strip()
        if not name or name in seen:
            continue
        seen.add(name)
        points = [_point_dict(payload, indicator, point) for point in (indicator.get("points") or [])]
        latest = points[-1] if points else {
            "year": indicator.get("year") or "",
            "value": indicator.get("value"),
            "comparison_value": indicator.get("comparison_value"),
            "comparison_label": indicator.get("comparison_label") or payload.get("comparison") or "",
            "suppressed": bool(indicator.get("suppressed")),
            "reliability": indicator.get("reliability") or "Not assessed",
            "reliability_reason": indicator.get("reliability_reason") or "",
        }
        if not points:
            label, reason = _reliability_from_row(indicator, bool(latest.get("suppressed")))
            latest["reliability"] = label
            latest["reliability_reason"] = reason
            if latest["suppressed"]:
                latest["value"] = None
        iid = str(indicator.get("indicator_id") or indicator.get("id") or site_plan.indicator_id(name))
        rows.append({
            "indicator_id": iid,
            "title": name,
            "unit": indicator.get("unit") or "",
            "source": indicator.get("source") or "",
            "place": place,
            "year": latest.get("year") or "",
            "value": latest.get("value"),
            "comparison_value": latest.get("comparison_value"),
            "comparison_label": latest.get("comparison_label") or "",
            "notes": indicator.get("notes") or "",
            "reliability": latest.get("reliability") or "Not assessed",
            "reliability_reason": latest.get("reliability_reason") or "",
            "suppressed": bool(latest.get("suppressed")),
            "years": points or [latest],
        })
    return rows


def chapter_context(payload: dict, chapter: str) -> dict:
    chapter_obj = find_chapter(payload, chapter)
    rows = indicator_rows(payload, chapter)
    return {
        "place": payload.get("place") or payload.get("geography") or "",
        "slug": payload.get("slug") or "",
        "chapter_id": chapter_obj.get("id") or canonical_chapter(chapter),
        "chapter": chapter_file_slug(chapter),
        "title": chapter_obj.get("title") or chapter_file_slug(chapter),
        "intro": chapter_obj.get("intro") or "",
        "comparison": payload.get("comparison") or "",
        "indicators": rows,
    }


# ── schema ───────────────────────────────────────────────────────────

def validate_schema(narrative: dict) -> list[str]:
    """Return schema errors. Empty list means the object matches the house schema."""
    errors = []
    if not isinstance(narrative, dict):
        return ["Narrative must be a JSON object."]
    required = ["chapter_opening", "indicators", "closing_takeaway", "metadata"]
    for key in required:
        if key not in narrative:
            errors.append(f"Narrative is missing '{key}'.")
    extra = [key for key in narrative if key not in required]
    if extra:
        errors.append(f"Narrative has unexpected keys: {extra}.")
    if errors:
        return errors
    if not isinstance(narrative["chapter_opening"], str) or not narrative["chapter_opening"].strip():
        errors.append("chapter_opening must be a non-empty string.")
    if not isinstance(narrative["closing_takeaway"], str) or not narrative["closing_takeaway"].strip():
        errors.append("closing_takeaway must be a non-empty string.")
    indicators = narrative["indicators"]
    if not isinstance(indicators, list) or not indicators:
        errors.append("indicators must be a non-empty array.")
    else:
        for i, item in enumerate(indicators):
            if not isinstance(item, dict):
                errors.append(f"indicators[{i}] must be an object.")
                continue
            for key in ("indicator_id", "title", "paragraph"):
                if key not in item:
                    errors.append(f"indicators[{i}] is missing '{key}'.")
                elif not isinstance(item[key], str) or not str(item[key]).strip():
                    errors.append(f"indicators[{i}].{key} must be a non-empty string.")
            extra_item = [key for key in item if key not in {"indicator_id", "title", "paragraph"}]
            if extra_item:
                errors.append(f"indicators[{i}] has unexpected keys: {extra_item}.")
    metadata = narrative["metadata"]
    if not isinstance(metadata, dict):
        errors.append("metadata must be an object.")
    else:
        for key in ("place", "chapter", "model", "generated_at"):
            if key not in metadata:
                errors.append(f"metadata is missing '{key}'.")
            elif not isinstance(metadata[key], str) or not str(metadata[key]).strip():
                errors.append(f"metadata.{key} must be a non-empty string.")
        extra_meta = [key for key in metadata if key not in {"place", "chapter", "model", "generated_at"}]
        if extra_meta:
            errors.append(f"metadata has unexpected keys: {extra_meta}.")
    return errors


# ── prompt + model call ──────────────────────────────────────────────

def build_system_prompt() -> str:
    rules = RULES_PATH.read_text(encoding="utf-8")
    schema = json.dumps(load_schema(), indent=2, ensure_ascii=False)
    return (
        "You write Community Health Assessment chapter narrative.\n"
        "Follow every MUST in the rules below. Return only JSON that matches the schema.\n\n"
        f"{rules}\n\n"
        "# Output schema\n\n"
        f"```json\n{schema}\n```\n"
    )


def build_user_message(context: dict) -> str:
    slim = {
        "place": context["place"],
        "chapter_id": context["chapter_id"],
        "chapter": context["chapter"],
        "title": context["title"],
        "comparison": context.get("comparison") or "",
        "indicators": context["indicators"],
    }
    return (
        "Write the narrative for this one assessment chapter.\n"
        "Cover every indicator. Copy each indicator_id and title exactly.\n"
        "Use the reliability badge already on the row. Do not recompute it.\n"
        "If a value is Suppress, do not print the number.\n\n"
        f"Chapter rows:\n```json\n{json.dumps(slim, indent=2, ensure_ascii=False)}\n```\n\n"
        "Return only the chapter narrative JSON."
    )


def build_prompt(context: dict) -> str:
    return (
        "=== SYSTEM ===\n"
        + build_system_prompt()
        + "\n=== USER ===\n"
        + build_user_message(context)
    )


def _api_schema() -> dict:
    schema = load_schema()
    schema.pop("$schema", None)
    schema.pop("title", None)
    return schema


def _usage_int(usage, name: str) -> int:
    if usage is None:
        return 0
    value = usage.get(name, 0) if isinstance(usage, dict) else getattr(usage, name, 0)
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def token_usage(usage) -> dict:
    prices = TOKEN_PRICES_USD_PER_MILLION
    counts = {
        "input": _usage_int(usage, "input_tokens"),
        "output": _usage_int(usage, "output_tokens"),
        "cache_read": _usage_int(usage, "cache_read_input_tokens"),
        "cache_write": _usage_int(usage, "cache_creation_input_tokens"),
    }
    counts["cost_usd"] = (
        counts["input"] * prices["input"]
        + counts["output"] * prices["output"]
        + counts["cache_read"] * prices["cache_read"]
        + counts["cache_write"] * prices["cache_write_5m"]
    ) / 1_000_000
    return counts


def format_token_usage(info: dict, label: str = "Tokens") -> str:
    return (
        f"{label}: input {info['input']:,}  output {info['output']:,}  "
        f"cache-read {info['cache_read']:,}  cache-write {info['cache_write']:,}  "
        f"est. cost ${info['cost_usd']:.4f}"
    )


def _cached_system(system_text: str) -> list[dict]:
    return [{
        "type": "text",
        "text": system_text,
        "cache_control": {"type": "ephemeral"},
    }]


def generate_narrative(context: dict, provider: str = "anthropic",
                       model: str | None = None, region: str = "us-east-1") -> dict:
    try:
        import anthropic
    except ImportError:
        sys.exit("generate needs the Anthropic SDK: pip install anthropic")

    system = build_system_prompt()
    user = build_user_message(context)
    chosen = model or (DEFAULT_BEDROCK_MODEL if provider == "bedrock" else DEFAULT_MODEL)
    params = dict(
        max_tokens=8000,
        system=_cached_system(system),
        messages=[{"role": "user", "content": user}],
        output_config={"format": {"type": "json_schema", "schema": _api_schema()}},
    )
    try:
        if provider == "bedrock":
            client = anthropic.AnthropicBedrockMantle(aws_region=region)
            with client.messages.stream(model=chosen, **params) as stream:
                message = stream.get_final_message()
        else:
            client = anthropic.Anthropic()
            with client.messages.stream(model=chosen, **params) as stream:
                message = stream.get_final_message()
    except ImportError:
        sys.exit('Bedrock needs the AWS extras: pip install "anthropic[bedrock]"')
    except anthropic.AuthenticationError:
        sys.exit("Not signed in. Set ANTHROPIC_API_KEY. "
                 "For Bedrock, sign in to AWS.")
    except anthropic.PermissionDeniedError as e:
        sys.exit(f"Signed in, but this account cannot use that model: {e.message}")
    except anthropic.BadRequestError as e:
        sys.exit(f"The API rejected the request: {e.message}")
    except anthropic.RateLimitError:
        sys.exit("Rate limited after retries. Wait a minute and run it again.")
    except anthropic.APIConnectionError:
        sys.exit("Could not reach the API. Check your internet connection.")

    info = token_usage(getattr(message, "usage", None))
    print(format_token_usage(info), file=sys.stderr)
    generate_narrative.last_usage = info

    if getattr(message, "stop_reason", None) == "refusal":
        sys.exit("The model declined this request. Check the chapter rows for anything unusual.")
    if getattr(message, "stop_reason", None) == "max_tokens":
        sys.exit("The narrative was cut off (too long). Raise max_tokens or write a smaller chapter.")
    text = next(b.text for b in message.content if b.type == "text")
    narrative = json.loads(text)
    narrative.setdefault("metadata", {})
    narrative["metadata"]["place"] = context.get("place") or narrative["metadata"].get("place") or ""
    narrative["metadata"]["chapter"] = context.get("chapter") or narrative["metadata"].get("chapter") or ""
    narrative["metadata"]["model"] = chosen
    narrative["metadata"]["generated_at"] = (
        narrative["metadata"].get("generated_at")
        or _dt.datetime.now(_dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    )
    return narrative


# ── checker ──────────────────────────────────────────────────────────

def _all_text(narrative: dict) -> str:
    parts = [str(narrative.get("chapter_opening") or ""), str(narrative.get("closing_takeaway") or "")]
    for item in narrative.get("indicators") or []:
        if isinstance(item, dict):
            parts.append(str(item.get("paragraph") or ""))
            parts.append(str(item.get("title") or ""))
    return "\n".join(parts)


def _contains_phrase(text: str, phrase: str) -> bool:
    return re.search(rf"\b{re.escape(phrase)}\b", text, re.IGNORECASE) is not None


def _number_forms(value) -> list[str]:
    if value is None or isinstance(value, bool):
        return []
    try:
        number = float(value)
    except (TypeError, ValueError):
        return []
    forms = {str(value), str(number)}
    if abs(number - round(number)) < 1e-9:
        forms.add(str(int(round(number))))
        forms.add(f"{int(round(number)):,}")
    else:
        forms.add(f"{number:.1f}")
        forms.add(f"{number:,.1f}")
        trimmed = f"{number:.4f}".rstrip("0").rstrip(".")
        forms.add(trimmed)
    return [form for form in forms if form]


def _prints_value(text: str, value) -> bool:
    for form in _number_forms(value):
        if re.search(rf"(?<![\d.]){re.escape(form)}(?!\d)(?!\.\d)", text):
            return True
    return False


def _sentence_count(text: str) -> int:
    cleaned = " ".join(str(text or "").split())
    if not cleaned:
        return 0
    parts = [part for part in _SENTENCE_SPLIT.split(cleaned) if part.strip()]
    return len(parts)


def _paragraph_map(narrative: dict) -> dict[str, dict]:
    found = {}
    for item in narrative.get("indicators") or []:
        if not isinstance(item, dict):
            continue
        iid = str(item.get("indicator_id") or "").strip()
        title = str(item.get("title") or "").strip()
        if iid:
            found[iid] = item
        if title:
            found[title.casefold()] = item
    return found


def _row_paragraph(row: dict, mapped: dict) -> str:
    item = mapped.get(row["indicator_id"]) or mapped.get(str(row["title"]).casefold())
    if not item:
        return ""
    return str(item.get("paragraph") or "")


def check_narrative(narrative: dict, rows: list[dict] | None = None) -> tuple[list[str], list[str]]:
    """Return (errors, warnings). Errors break a MUST rule."""
    errors, warnings = [], []
    errors.extend(validate_schema(narrative))
    if errors:
        return errors, warnings

    text = _all_text(narrative)
    if _FIRST_PERSON.search(text):
        errors.append("Voice must stay third person. Do not write 'we', 'our county', or 'this department'.")

    for phrase in _BANNED_PHRASES:
        if _contains_phrase(text, phrase):
            errors.append(f"Banned phrase: '{phrase}'.")
    if _HEDGE_BEFORE_NUMBER.search(text):
        errors.append("Do not put 'about', 'approximately', or 'roughly' in front of a published value.")
    if _RATIO_PHRASE.search(text):
        errors.append("Do not compute 'times higher', 'times as likely', or 'percent higher' unless that ratio is a row.")
    if _JUDGMENT.search(text):
        # Allowed only when a row note itself uses that judgment.
        notes = " ".join(str(row.get("notes") or "") for row in (rows or []))
        if not _JUDGMENT.search(notes):
            errors.append("Do not write 'improved' or 'deteriorated' unless the row note uses that judgment.")

    takeaway = str(narrative.get("closing_takeaway") or "").strip()
    if _sentence_count(takeaway) != 1:
        errors.append("Closing takeaway must be a single sentence.")
    if _RECOMMENDATION.search(takeaway):
        errors.append("Closing takeaway must not include a recommendation.")

    if rows is None:
        return errors, warnings

    mapped = _paragraph_map(narrative)
    missing = []
    for row in rows:
        paragraph = _row_paragraph(row, mapped)
        if not paragraph:
            missing.append(row["indicator_id"])
            continue
        badge = str(row.get("reliability") or "")
        if row.get("suppressed") or badge == "Suppress":
            badge = "Suppress"
        if badge == "Suppress":
            values = [row.get("value")]
            for year in row.get("years") or []:
                if year.get("suppressed") or year.get("reliability") == "Suppress":
                    values.append(year.get("value"))
            leaked = [value for value in values if value is not None and _prints_value(paragraph, value)]
            # A suppressed payload already blanks the value. Still reject a leaked
            # comparison-looking print of a withheld county number when present.
            if leaked:
                errors.append(
                    f"{row['indicator_id']}: Suppress row printed its numeric value {leaked[0]}."
                )
            if not _WITHHELD.search(paragraph):
                errors.append(f"{row['indicator_id']}: Suppress row must say the value is withheld.")
            if not _NOT_ZERO.search(paragraph):
                errors.append(f"{row['indicator_id']}: Suppress row must say the withheld value is not zero.")
            if _SUPPRESS_ZERO.search(paragraph):
                errors.append(f"{row['indicator_id']}: Suppress row must not be described as zero or no cases.")
        elif badge == "Caution":
            if not _CAUTION_CAVEAT.search(paragraph):
                errors.append(
                    f"{row['indicator_id']}: Caution row must include a caution or unstable caveat."
                )
        elif badge == "Not assessed":
            if _NOT_ASSESSED_BAN.search(paragraph):
                errors.append(
                    f"{row['indicator_id']}: Not assessed must not be called unreliable, unstable, or suppressed."
                )
    if missing:
        errors.append(f"{len(missing)} indicator(s) not covered: {missing[:10]}")
    extra_ids = []
    row_ids = {row["indicator_id"] for row in rows}
    row_titles = {str(row["title"]).casefold() for row in rows}
    for item in narrative.get("indicators") or []:
        iid = str(item.get("indicator_id") or "")
        title = str(item.get("title") or "").casefold()
        if iid not in row_ids and title not in row_titles:
            extra_ids.append(iid or title)
    if extra_ids:
        warnings.append(f"Narrative lists indicators that are not in the chapter: {extra_ids[:10]}")
    return errors, warnings


# ── rendering helpers ────────────────────────────────────────────────

def paragraph_for(narrative: dict | None, indicator_id: str = "", title: str = "") -> str:
    if not narrative:
        return ""
    mapped = _paragraph_map(narrative)
    item = mapped.get(indicator_id) or mapped.get(str(title or "").casefold())
    if not item:
        return ""
    return str(item.get("paragraph") or "").strip()


def attach_narratives(payload: dict, narratives_dir: Path | None = None) -> dict:
    """Copy chapter narrative onto a place payload when a file exists.

    Leaves the payload unchanged when no narrative file is present.
    """
    if not isinstance(payload, dict):
        return payload
    slug = str(payload.get("slug") or "")
    place_name = str(payload.get("place") or "")
    place_keys = []
    for item in (slug, place_name, *place_candidates(slug), *default_place_slugs()):
        key = str(item or "").strip()
        if key and key not in place_keys:
            place_keys.append(key)
    for chapter in payload.get("chapters") or []:
        if not isinstance(chapter, dict):
            continue
        chapter_id = chapter.get("id") or chapter.get("title") or ""
        narrative = None
        for place in place_keys:
            narrative = load_narrative(place, chapter_id, narratives_dir)
            if narrative:
                break
        if narrative:
            chapter["narrative"] = narrative
        elif "narrative" in chapter:
            chapter.pop("narrative", None)
    return payload


def narrative_html(text: str, kind: str = "") -> str:
    import html as html_mod
    body = html_mod.escape(str(text or "").strip(), quote=False)
    if not body:
        return ""
    klass = "cha-narrative" + (f" cha-narrative-{kind}" if kind else "")
    return f'<p class="{klass}">{body}</p>'


# ── commands ─────────────────────────────────────────────────────────

def _write(obj, out):
    text = json.dumps(obj, indent=2, ensure_ascii=False) + "\n"
    if out:
        Path(out).parent.mkdir(parents=True, exist_ok=True)
        Path(out).write_text(text, encoding="utf-8")
        print(f"Wrote {out}")
    else:
        sys.stdout.write(text)


def _print_check(errors, warnings) -> int:
    for e in errors:
        print(f"  ERROR    {e}")
    for w in warnings:
        print(f"  warning  {w}")
    print(f"  {len(errors)} error(s), {len(warnings)} warning(s)")
    return 1 if errors else 0


def _context_from_args(args) -> dict:
    payload = load_place_payload(args.place, args.payload, args.from_live)
    if args.place and not payload.get("slug"):
        payload["slug"] = place_candidates(args.place)[0]
    return chapter_context(payload, args.chapter)


def cmd_prompt(args) -> int:
    context = _context_from_args(args)
    text = build_prompt(context)
    sys.stdout.write(text if text.endswith("\n") else text + "\n")
    return 0


def cmd_check(args) -> int:
    context = _context_from_args(args)
    narrative_path = Path(args.narrative) if args.narrative else default_out_path(
        args.place or context.get("slug") or "place", args.chapter
    )
    if not narrative_path.exists():
        print(f"No narrative file at {narrative_path}", file=sys.stderr)
        return 1
    narrative = load_json(narrative_path)
    errors, warnings = check_narrative(narrative, context["indicators"])
    return _print_check(errors, warnings)


def cmd_generate(args) -> int:
    context = _context_from_args(args)
    narrative = generate_narrative(context, args.provider, args.model, args.region)
    out = args.out or str(default_out_path(args.place or context.get("slug") or "place", args.chapter))
    _write(narrative, out)
    errors, warnings = check_narrative(narrative, context["indicators"])
    print("Rule check:", file=sys.stderr)
    return _print_check(errors, warnings)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    def add_input_args(p):
        p.add_argument("--place", help="Place slug, e.g. orange-county-ny or orange-county")
        p.add_argument("--chapter", required=True, help="Chapter slug, e.g. demographics")
        p.add_argument("--payload", help="Local place JSON. Skips the places folders and the live site.")
        p.add_argument("--from-live", action="store_true",
                       help="If no local payload exists, fetch the published GitHub Pages JSON.")

    p = sub.add_parser("prompt")
    add_input_args(p)
    p = sub.add_parser("check")
    add_input_args(p)
    p.add_argument("--narrative", help="Narrative JSON to check. Default: data/narratives/<place>/<chapter>.json")
    p = sub.add_parser("generate")
    add_input_args(p)
    p.add_argument("--out", help="Output JSON. Default: data/narratives/<place>/<chapter>.json")
    p.add_argument("--provider", choices=["anthropic", "bedrock"], default="anthropic")
    p.add_argument("--model", default=None, help=f"default {DEFAULT_MODEL} ({DEFAULT_BEDROCK_MODEL} on Bedrock)")
    p.add_argument("--region", default="us-east-1", help="AWS region for Bedrock")
    args = ap.parse_args(argv)
    if not args.place and not args.payload:
        print("Pass --place or --payload.", file=sys.stderr)
        return 2
    try:
        if args.cmd == "prompt":
            return cmd_prompt(args)
        if args.cmd == "check":
            return cmd_check(args)
        if args.cmd == "generate":
            return cmd_generate(args)
    except (FileNotFoundError, KeyError, ValueError) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    return 2


if __name__ == "__main__":
    sys.exit(main())
