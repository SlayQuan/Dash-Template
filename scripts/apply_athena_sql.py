#!/usr/bin/env python3
"""
apply_athena_sql.py — run idempotent files in pipeline/sql/ on Athena.

    python scripts/apply_athena_sql.py

The publish workflow runs this after AWS sign-in and before
fetch_from_athena.py. Region and workgroup come from county-config.yml
(`pipeline.aws_region`, `pipeline.athena_workgroup`). AWS_REGION and
ATHENA_WORKGROUP override those, which is how GitHub Actions passes
vars.AWS_REGION (the credentials step exports AWS_REGION).

A file runs only when every statement is idempotent:
  CREATE OR REPLACE VIEW ...
  CREATE ... IF NOT EXISTS ...

Anything else is skipped and named in the log. INSERT, SELECT, and other
statements are not applied. A failed statement stops the build.

Query results use the workgroup's output location, the same way
fetch_from_athena.py does. This script does not print credentials.
"""

import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import pipeline_config  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
SQL_DIR = ROOT / "pipeline" / "sql"
DATABASE = "cha"

_CREATE_OR_REPLACE_VIEW = re.compile(r"^CREATE\s+OR\s+REPLACE\s+VIEW\b", re.IGNORECASE)
_CREATE = re.compile(r"^CREATE\b", re.IGNORECASE)
_IF_NOT_EXISTS = re.compile(r"\bIF\s+NOT\s+EXISTS\b", re.IGNORECASE)


def strip_comments(sql):
    """Drop block comments and -- line comments. Strings in these files have neither."""
    without_blocks = re.sub(r"/\*.*?\*/", " ", sql, flags=re.DOTALL)
    return re.sub(r"--[^\n]*", " ", without_blocks)


def statements(sql):
    """Non-empty statements, comments removed, trailing semicolons removed."""
    parts = []
    for chunk in strip_comments(sql).split(";"):
        text = " ".join(chunk.split())
        if text:
            parts.append(text)
    return parts


def is_idempotent_statement(statement):
    """True for CREATE OR REPLACE VIEW and CREATE ... IF NOT EXISTS only."""
    if _CREATE_OR_REPLACE_VIEW.match(statement):
        return True
    return bool(_CREATE.match(statement) and _IF_NOT_EXISTS.search(statement))


def classify(sql):
    """Return (run, statements). A file runs only when every statement is idempotent."""
    parsed = statements(sql)
    if not parsed:
        return False, []
    if all(is_idempotent_statement(item) for item in parsed):
        return True, parsed
    return False, parsed


def plan(sql_dir=SQL_DIR):
    """Sorted (path, run, statements) for every .sql file in the directory."""
    sql_dir = Path(sql_dir)
    rows = []
    for path in sorted(sql_dir.glob("*.sql")):
        run, parsed = classify(path.read_text(encoding="utf-8"))
        rows.append((path, run, parsed))
    return rows


def _execution_id(result):
    if isinstance(result, dict):
        query = result.get("QueryExecution") or {}
        return result.get("QueryExecutionId") or query.get("QueryExecutionId") or ""
    return str(result or "")


def apply_statement(statement, cfg):
    """Run one statement and wait. Raises the Athena error on failure."""
    import awswrangler as wr

    return wr.athena.start_query_execution(
        sql=statement,
        database=DATABASE,
        workgroup=cfg["athena_workgroup"],
        wait=True,
    )


def main():
    cfg = pipeline_config.load()
    print(f"Athena region: {cfg['aws_region']}")
    print(f"Athena workgroup: {cfg['athena_workgroup']}")
    print(f"Athena database: {DATABASE}")

    files = plan()
    if not files:
        print(f"No SQL files in {SQL_DIR}.")
        return

    import boto3
    boto3.setup_default_session(region_name=cfg["aws_region"])

    for path, run, parsed in files:
        if not run:
            print(
                f"Skipped {path.name}: not idempotent. "
                "Only CREATE OR REPLACE VIEW and CREATE ... IF NOT EXISTS run here."
            )
            continue
        for statement in parsed:
            print(f"Applying {path.name} ...")
            try:
                result = apply_statement(statement, cfg)
            except Exception as exc:
                print(
                    f"Athena statement failed in {path.name}.\n"
                    f"Workgroup: {cfg['athena_workgroup']}\n"
                    f"Region: {cfg['aws_region']}\n"
                    f"Database: {DATABASE}\n"
                    f"{type(exc).__name__}: {exc}\n"
                    "If this is an access error, the build role needs glue:CreateTable and "
                    "glue:UpdateTable on the cha view, plus the Athena and result-bucket "
                    "access it already uses to read. The pull request has that policy under "
                    "\"DQ steps (only if the apply step fails)\".",
                    file=sys.stderr,
                )
                sys.exit(1)
            query_id = _execution_id(result)
            suffix = f" ({query_id})" if query_id else ""
            print(f"Applied {path.name}{suffix}")


if __name__ == "__main__":
    main()
