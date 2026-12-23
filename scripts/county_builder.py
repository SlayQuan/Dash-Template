#!/usr/bin/env python3
"""Internal county CHA builder.

Owners pick one New York county, turn chapters / Leading Health Issues
sub-chapters / indicators on or off, set branding, and export a
single-county bundle with no public county picker.

    python scripts/county_builder.py init --place orange-county --out client-builds/orange-county.yml --from-live
    python scripts/county_builder.py build --config client-builds/orange-county.yml --out builds/orange-county --from-live
    python scripts/county_builder.py serve --from-live

The local UI is served only on 127.0.0.1. It is not part of the Quarto site.
"""
from __future__ import annotations

import argparse
import copy
import datetime as dt
import json
import re
import sys
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlparse

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
import lhi_structure  # noqa: E402
import narrative_gen  # noqa: E402
import place_payloads  # noqa: E402
import site_plan  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
LIVE_BASE = "https://slayquan.github.io/Dash-Template"
USER_AGENT = "Dash-Template-county-builder/1.0"
SLUG_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
HEX_RE = re.compile(r"^#[0-9A-Fa-f]{6}$")

CHAPTERS = (
    ("demographics", "05-demographics", "Demographics"),
    ("mortality", "06-mortality", "Mortality"),
    ("social-determinants", "07-sdoh", "Social determinants of health"),
    ("leading-health-issues", "08-leading-health-issues", "Leading health issues"),
    ("health-behaviors", "09-health-behaviors", "Health behaviors"),
)
CHAPTER_BY_SLUG = {slug: chapter_id for slug, chapter_id, _title in CHAPTERS}
CHAPTER_BY_ID = {chapter_id: slug for slug, chapter_id, _title in CHAPTERS}
CHAPTER_ALIASES = {
    "sdoh": "social-determinants",
    "07-sdoh": "social-determinants",
    "social-determinants-of-health": "social-determinants",
    "05-demographics": "demographics",
    "06-mortality": "mortality",
    "08-leading-health-issues": "leading-health-issues",
    "09-health-behaviors": "health-behaviors",
}
NARRATIVE_FILE_SLUGS = {
    "demographics": "demographics",
    "mortality": "mortality",
    "social-determinants": "sdoh",
    "leading-health-issues": "leading-health-issues",
    "health-behaviors": "health-behaviors",
}
DEFAULT_LHI = tuple(item["id"] for item in lhi_structure.SUBCHAPTERS[:7])
ALL_LHI_IDS = tuple(item["id"] for item in lhi_structure.SUBCHAPTERS)
LHI_TITLE_TO_ID = {item["title"]: item["id"] for item in lhi_structure.SUBCHAPTERS}
LHI_ID_TO_TITLE = {item["id"]: item["title"] for item in lhi_structure.SUBCHAPTERS}

DEFAULT_THEME = {
    "primary_color": "#0C3C5C",
    "accent_color": "#9A4518",
    "logo_path": "assets/logos/county-logo.svg",
}


class BuilderError(ValueError):
    """A manifest, path, or payload problem the CLI and API can report."""


def utc_now() -> str:
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def slug_ok(value: str) -> bool:
    return bool(SLUG_RE.fullmatch(str(value or "")))


def require_slug(value: str, label: str = "place slug") -> str:
    slug = str(value or "").strip().lower()
    if not slug_ok(slug):
        raise BuilderError(f"Invalid {label}: {value!r}")
    return slug


def canonical_chapter_slug(value: str) -> str:
    key = str(value or "").strip().lower()
    if key in CHAPTER_BY_SLUG:
        return key
    if key in CHAPTER_ALIASES:
        return CHAPTER_ALIASES[key]
    if key in CHAPTER_BY_ID:
        return CHAPTER_BY_ID[key]
    return key


def chapter_id_for(slug: str) -> str:
    canonical = canonical_chapter_slug(slug)
    return CHAPTER_BY_SLUG.get(canonical, canonical)


