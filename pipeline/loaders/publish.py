"""Write one dataset partition to S3 and register it in Athena.

The region is the caller's Place.region (county-config pipeline.aws_region,
or AWS_REGION when GitHub Actions has set it). The statements in
pipeline/sql/06, pipeline/sql/02, and pipeline/sql/07 are applied here.
"""

from __future__ import annotations

import re
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SQL_DIR = ROOT / "pipeline" / "sql"
COLUMNS_SQL = SQL_DIR / "06_add_reliability_columns.sql"
VIEW_SQL = SQL_DIR / "02_create_indicators_public_view.sql"
PARTITION_SQL = SQL_DIR / "07_register_public_source_partitions.sql"
_IDENT = re.compile(r"^[a-z_][a-z0-9_]*$", re.IGNORECASE)
_TYPE = {"double", "string", "bigint", "int", "timestamp"}


def _client(region: str, service: str):
    import boto3

    return boto3.client(service, region_name=region)


def upload_parquet(place, dataset: str, path: Path) -> str:
    bucket = place.bucket
    if not bucket or "YOUR-" in bucket:
        raise RuntimeError("Set pipeline.bucket in county-config.yml before uploading.")
    key_prefix = f"curated/indicators/client={place.client_id}/dataset={dataset}/"
    s3 = _client(place.region, "s3")
    token = None
    keys = []
    while True:
        kwargs = {"Bucket": bucket, "Prefix": key_prefix}
        if token:
            kwargs["ContinuationToken"] = token
        page = s3.list_objects_v2(**kwargs)
        keys.extend(item["Key"] for item in page.get("Contents") or [])
        if not page.get("IsTruncated"):
            break
        token = page.get("NextContinuationToken")
    if keys:
        for start in range(0, len(keys), 1000):
            chunk = keys[start:start + 1000]
            s3.delete_objects(Bucket=bucket, Delete={"Objects": [{"Key": key} for key in chunk]})
    key = key_prefix + "indicators.parquet"
    s3.put_object(Bucket=bucket, Key=key, Body=path.read_bytes())
    return f"s3://{bucket}/{key}"


def _start_query(place, sql: str, output: str | None):
    athena = _client(place.region, "athena")
    kwargs = {
        "QueryString": sql,
        "QueryExecutionContext": {"Database": "cha"},
        "WorkGroup": place.workgroup,
    }
    if output:
        kwargs["ResultConfiguration"] = {"OutputLocation": output}
    return athena.start_query_execution(**kwargs)


def _run_query(place, sql: str) -> list[list[str]]:
    from botocore.exceptions import ClientError

    try:
        started = _start_query(place, sql, None)
    except ClientError as exc:
        message = str(exc.response.get("Error", {}).get("Message") or "")
        if "output location" not in message.lower():
            raise RuntimeError(f"Athena could not start the query: {message or 'request failed'}") from exc
        output = f"s3://{place.bucket}/athena-results/{place.client_id}/"
        started = _start_query(place, sql, output)
    query_id = started["QueryExecutionId"]
    athena = _client(place.region, "athena")
    state = "RUNNING"
    reason = ""
    for _ in range(45):
        status = athena.get_query_execution(QueryExecutionId=query_id)["QueryExecution"]["Status"]
        state = status["State"]
        if state in {"SUCCEEDED", "FAILED", "CANCELLED"}:
            reason = status.get("StateChangeReason") or ""
            break
        time.sleep(2)
    if state != "SUCCEEDED":
        raise RuntimeError(f"Athena {state}: {reason}".strip())
    if not sql.lstrip().upper().startswith("SELECT"):
        return []
    result = athena.get_query_results(QueryExecutionId=query_id)
    rows = []
    for item in result.get("ResultSet", {}).get("Rows", [])[1:]:
        rows.append([cell.get("VarCharValue", "") for cell in item.get("Data", [])])
    return rows


# A keyword inside a -- comment is not a statement. The view file's header
# mentions "CREATE OR REPLACE VIEW", and matching that sent Athena a fragment
# that starts at the comment's closing parenthesis.
_LINE_COMMENT = re.compile(r"--[^\n]*")
_STATEMENT_START = re.compile(
    r"(?im)^\s*(?:CREATE\s+OR\s+REPLACE\s+VIEW|ALTER\s+TABLE)\b"
)


def strip_sql_comments(text: str) -> str:
    """Remove -- comments. These SQL files do not use -- inside string literals."""
    return _LINE_COMMENT.sub("", text)


