#!/usr/bin/env python3
"""
purge_public_sources.py — delete Orange County public-source partitions.

    python scripts/purge_public_sources.py            # dry run (the default)
    python scripts/purge_public_sources.py --execute  # delete those objects

Allow-list, hard-coded: cdc-places, county-health-rankings, acs.
template, reference, and reference_sql are refused. Any other dataset is refused.

Only this prefix is touched:
  s3://dq-cha-data-2026/curated/indicators/client=orange-county-ny/dataset=<name>/

Every S3 key has to start with one of those three prefixes. The script
drops those partitions and never drops cha.indicators. A denied partition
drop warns and the run continues. After a real delete it re-applies
pipeline/sql/02_create_indicators_public_view.sql the same way
scripts/apply_athena_sql.py does.

A delete is refused unless at least one of template, reference, and
reference_sql has more than 0 rows for this client. A keep dataset the
count query does not return is logged as absent and counts as 0. Those
three datasets are never deleted.

Exit code 1 if a keep dataset's row count changes (a missing dataset
counts as 0 before and after), or if any other non-public dataset has
fewer rows afterward than it did before.
"""

import argparse
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import apply_athena_sql  # noqa: E402
import pipeline_config  # noqa: E402

CLIENT_ID = "orange-county-ny"
BUCKET = "dq-cha-data-2026"
EXPECTED_ACCOUNT = "013845942397"
EXPECTED_REGION = "us-east-1"
EXPECTED_WORKGROUP = "cha-orange-county-ny"
DATABASE = "cha"

# The only datasets this script is allowed to delete.
PUBLIC_DATASETS = frozenset({"cdc-places", "county-health-rankings", "acs"})
# Excel rows (load_to_athena.EXCEL_DATASET) and both CHIRS partition names.
# 05_indicators_from_reference.sql writes reference. The Orange County rows
# already in Athena are reference_sql.
PROTECTED_DATASETS = frozenset({"template", "reference", "reference_sql"})
_KEPT_NAMES = "template, reference, and reference_sql"

COUNT_SQL = "SELECT client, dataset, COUNT(*) FROM cha.indicators GROUP BY 1,2"
_DATASET_NAME = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
_DROP_TABLE = re.compile(r"\bDROP\s+TABLE\b", re.IGNORECASE)
_LEGAL = frozenset(("cdc-places", "county-health-rankings", "acs"))
_NEVER = frozenset(("template", "reference", "reference_sql"))


class PurgeRefused(RuntimeError):
    """The request would delete something outside the public-source allow-list."""


def datasets_to_delete():
    """Exactly the three public datasets. Owner partitions never qualify."""
    chosen = frozenset(PUBLIC_DATASETS)
    blocked = chosen & (PROTECTED_DATASETS | _NEVER)
    if blocked or chosen != _LEGAL:
        names = ", ".join(sorted(chosen)) or "(empty)"
        raise PurgeRefused(
            f"Refusing delete set {{{names}}}. "
            "Only cdc-places, county-health-rankings, and acs can be deleted. "
            f"{_KEPT_NAMES} are never deleted."
        )
    return chosen


def object_prefix(dataset):
    """S3 key prefix for one allow-listed dataset. Any other name is refused."""
    if dataset not in datasets_to_delete() or not _DATASET_NAME.fullmatch(dataset or ""):
        raise PurgeRefused(
            f"Refusing dataset {dataset!r}. "
            "Only cdc-places, county-health-rankings, and acs can be deleted. "
            f"{_KEPT_NAMES} are never deleted."
        )
    return f"curated/indicators/client={CLIENT_ID}/dataset={dataset}/"


def allowed_prefixes():
    return {dataset: object_prefix(dataset) for dataset in sorted(datasets_to_delete())}


