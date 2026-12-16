#!/usr/bin/env python3
"""Load CDC PLACES, County Health Rankings, and ACS into cha.indicators.

    python -m pipeline.loaders.run --dry-run
    python -m pipeline.loaders.run --dry-run --update-map
    python -m pipeline.loaders.run --upload

--dry-run writes Parquet under data/athena/public/ and does not call AWS.
--upload writes the Parquet to this client's S3 partitions and applies the
Athena DDL (new columns, the public view, and the partitions) with the
current AWS credentials. The region is pipeline.aws_region, or AWS_REGION
when that variable is set.

Exit code 1 if a requested source fails. A missing Census API key skips ACS
with a warning and does not fail the run. Other sources are still written.
"""

from __future__ import annotations

import argparse
import sys
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from pipeline.loaders.acs import SOURCE_NAME as ACS_SOURCE  # noqa: E402
from pipeline.loaders.acs import CensusKeyRequired, load as load_acs  # noqa: E402
from pipeline.loaders.chapter_map_io import append_mappings, apply_titles, titles_by_owner  # noqa: E402
from pipeline.loaders.chr import SOURCE_NAME as CHR_SOURCE  # noqa: E402
from pipeline.loaders.chr import load as load_chr  # noqa: E402
from pipeline.loaders.geography import load_place  # noqa: E402
from pipeline.loaders.places import SOURCE_NAME as PLACES_SOURCE  # noqa: E402
from pipeline.loaders.places import load as load_places  # noqa: E402
from pipeline.loaders.publish import apply_ddl, upload_parquet  # noqa: E402
from pipeline.loaders.schema import to_frame, write_parquet  # noqa: E402

OUT_DIR = ROOT / "data" / "athena" / "public"
NUMBER_BASE = {
    "cdc-places": 11000,
    "county-health-rankings": 21000,
    "acs": 31000,
}
LOADERS = {
    "places": ("cdc-places", load_places, PLACES_SOURCE, "CDC PLACES"),
    "chr": ("county-health-rankings", load_chr, CHR_SOURCE, "County Health Rankings"),
    "acs": ("acs", load_acs, ACS_SOURCE, "American Community Survey"),
}


def _prepare(result, others, used, suffix):
    result["indicators"] = apply_titles(result["indicators"], others, used, suffix)
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--upload", action="store_true", help="Write S3 and apply Athena DDL")
    parser.add_argument("--dry-run", action="store_true", help="Write local Parquet only (the default)")
    parser.add_argument("--update-map", action="store_true", help="Append new titles to the chapter map")
    parser.add_argument("--sources", default="places,chr,acs", help="Comma-separated: places, chr, acs")
    args = parser.parse_args(argv)
    selected = [item.strip() for item in args.sources.split(",") if item.strip()]
    unknown = [item for item in selected if item not in LOADERS]
    if unknown:
        print(f"Unknown sources: {', '.join(unknown)}", file=sys.stderr)
        return 1

    place = load_place()
    print(
        f"Client {place.client_id}, FIPS {place.fips} ({place.county_name}, {place.state_name}), "
        f"comparison {place.comparison_label}, region {place.region}."
    )
    _ours, others = titles_by_owner()
    used = set()
    results = []
    failures = []
    skipped_acs = False
    for key in selected:
        dataset, loader, source_label, suffix = LOADERS[key]
        try:
            result = loader(place)
            result = _prepare(result, others, used, suffix)
            result["dataset"] = dataset
            result["source_label"] = source_label
            results.append(result)
            print(result["detail"])
        except CensusKeyRequired as exc:
            skipped_acs = True
            print(f"Warning: ACS was skipped. {exc}", file=sys.stderr)
        except Exception as exc:
            failures.append(f"{key}: {exc}")
            print(f"{key} failed: {exc}", file=sys.stderr)
            traceback.print_exc()

    written = []
    for result in results:
        frame = to_frame(result["indicators"], NUMBER_BASE[result["dataset"]])
        path = OUT_DIR / f"{result['dataset']}.parquet"
        write_parquet(frame, path)
        parquet_rows = len(frame)
        print(
            f"{result['dataset']}: {result['indicators_n']} indicators, "
            f"{parquet_rows} parquet rows (table and figure), "
            f"county records {result['county_rows']}, state records {result['state_rows']}."
        )
        if args.update_map:
            period = str(result.get("release_year") or result.get("year") or "")
            added = append_mappings(result["indicators"], result["source_label"], period)
            print(f"Chapter map: added {added} title(s) for {result['dataset']}.")
        if args.upload:
            try:
                uri = upload_parquet(place, result["dataset"], path)
            except Exception as exc:
                failures.append(f"upload {result['dataset']}: {exc}")
                print(f"::error::upload failed for {result['dataset']}: {exc}", file=sys.stderr)
                traceback.print_exc()
                continue
            print(f"Uploaded {uri}")
        written.append(result["dataset"])

    if args.upload and written:
        try:
            for note in apply_ddl(place, written):
                print(f"Athena: {note}")
        except Exception as exc:
            failures.append(f"athena: {exc}")
            print(f"::error::Athena DDL failed: {exc}", file=sys.stderr)
            traceback.print_exc()

    if not args.upload:
        print(f"Dry run: local Parquet is in {OUT_DIR}. Nothing was sent to AWS.")
    if failures:
        print("Failed: " + "; ".join(failures), file=sys.stderr)
        return 1
    if not results and not skipped_acs:
        print("No sources produced indicators.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