def indicator_keys(indicator: dict) -> set[str]:
    name = " ".join(str(indicator.get("name") or indicator.get("title") or "").split())
    iid = str(indicator.get("indicator_id") or indicator.get("id") or "").strip()
    if not iid and name:
        iid = site_plan.indicator_id(name)
    keys = set()
    if name:
        keys.add(name)
        keys.add(name.casefold())
    if iid:
        keys.add(iid)
        keys.add(iid.casefold())
    return keys


def exclusion_keys(values) -> set[str]:
    keys = set()
    for raw in values or []:
        text = " ".join(str(raw or "").split())
        if not text:
            continue
        keys.add(text)
        keys.add(text.casefold())
        keys.add(site_plan.indicator_id(text))
    return keys


def lhi_id_for(value: str) -> str:
    text = str(value or "").strip()
    if text in LHI_ID_TO_TITLE:
        return text
    if text in LHI_TITLE_TO_ID:
        return LHI_TITLE_TO_ID[text]
    folded = text.casefold()
    for item in lhi_structure.SUBCHAPTERS:
        if item["id"] == folded or item["title"].casefold() == folded:
            return item["id"]
    return lhi_structure.slug_for(text)


def _http_get_json(url: str):
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.loads(response.read().decode("utf-8"))


def load_json(path: Path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def write_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def load_yaml(path: Path) -> dict:
    data = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    if not isinstance(data, dict):
        raise BuilderError(f"{path} is not a YAML mapping.")
    return data


def dump_yaml(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        yaml.safe_dump(data, sort_keys=False, allow_unicode=True),
        encoding="utf-8",
    )


def default_county_name(slug: str) -> str:
    words = [part.capitalize() for part in slug.split("-") if part]
    if words and words[-1].casefold() != "county" and words[-1].casefold() != "region":
        words.append("County")
    return " ".join(words) or slug


def default_manifest(place_slug: str, payload: dict | None = None) -> dict:
    slug = require_slug(place_slug)
    county_name = (payload or {}).get("place") or default_county_name(slug)
    chapters = [item[0] for item in CHAPTERS]
    lhi = list(DEFAULT_LHI)
    if payload:
        present = []
        for chapter in payload.get("chapters") or []:
            slug_name = canonical_chapter_slug(chapter.get("id") or "")
            if slug_name in CHAPTER_BY_SLUG and slug_name not in present:
                present.append(slug_name)
        if present:
            chapters = present
        found = []
        for chapter in payload.get("chapters") or []:
            if canonical_chapter_slug(chapter.get("id") or "") != "leading-health-issues":
                continue
            for sub in chapter.get("subchapters") or []:
                sid = lhi_id_for(sub.get("id") or sub.get("title") or "")
                if sid and sid not in found:
                    found.append(sid)
            for indicator in chapter.get("indicators") or []:
                sid = lhi_id_for(indicator.get("subchapter") or "")
                if sid and sid not in found:
                    found.append(sid)
        if found:
            lhi = found
    return {
        "place_slug": slug,
        "county_name": county_name,
        "department_name": f"{county_name} Department of Health",
        "hosted_url": f"https://{slug}.thruline.io",
        "theme": dict(DEFAULT_THEME),
        "include_chapters": chapters,
        "include_lhi_subchapters": lhi,
        "exclude_indicators": [],
        "include_narratives": True,
    }


def validate_manifest(raw: dict) -> dict:
    if not isinstance(raw, dict):
        raise BuilderError("Manifest must be a YAML mapping.")
    slug = require_slug(raw.get("place_slug") or "")
    county_name = " ".join(str(raw.get("county_name") or "").split())
    if not county_name:
        raise BuilderError("county_name is required.")
    department = " ".join(str(raw.get("department_name") or "").split()) or f"{county_name} Department of Health"
    hosted = str(raw.get("hosted_url") or f"https://{slug}.thruline.io").strip()
    theme_in = raw.get("theme") if isinstance(raw.get("theme"), dict) else {}
    theme = {
        "primary_color": str(theme_in.get("primary_color") or DEFAULT_THEME["primary_color"]).strip(),
        "accent_color": str(theme_in.get("accent_color") or DEFAULT_THEME["accent_color"]).strip(),
        "logo_path": str(theme_in.get("logo_path") or DEFAULT_THEME["logo_path"]).strip(),
    }
    for key in ("primary_color", "accent_color"):
        if not HEX_RE.fullmatch(theme[key]):
            raise BuilderError(f"theme.{key} must be a #RRGGBB hex color.")
    if ".." in Path(theme["logo_path"]).parts or theme["logo_path"].startswith("/"):
        raise BuilderError("theme.logo_path must be a relative path inside the repo.")

    chapters = []
    for item in raw.get("include_chapters") or []:
        slug_name = canonical_chapter_slug(item)
        if slug_name not in chapters:
            chapters.append(slug_name)
    if not chapters:
        raise BuilderError("include_chapters must list at least one chapter.")

    lhi = []
    for item in raw.get("include_lhi_subchapters") or []:
        sid = lhi_id_for(item)
        if sid and sid not in lhi:
            lhi.append(sid)

    exclude = []
    for item in raw.get("exclude_indicators") or []:
        text = " ".join(str(item or "").split())
        if text and text not in exclude:
            exclude.append(text)

    narratives = raw.get("include_narratives")
    if narratives is None:
        narratives = True
    if not isinstance(narratives, bool):
        raise BuilderError("include_narratives must be true or false.")

    return {
        "place_slug": slug,
        "county_name": county_name,
        "department_name": department,
        "hosted_url": hosted,
        "theme": theme,
        "include_chapters": chapters,
        "include_lhi_subchapters": lhi,
        "exclude_indicators": exclude,
        "include_narratives": narratives,
    }


def payload_search_paths(root: Path, slug: str) -> list[Path]:
    paths = []
    for candidate in narrative_gen.place_candidates(slug):
        for folder in (root / "assets" / "places", root / "data" / "places"):
            path = folder / f"{candidate}.json"
            if path not in paths:
                paths.append(path)
    return paths


def load_index(root: Path, from_live: bool = False) -> dict:
    local = root / "assets" / "places" / "index.json"
    if local.exists():
        data = load_json(local)
        if isinstance(data, dict):
            return data
    if from_live:
        data = _http_get_json(f"{LIVE_BASE}/assets/places/index.json")
        if isinstance(data, dict):
            return data
        raise BuilderError("Live place index was not a JSON object.")
    raise BuilderError(
        "No local assets/places/index.json. Pass --from-live to read the published site."
    )


def load_place_payload(root: Path, slug: str, payload: str | Path | None = None,
                       from_live: bool = False) -> dict:
    if payload:
        path = Path(payload)
        if not path.is_absolute():
            path = (Path.cwd() / path).resolve()
        if not path.exists():
            raise BuilderError(f"No payload file at {path}")
        data = load_json(path)
        if not isinstance(data, dict):
            raise BuilderError(f"{path} is not a place payload object.")
        return data
    slug = require_slug(slug)
    for path in payload_search_paths(root, slug):
        if path.exists():
            data = load_json(path)
            if isinstance(data, dict):
                return data
    if from_live:
        errors = []
        for candidate in narrative_gen.place_candidates(slug):
            url = f"{LIVE_BASE}/assets/places/{candidate}.json"
            try:
                data = _http_get_json(url)
            except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError,
                    json.JSONDecodeError, OSError, ValueError) as exc:
                errors.append(f"{url}: {exc}")
                continue
            if isinstance(data, dict):
                return data
        detail = "; ".join(errors[:4]) if errors else "no URL tried"
        raise BuilderError(f"Could not fetch a live payload for {slug}. {detail}")
    tried = ", ".join(str(path) for path in payload_search_paths(root, slug))
    raise BuilderError(
        f"No local payload for {slug}. Looked in {tried}. "
        "Pass --payload FILE, or --from-live to read the published site."
    )