def assert_key_allowed(key):
    """Refuse a key that does not start with an allow-listed Orange County prefix."""
    if not isinstance(key, str) or not key or key.startswith(("/", "\\")) or "\\" in key:
        raise PurgeRefused(f"Refusing S3 key {key!r}.")
    parts = key.split("/")
    if any(part in {".", ".."} for part in parts):
        raise PurgeRefused(f"Refusing S3 key {key!r}.")
    head = ["curated", "indicators", f"client={CLIENT_ID}"]
    if parts[:3] != head or len(parts) < 5 or not parts[3].startswith("dataset="):
        raise PurgeRefused(
            f"Refusing S3 key {key!r}. It is outside client={CLIENT_ID}."
        )
    dataset = parts[3][len("dataset="):]
    if dataset in PROTECTED_DATASETS or dataset in _NEVER or dataset not in datasets_to_delete():
        raise PurgeRefused(
            f"Refusing S3 key {key!r}. dataset={dataset} is not in the delete allow-list. "
            f"{_KEPT_NAMES} are never deleted."
        )
    prefix = object_prefix(dataset)
    if not key.startswith(prefix):
        raise PurgeRefused(
            f"Refusing S3 key {key!r}. It does not start with {prefix!r}."
        )
    return key


def drop_partition_sql(dataset):
    """ALTER TABLE ... DROP PARTITION for one allow-listed dataset. Never DROP TABLE."""
    prefix = object_prefix(dataset)
    if not prefix.startswith(f"curated/indicators/client={CLIENT_ID}/dataset={dataset}/"):
        raise PurgeRefused(f"Refusing dataset {dataset!r}.")
    sql = (
        "ALTER TABLE cha.indicators DROP IF EXISTS PARTITION "
        f"(client='{CLIENT_ID}', dataset='{dataset}')"
    )
    if _DROP_TABLE.search(sql) or "template" in sql or "reference" in sql:
        raise PurgeRefused("Refusing SQL that drops a table or a protected dataset.")
    return sql


def require_config(cfg):
    expected = {
        "client_id": CLIENT_ID,
        "bucket": BUCKET,
        "aws_region": EXPECTED_REGION,
        "athena_workgroup": EXPECTED_WORKGROUP,
    }
    for key, want in expected.items():
        actual = cfg.get(key)
        if actual != want:
            raise PurgeRefused(
                f"Refusing pipeline.{key}={actual!r}. This script only runs for {key}={want!r}."
            )


def require_account(account_id):
    if account_id != EXPECTED_ACCOUNT:
        raise PurgeRefused(
            f"Refusing AWS account {account_id!r}. This script only runs in {EXPECTED_ACCOUNT}."
        )


def parse_counts(rows):
    """(client, dataset, count) rows into a dict. The third column is the count."""
    counts = {}
    for client, dataset, count in rows:
        counts[(str(client), str(dataset))] = int(count)
    return counts


def rows_from_frame(frame):
    rows = []
    for record in frame.itertuples(index=False):
        rows.append((record[0], record[1], record[2]))
    return rows


def kept_count_losses(before, after):
    """Kept (client, dataset) pairs whose count fell. Public datasets are not kept."""
    public = {(CLIENT_ID, dataset) for dataset in datasets_to_delete()}
    losses = []
    for key, count in sorted(before.items()):
        if key in public:
            continue
        later = int(after.get(key, 0))
        if later < count:
            losses.append((key[0], key[1], count, later))
    return losses


def format_counts(counts):
    lines = ["client\tdataset\tcount"]
    for (client, dataset), count in sorted(counts.items()):
        lines.append(f"{client}\t{dataset}\t{count}")
    if len(lines) == 1:
        lines.append("(no rows)")
    return "\n".join(lines)


def print_counts(label, counts):
    print(f"{label}: {COUNT_SQL}")
    print(format_counts(counts))


def keep_names():
    return tuple(sorted(PROTECTED_DATASETS | _NEVER))


def keep_count(counts, name):
    """Rows for one keep dataset. Omitted from the count query means 0."""
    return int(counts.get((CLIENT_ID, name), 0))


def keep_count_changes(before, after):
    """Keep datasets whose row count changed. A missing dataset counts as 0."""
    changes = []
    for name in keep_names():
        old = keep_count(before, name)
        new = keep_count(after, name)
        if old != new:
            changes.append((CLIENT_ID, name, old, new))
    return changes


def print_keep_datasets(label, counts):
    """Print each keep dataset's count. An omitted dataset is noted as absent."""
    print(f"{label} keep datasets for client={CLIENT_ID}:")
    for name in keep_names():
        if (CLIENT_ID, name) not in counts:
            print(f"  {name}: absent")
            print(f"Note: {name} is absent for client={CLIENT_ID} and counts as 0.")
        else:
            print(f"  {name}: {keep_count(counts, name)}")