def sql_statements(text: str) -> list[str]:
    """Statements whose keyword starts a line, with -- comments removed."""
    cleaned = strip_sql_comments(text)
    found = []
    for part in cleaned.split(";"):
        match = _STATEMENT_START.search(part)
        if not match:
            continue
        statement = part[match.start():].strip()
        if statement:
            found.append(statement)
    return found


def columns_in_add_sql(text: str) -> list[tuple[str, str]]:
    """Column names and types from pipeline/sql/06_add_reliability_columns.sql."""
    body = next(
        (item for item in sql_statements(text) if re.search(r"(?i)\bADD\s+COLUMNS\b", item)),
        "",
    )
    match = re.search(r"ADD\s+COLUMNS\s*\((.*)\)", body, flags=re.IGNORECASE | re.DOTALL)
    if not match:
        raise RuntimeError(f"{COLUMNS_SQL.name} has no ADD COLUMNS statement.")
    found = re.findall(r"([A-Za-z_][A-Za-z0-9_]*)\s+(double|string|bigint|int|timestamp)", match.group(1), re.I)
    columns = []
    for name, kind in found:
        if not _IDENT.match(name) or kind.lower() not in _TYPE:
            raise RuntimeError(f"Refusing column {name} {kind} from {COLUMNS_SQL.name}.")
        columns.append((name.lower(), kind.lower()))
    if not columns:
        raise RuntimeError(f"{COLUMNS_SQL.name} lists no columns.")
    return columns


def view_statement(text: str | None = None) -> str:
    """The CREATE OR REPLACE VIEW statement, comments removed.

    The match has to start a line. A mention of the same words inside a
    -- comment is not the statement Athena should run.
    """
    raw = VIEW_SQL.read_text(encoding="utf-8") if text is None else text
    matches = [
        item for item in sql_statements(raw)
        if re.match(r"(?i)^CREATE\s+OR\s+REPLACE\s+VIEW\b", item)
    ]
    if len(matches) != 1:
        raise RuntimeError(f"{VIEW_SQL.name} has no CREATE OR REPLACE VIEW statement.")
    return matches[0]


def _view_statement() -> str:
    return view_statement()


def _check_place(place) -> None:
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{1,39}", place.client_id):
        raise RuntimeError("client_id is not a safe partition value.")
    if not re.fullmatch(r"[a-z0-9][a-z0-9.-]{1,61}[a-z0-9]", place.bucket):
        raise RuntimeError("bucket name is not a safe S3 name.")


def partition_statements(place, datasets: list[str]) -> list[str]:
    """Statements from pipeline/sql/07, with this client's id and bucket filled in."""
    _check_place(place)
    wanted = set(datasets)
    statements = []
    for statement in sql_statements(PARTITION_SQL.read_text(encoding="utf-8")):
        if not any(f"dataset = '{name}'" in statement or f'dataset = "{name}"' in statement for name in wanted):
            continue
        filled = (
            statement
            .replace("{{client_id}}", place.client_id)
            .replace("{{bucket}}", place.bucket)
        )
        if "{{" in filled or "}}" in filled:
            raise RuntimeError(f"Unresolved placeholder in {PARTITION_SQL.name}.")
        statements.append(filled)
    if len(statements) != len(wanted):
        raise RuntimeError(f"{PARTITION_SQL.name} is missing a partition for {sorted(wanted)}.")
    return statements


def apply_ddl(place, datasets: list[str]) -> list[str]:
    """Add any missing reliability columns, replace the public view, and register partitions."""
    present = {
        row[0].strip().lower()
        for row in _run_query(
            place,
            "SELECT column_name FROM information_schema.columns "
            "WHERE table_schema = 'cha' AND table_name = 'indicators'",
        )
        if row
    }
    if not present:
        raise RuntimeError("Athena did not list columns for cha.indicators. The table has to exist before this load.")
    declared = columns_in_add_sql(COLUMNS_SQL.read_text(encoding="utf-8"))
    missing = [(name, kind) for name, kind in declared if name not in present]
    done = []
    if missing:
        clause = ", ".join(f"{name} {kind}" for name, kind in missing)
        _run_query(place, f"ALTER TABLE cha.indicators ADD COLUMNS ({clause})")
        done.append("added columns " + ", ".join(name for name, _kind in missing))
    else:
        done.append("reliability columns already on cha.indicators")
    _run_query(place, _view_statement())
    done.append("replaced cha.indicators_public")
    for statement in partition_statements(place, datasets):
        _run_query(place, statement)
        done.append("registered a partition")
    return done