def _included_chapter_ids(manifest: dict) -> set[str]:
    ids = set()
    for slug in manifest["include_chapters"]:
        canonical = canonical_chapter_slug(slug)
        if canonical in CHAPTER_BY_SLUG:
            ids.add(CHAPTER_BY_SLUG[canonical])
        else:
            ids.add(chapter_id_for(slug))
    return ids


def _indicator_kept(indicator: dict, chapter_id: str, manifest: dict, excluded: set[str]) -> bool:
    if indicator_keys(indicator) & excluded:
        return False
    if chapter_id == lhi_structure.CHAPTER_ID:
        allowed = {lhi_id_for(item) for item in manifest["include_lhi_subchapters"]}
        sub_id = lhi_id_for(indicator.get("subchapter") or "")
        if allowed and sub_id not in allowed:
            return False
        if not allowed:
            return False
    return True


def filter_payload(payload: dict, manifest: dict) -> tuple[dict, dict]:
    """Return a filtered copy of the place payload and count details."""
    source = copy.deepcopy(payload)
    included_ids = _included_chapter_ids(manifest)
    excluded = exclusion_keys(manifest.get("exclude_indicators"))
    original_chapters = list(source.get("chapters") or [])
    kept_chapters = []
    included_chapter_slugs = []
    excluded_chapter_slugs = []
    included_indicators = 0
    excluded_indicators = 0
    total_indicators = 0
    included_lhi = []
    excluded_lhi = []
    original_lhi = []

    for chapter in original_chapters:
        chapter_id = str(chapter.get("id") or "")
        slug = canonical_chapter_slug(chapter_id)
        indicators = list(chapter.get("indicators") or [])
        total_indicators += len(indicators)
        if chapter_id == lhi_structure.CHAPTER_ID:
            for sub in chapter.get("subchapters") or []:
                sid = lhi_id_for(sub.get("id") or sub.get("title") or "")
                if sid and sid not in original_lhi:
                    original_lhi.append(sid)
            for indicator in indicators:
                sid = lhi_id_for(indicator.get("subchapter") or "")
                if sid and sid not in original_lhi:
                    original_lhi.append(sid)

        chapter_on = chapter_id in included_ids or slug in manifest["include_chapters"]
        if not chapter_on:
            excluded_indicators += len(indicators)
            if slug not in excluded_chapter_slugs:
                excluded_chapter_slugs.append(slug)
            if chapter_id == lhi_structure.CHAPTER_ID:
                excluded_lhi = list(original_lhi)
            continue

        kept = []
        for indicator in indicators:
            if _indicator_kept(indicator, chapter_id, manifest, excluded):
                kept.append(indicator)
            else:
                excluded_indicators += 1
        included_indicators += len(kept)
        chapter["indicators"] = kept
        if chapter_id == lhi_structure.CHAPTER_ID:
            chapter["subchapters"] = lhi_structure.tree_from_placements(kept)
            present = [lhi_id_for(item.get("id") or item.get("title") or "") for item in chapter["subchapters"]]
            included_lhi = [sid for sid in present if sid]
            excluded_lhi = [sid for sid in original_lhi if sid not in included_lhi]
        kept_chapters.append(chapter)
        if slug not in included_chapter_slugs:
            included_chapter_slugs.append(slug)

    for slug in manifest["include_chapters"]:
        canonical = canonical_chapter_slug(slug)
        if canonical in CHAPTER_BY_SLUG and canonical not in included_chapter_slugs:
            # Requested assessment chapter was not in the payload.
            pass
    for slug, chapter_id, _title in CHAPTERS:
        if slug not in included_chapter_slugs and slug not in excluded_chapter_slugs:
            if chapter_id not in {str(ch.get("id") or "") for ch in original_chapters}:
                if slug not in manifest["include_chapters"]:
                    excluded_chapter_slugs.append(slug)

    source["chapters"] = kept_chapters
    source["glance"] = place_payloads.glance_items(kept_chapters)
    source["slug"] = manifest["place_slug"]
    if manifest.get("county_name"):
        source["place"] = manifest["county_name"]
    counts = {
        "chapters": {
            "included": len(included_chapter_slugs),
            "excluded": len(excluded_chapter_slugs),
            "included_slugs": included_chapter_slugs,
            "excluded_slugs": excluded_chapter_slugs,
        },
        "lhi_subchapters": {
            "included": len(included_lhi),
            "excluded": len(excluded_lhi),
            "included_slugs": included_lhi,
            "excluded_slugs": excluded_lhi,
        },
        "indicators": {
            "included": included_indicators,
            "excluded": excluded_indicators,
            "total": total_indicators,
        },
    }
    return source, counts