def is_access_denied(exc):
    detail = f"{type(exc).__name__}: {exc}".lower()
    return (
        "accessdenied" in detail
        or "not authorized" in detail
        or "insufficient permissions" in detail
    )


def partition_warning(dataset, exc):
    detail = " ".join(f"{type(exc).__name__}: {exc}".split())
    return (
        f"::warning::Could not drop partition client={CLIENT_ID} dataset={dataset} "
        f"on cha.indicators ({detail}). "
        "The role needs glue:DeletePartition and glue:BatchDeletePartition "
        "on table/cha/indicators. cha.indicators was not dropped. Continuing."
    )


def list_prefix(s3, bucket, prefix):
    """List keys under one allow-listed prefix. A key outside it aborts the run."""
    if bucket != BUCKET:
        raise PurgeRefused(f"Refusing bucket {bucket!r}. Only {BUCKET} is in scope.")
    if prefix not in set(allowed_prefixes().values()):
        raise PurgeRefused(f"Refusing prefix {prefix!r}.")
    keys = []
    paginator = s3.get_paginator("list_objects_v2")
    for page in paginator.paginate(Bucket=bucket, Prefix=prefix):
        for item in page.get("Contents") or []:
            keys.append(assert_key_allowed(item["Key"]))
    return keys


def delete_keys(s3, bucket, keys):
    """Delete keys only after every key in the batch has been allowed."""
    if bucket != BUCKET:
        raise PurgeRefused(f"Refusing bucket {bucket!r}. Only {BUCKET} is in scope.")
    checked = [assert_key_allowed(key) for key in keys]
    if not checked:
        return []
    deleted = []
    for start in range(0, len(checked), 1000):
        chunk = checked[start:start + 1000]
        response = s3.delete_objects(
            Bucket=bucket,
            Delete={"Objects": [{"Key": key} for key in chunk], "Quiet": False},
        )
        errors = response.get("Errors") or []
        if errors:
            detail = "; ".join(
                f"{item.get('Key')}: {item.get('Code')} {item.get('Message')}"
                for item in errors
            )
            raise RuntimeError(f"S3 delete failed: {detail}")
        removed = []
        for item in response.get("Deleted") or []:
            removed.append(assert_key_allowed(item.get("Key")))
        if set(removed) != set(chunk):
            raise RuntimeError("S3 delete did not confirm every key in the allow-list batch.")
        deleted.extend(removed)
    return deleted


def public_view_plan():
    """The one idempotent statement in 02_create_indicators_public_view.sql."""
    path = apply_athena_sql.SQL_DIR / "02_create_indicators_public_view.sql"
    text = path.read_text(encoding="utf-8")
    run, parsed = apply_athena_sql.classify(text)
    if not run or len(parsed) != 1:
        raise PurgeRefused(f"{path.name} is not one idempotent statement.")
    statement = parsed[0]
    if not statement.upper().startswith("CREATE OR REPLACE VIEW"):
        raise PurgeRefused(f"{path.name} is not CREATE OR REPLACE VIEW.")
    if _DROP_TABLE.search(statement):
        raise PurgeRefused(f"{path.name} contains DROP TABLE.")
    return path, parsed


def reapply_public_view(cfg, apply=None):
    """Replace cha.indicators_public the same way apply_athena_sql.py does."""
    path, parsed = public_view_plan()
    print(f"Re-applying {path.name}")
    apply_fn = apply_athena_sql.apply_statement if apply is None else apply
    return apply_athena_sql.run_plan(cfg, [(path, True, parsed)], apply=apply_fn)


def fetch_counts(cfg):
    """Run the count query. ctas_approach=False so this does not create a table."""
    import awswrangler as wr

    frame = wr.athena.read_sql_query(
        COUNT_SQL,
        database=DATABASE,
        workgroup=cfg["athena_workgroup"],
        ctas_approach=False,
    )
    return parse_counts(rows_from_frame(frame))


def _drop_partition(dataset, cfg, apply, problems):
    sql = drop_partition_sql(dataset)
    print(sql)
    try:
        result = apply(sql, cfg)
    except Exception as exc:
        if is_access_denied(exc):
            print(partition_warning(dataset, exc))
            return
        problems.append(f"drop {dataset}: {exc}")
        print(f"::error::Could not drop partition dataset={dataset}: {exc}", file=sys.stderr)
        return
    query_id = apply_athena_sql._execution_id(result)
    suffix = f" ({query_id})" if query_id else ""
    print(f"Dropped partition dataset={dataset}{suffix}")


def _require_some_keep_rows(before):
    """Refuse a delete when every keep dataset is missing or has 0 rows."""
    counts = [(name, keep_count(before, name)) for name in keep_names()]
    if any(count > 0 for _, count in counts):
        return
    detail = ", ".join(f"{name}={count}" for name, count in counts)
    raise PurgeRefused(
        "Refusing to delete. None of "
        f"{_KEPT_NAMES} has rows greater than 0 for client={CLIENT_ID} "
        f"({detail}). At least one keep dataset has to have rows "
        "before anything is deleted."
    )


def run(execute, cfg, account_id, s3, read_counts, apply):
    require_config(cfg)
    require_account(account_id)
    print(
        f"Account {account_id}, region {cfg['aws_region']}, "
        f"workgroup {cfg['athena_workgroup']}, bucket {cfg['bucket']}."
    )
    print("Mode: execute" if execute else "Mode: dry run")
    print("Delete allow-list: " + ", ".join(sorted(datasets_to_delete())))
    print("Never deleted: " + ", ".join(sorted(PROTECTED_DATASETS)))

    before = read_counts()
    print_counts("before", before)
    print_keep_datasets("before", before)

    grouped = {}
    for dataset, prefix in allowed_prefixes().items():
        keys = list_prefix(s3, cfg["bucket"], prefix)
        grouped[dataset] = keys
        print(f"s3://{BUCKET}/{prefix}  {len(keys)} object(s)")
        for key in keys:
            print(f"  {key}")

    problems = []
    if not execute:
        print(
            "Dry run: no objects deleted, no partitions dropped, "
            "and cha.indicators_public was not replaced."
        )
    else:
        _require_some_keep_rows(before)
        for dataset in sorted(grouped):
            keys = grouped[dataset]
            try:
                if keys:
                    removed = delete_keys(s3, cfg["bucket"], keys)
                    print(f"Deleted {len(removed)} object(s) for dataset={dataset}.")
                else:
                    print(f"No objects for dataset={dataset}.")
            except PurgeRefused:
                raise
            except Exception as exc:
                problems.append(f"delete {dataset}: {exc}")
                print(f"::error::S3 delete failed for dataset={dataset}: {exc}", file=sys.stderr)
                break
            _drop_partition(dataset, cfg, apply, problems)
        reapply_public_view(cfg, apply)

    after = read_counts()
    print_counts("after", after)
    print_keep_datasets("after", after)
    losses = kept_count_losses(before, after)
    changes = keep_count_changes(before, after)
    reported = set()
    for client, dataset, old, new in losses:
        reported.add((client, dataset, old, new))
        print(
            f"::error::Kept dataset count dropped: client={client} dataset={dataset} "
            f"{old} -> {new}",
            file=sys.stderr,
        )
    for client, dataset, old, new in changes:
        if (client, dataset, old, new) in reported:
            continue
        print(
            f"::error::Keep dataset count changed: client={client} dataset={dataset} "
            f"{old} -> {new}",
            file=sys.stderr,
        )
    if losses or changes or problems:
        return 1
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument(
        "--execute",
        action="store_true",
        help="Delete the three public-source partitions. Omit for a dry run, which is the default.",
    )
    args = parser.parse_args(argv)
    try:
        cfg = pipeline_config.load()
        require_config(cfg)
        import boto3

        boto3.setup_default_session(region_name=cfg["aws_region"])
        account = boto3.client("sts").get_caller_identity()["Account"]
        s3 = boto3.client("s3")

        def read_counts():
            return fetch_counts(cfg)

        return run(
            args.execute,
            cfg,
            account,
            s3,
            read_counts,
            apply_athena_sql.apply_statement,
        )
    except PurgeRefused as exc:
        print(f"::error::{exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