def included_indicator_lookup(payload: dict) -> tuple[set[str], set[str]]:
    ids = set()
    titles = set()
    for chapter in payload.get("chapters") or []:
        for indicator in chapter.get("indicators") or []:
            name = " ".join(str(indicator.get("name") or "").split())
            iid = str(indicator.get("indicator_id") or indicator.get("id") or "").strip()
            if not iid and name:
                iid = site_plan.indicator_id(name)
            if iid:
                ids.add(iid)
            if name:
                titles.add(name.casefold())
    return ids, titles


def filter_narrative(narrative: dict, payload: dict) -> dict | None:
    if not isinstance(narrative, dict):
        return None
    ids, titles = included_indicator_lookup(payload)
    kept = []
    for item in narrative.get("indicators") or []:
        if not isinstance(item, dict):
            continue
        iid = str(item.get("indicator_id") or "").strip()
        title = " ".join(str(item.get("title") or "").split())
        if (iid and iid in ids) or (title and title.casefold() in titles):
            kept.append(item)
    if not kept:
        return None
    filtered = copy.deepcopy(narrative)
    filtered["indicators"] = kept
    return filtered


def find_narrative_files(root: Path, slug: str, chapter_slug: str) -> Path | None:
    narratives_dir = root / "data" / "narratives"
    file_slug = NARRATIVE_FILE_SLUGS.get(chapter_slug, chapter_slug)
    chapter_id = CHAPTER_BY_SLUG.get(chapter_slug, chapter_slug)
    names = []
    for name in (file_slug, chapter_slug, chapter_id):
        if name and name not in names:
            names.append(name)
    for place in narrative_gen.place_candidates(slug):
        for name in names:
            path = narratives_dir / place / f"{name}.json"
            if path.exists():
                return path
    return None


def branded_config(root: Path, manifest: dict) -> dict:
    base_path = root / "county-config.yml"
    config = load_yaml(base_path) if base_path.exists() else {}
    cycle = str((config.get("county") or {}).get("cycle") or "2025–2030")
    config["title"] = f"{manifest['county_name']}, NY Community Health Assessment {cycle}"
    config["author"] = manifest["department_name"]
    county = dict(config.get("county") or {})
    county["name"] = manifest["county_name"]
    county.setdefault("state", "New York")
    county.setdefault("cycle", cycle)
    config["county"] = county
    department = dict(config.get("department") or {})
    department["name"] = manifest["department_name"]
    department["logo"] = manifest["theme"]["logo_path"]
    config["department"] = department
    colors = dict(config.get("colors") or {})
    colors["primary"] = manifest["theme"]["primary_color"]
    colors["accent"] = manifest["theme"]["accent_color"]
    colors.setdefault("secondary", "#0E6B62")
    config["colors"] = colors
    pipeline = dict(config.get("pipeline") or {})
    pipeline["chat_allowed_origin"] = manifest["hosted_url"]
    config["pipeline"] = pipeline
    config["site"] = {
        "public_place_picker": False,
        "single_county_slug": manifest["place_slug"],
        "hosted_url": manifest["hosted_url"],
        "include_chapters": list(manifest["include_chapters"]),
    }
    return config


def single_county_index(payload: dict) -> dict:
    entry = {
        "slug": payload.get("slug"),
        "name": payload.get("place"),
        "kind": payload.get("kind") or "county",
        "region": payload.get("region") or "",
    }
    return {
        "places": [entry],
        "dropdown": place_payloads.dropdown_lists([entry]),
    }


def init_manifest(root: Path, place: str, out: Path, payload: str | Path | None = None,
                  from_live: bool = False) -> dict:
    slug = require_slug(place)
    loaded = None
    try:
        loaded = load_place_payload(root, slug, payload=payload, from_live=from_live)
    except BuilderError:
        if payload or from_live:
            raise
    manifest = default_manifest(slug, loaded)
    dump_yaml(Path(out), manifest)
    return manifest


def build_bundle(root: Path, config_path: Path, out_dir: Path,
                 payload: str | Path | None = None, from_live: bool = False) -> dict:
    manifest = validate_manifest(load_yaml(config_path))
    source = load_place_payload(root, manifest["place_slug"], payload=payload, from_live=from_live)
    filtered, counts = filter_payload(source, manifest)
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    dump_yaml(out_dir / "county-config.yml", branded_config(root, manifest))
    write_json(out_dir / "assets" / "places" / f"{manifest['place_slug']}.json", filtered)
    write_json(out_dir / "assets" / "places" / "index.json", single_county_index(filtered))

    narrative_files = []
    if manifest["include_narratives"]:
        included_slugs = [
            canonical_chapter_slug(chapter.get("id") or "")
            for chapter in filtered.get("chapters") or []
        ]
        for chapter_slug in included_slugs:
            if chapter_slug not in CHAPTER_BY_SLUG:
                continue
            found = find_narrative_files(root, manifest["place_slug"], chapter_slug)
            if found is None:
                continue
            narrative = load_json(found)
            filtered_narrative = filter_narrative(narrative, filtered)
            if not filtered_narrative:
                continue
            file_slug = NARRATIVE_FILE_SLUGS.get(chapter_slug, chapter_slug)
            dest = out_dir / "data" / "narratives" / manifest["place_slug"] / f"{file_slug}.json"
            write_json(dest, filtered_narrative)
            narrative_files.append(str(dest.relative_to(out_dir)))

    logo_rel = manifest["theme"]["logo_path"]
    logo_src = root / logo_rel
    if logo_src.exists() and logo_src.is_file():
        dest = out_dir / logo_rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(logo_src.read_bytes())

    summary = {
        "place_slug": manifest["place_slug"],
        "county_name": manifest["county_name"],
        "generated_at": utc_now(),
        "chapters": counts["chapters"],
        "lhi_subchapters": counts["lhi_subchapters"],
        "indicators": counts["indicators"],
        "narratives": {
            "included": len(narrative_files),
            "files": narrative_files,
        },
        "public_place_picker": False,
        "output": str(out_dir),
    }
    write_json(out_dir / "build-summary.json", summary)
    return summary


def list_manifests(root: Path) -> list[dict]:
    folder = root / "client-builds"
    found = []
    if not folder.exists():
        return found
    for path in sorted(folder.glob("*.yml")):
        if path.name.endswith(".example.yml"):
            slug = path.name[: -len(".example.yml")]
        else:
            slug = path.stem
        if not slug_ok(slug):
            continue
        found.append({"slug": slug, "path": str(path.relative_to(root)), "example": path.name.endswith(".example.yml")})
    return found


def manifest_path(root: Path, slug: str) -> Path:
    slug = require_slug(slug)
    folder = (root / "client-builds").resolve()
    path = (folder / f"{slug}.yml").resolve()
    if path.parent != folder:
        raise BuilderError("Refusing path outside client-builds.")
    return path


def save_manifest(root: Path, raw: dict) -> dict:
    manifest = validate_manifest(raw)
    path = manifest_path(root, manifest["place_slug"])
    dump_yaml(path, manifest)
    return {"saved": str(path.relative_to(root)), "manifest": manifest}


def load_manifest_file(root: Path, slug: str) -> dict:
    slug = require_slug(slug)
    folder = root / "client-builds"
    candidates = [
        folder / f"{slug}.yml",
        folder / f"{slug}.example.yml",
    ]
    for path in candidates:
        resolved = path.resolve()
        if folder.resolve() not in resolved.parents and resolved.parent != folder.resolve():
            raise BuilderError("Refusing path outside client-builds.")
        if path.exists():
            return validate_manifest(load_yaml(path))
    raise BuilderError(f"No manifest for {slug}.")


def _json_response(status: int, payload) -> tuple[int, str, bytes]:
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    return status, "application/json; charset=utf-8", body


def _error(status: int, message: str) -> tuple[int, str, bytes]:
    return _json_response(status, {"error": message})


def _read_json_body(body: bytes):
    if not body:
        return {}
    try:
        data = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise BuilderError(f"Request body must be JSON. {exc}") from exc
    if not isinstance(data, dict):
        raise BuilderError("Request body must be a JSON object.")
    return data


def dispatch_api(root: Path, method: str, path: str, body: bytes = b"",
                 from_live: bool = False) -> tuple[int, str, bytes] | None:
    parsed = urlparse(path)
    route = unquote(parsed.path)
    if not route.startswith("/api/"):
        return None
    method = method.upper()
    try:
        if method == "GET" and route == "/api/places":
            return _json_response(200, load_index(root, from_live=from_live))
        if method == "GET" and route.startswith("/api/place/"):
            slug = route[len("/api/place/"):]
            if "/" in slug or not slug_ok(slug):
                return _error(400, "Invalid place slug.")
            payload = load_place_payload(root, slug, from_live=from_live)
            return _json_response(200, payload)
        if method == "GET" and route == "/api/manifests":
            return _json_response(200, {"manifests": list_manifests(root)})
        if method == "GET" and route.startswith("/api/manifest/"):
            slug = route[len("/api/manifest/"):]
            if "/" in slug or not slug_ok(slug):
                return _error(400, "Invalid manifest slug.")
            return _json_response(200, load_manifest_file(root, slug))
        if method == "POST" and route == "/api/manifest/save":
            data = _read_json_body(body)
            raw = data.get("manifest") if isinstance(data.get("manifest"), dict) else data
            if data.get("place_slug") and not raw.get("place_slug"):
                raw = dict(raw)
                raw["place_slug"] = data["place_slug"]
            saved = save_manifest(root, raw)
            return _json_response(200, saved)
        if method == "POST" and route == "/api/build":
            data = _read_json_body(body)
            slug = data.get("place_slug") or data.get("slug")
            config = data.get("config")
            builds_root = (root / "client-builds").resolve()
            if config:
                config_path = Path(str(config))
                if not config_path.is_absolute():
                    config_path = (root / config_path).resolve()
                else:
                    config_path = config_path.resolve()
                if config_path.parent != builds_root:
                    return _error(400, "Config path must stay inside client-builds.")
                stem = config_path.name[: -len(".example.yml")] if config_path.name.endswith(".example.yml") else config_path.stem
                if not slug_ok(stem):
                    return _error(400, "Invalid manifest slug.")
            else:
                slug = require_slug(slug or "")
                config_path = manifest_path(root, slug)
            if not config_path.exists():
                example = builds_root / f"{config_path.stem}.example.yml"
                if example.exists():
                    config_path = example
                else:
                    return _error(404, f"No manifest at {config_path.name}.")
            manifest = validate_manifest(load_yaml(config_path))
            out_dir = root / "builds" / manifest["place_slug"]
            summary = build_bundle(
                root,
                config_path,
                out_dir,
                payload=data.get("payload"),
                from_live=from_live or bool(data.get("from_live")),
            )
            return _json_response(200, summary)
        return _error(404, "Unknown API route.")
    except BuilderError as exc:
        message = str(exc)
        status = 400 if "Invalid" in message or "required" in message or "must" in message else 404
        if "path" in message.lower() or "outside" in message.lower():
            status = 400
        return _error(status, message)


def safe_builder_file(root: Path, route: str) -> Path | None:
    builder = (root / "builder").resolve()
    relative = "index.html" if route in {"", "/"} else route.lstrip("/")
    if relative.startswith("api/"):
        return None
    candidate = (builder / relative).resolve()
    if candidate != builder and builder not in candidate.parents:
        return None
    if candidate.is_file():
        return candidate
    return None


CONTENT_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
}


def handle_request(root: Path, method: str, path: str, body: bytes = b"",
                   from_live: bool = False) -> tuple[int, str, bytes]:
    api = dispatch_api(root, method, path, body, from_live=from_live)
    if api is not None:
        return api
    if method.upper() not in {"GET", "HEAD"}:
        return _error(405, "Method not allowed.")
    route = unquote(urlparse(path).path)
    target = safe_builder_file(root, route)
    if target is None:
        return 404, "text/plain; charset=utf-8", b"Not found"
    content_type = CONTENT_TYPES.get(target.suffix.lower(), "application/octet-stream")
    data = b"" if method.upper() == "HEAD" else target.read_bytes()
    return 200, content_type, data


def make_handler(root: Path, from_live: bool):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format, *args):  # noqa: A003
            sys.stderr.write("%s - %s\n" % (self.address_string(), format % args))

        def _send(self, status: int, content_type: str, body: bytes) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)

        def _body(self) -> bytes:
            length = int(self.headers.get("Content-Length") or 0)
            if length <= 0:
                return b""
            if length > 2_000_000:
                return b""
            return self.rfile.read(length)

        def do_GET(self):  # noqa: N802
            status, content_type, body = handle_request(root, "GET", self.path, from_live=from_live)
            self._send(status, content_type, body)

        def do_HEAD(self):  # noqa: N802
            status, content_type, body = handle_request(root, "HEAD", self.path, from_live=from_live)
            self._send(status, content_type, body)

        def do_POST(self):  # noqa: N802
            status, content_type, body = handle_request(
                root, "POST", self.path, self._body(), from_live=from_live
            )
            self._send(status, content_type, body)

    return Handler


def serve(root: Path, port: int = 8765, from_live: bool = False) -> None:
    handler = make_handler(root, from_live)
    server = ThreadingHTTPServer(("127.0.0.1", port), handler)
    print(f"County CHA builder: http://127.0.0.1:{port}/", flush=True)
    print("Local only. Press Ctrl+C to stop.", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.", flush=True)
    finally:
        server.server_close()


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)

    init_p = sub.add_parser("init", help="Write a starter manifest with everything enabled.")
    init_p.add_argument("--place", required=True)
    init_p.add_argument("--out", required=True)
    init_p.add_argument("--from-live", action="store_true")
    init_p.add_argument("--payload", default=None)

    build_p = sub.add_parser("build", help="Write a single-county bundle.")
    build_p.add_argument("--config", required=True)
    build_p.add_argument("--out", required=True)
    build_p.add_argument("--from-live", action="store_true")
    build_p.add_argument("--payload", default=None)

    serve_p = sub.add_parser("serve", help="Serve the local builder UI on 127.0.0.1.")
    serve_p.add_argument("--port", type=int, default=8765)
    serve_p.add_argument("--from-live", action="store_true")

    args = parser.parse_args(argv)
    try:
        if args.command == "init":
            manifest = init_manifest(ROOT, args.place, Path(args.out), payload=args.payload, from_live=args.from_live)
            print(f"Wrote {args.out} for {manifest['county_name']}.")
            return 0
        if args.command == "build":
            summary = build_bundle(ROOT, Path(args.config), Path(args.out), payload=args.payload, from_live=args.from_live)
            print(json.dumps(summary, indent=2))
            return 0
        if args.command == "serve":
            serve(ROOT, port=args.port, from_live=args.from_live)
            return 0
    except BuilderError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    return 1


if __name__ == "__main__":
    sys.exit(main())
