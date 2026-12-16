"""Which pipeline/sql files the build is allowed to run. No AWS calls."""

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import apply_athena_sql  # noqa: E402


class ApplySqlTests(unittest.TestCase):
    def test_only_the_view_file_is_idempotent(self):
        planned = apply_athena_sql.plan(ROOT / "pipeline" / "sql")
        applied = [path.name for path, run, _parsed in planned if run]
        skipped = [path.name for path, run, _parsed in planned if not run]
        self.assertEqual(
            applied,
            [
                "02_create_indicators_public_view.sql",
                "08_create_chirs_statewide_view.sql",
            ],
        )
        self.assertEqual(
            skipped,
            [
                "01_check_table.sql",
                "03_spot_check.sql",
                "04_raw_csv_to_indicators_example.sql",
                "05_indicators_from_reference.sql",
                "06_add_reliability_columns.sql",
                "07_register_public_source_partitions.sql",
            ],
        )

    def test_view_statement_still_passes_numerator_through(self):
        text = (ROOT / "pipeline" / "sql" / "02_create_indicators_public_view.sql").read_text(encoding="utf-8")
        run, parsed = apply_athena_sql.classify(text)
        self.assertTrue(run)
        self.assertEqual(len(parsed), 1)
        self.assertIn("CREATE OR REPLACE VIEW", parsed[0].upper())
        self.assertIn("AS numerator", parsed[0])

    def test_public_view_keeps_template_and_reference(self):
        """Publish and the load workflow must apply the same owner-dataset view."""
        sys.path.insert(0, str(ROOT))
        import load_to_athena
        from pipeline.loaders.publish import view_statement

        self.assertEqual(load_to_athena.EXCEL_DATASET, "template")
        text = (ROOT / "pipeline" / "sql" / "02_create_indicators_public_view.sql").read_text(encoding="utf-8")
        run, parsed = apply_athena_sql.classify(text)
        self.assertTrue(run)
        published = " ".join(view_statement().split())
        self.assertEqual(parsed, [published])
        self.assertEqual(" ".join(view_statement(text).split()), published)
        allow = "WHERE dataset IN ('template','reference','reference_sql')"
        statement = parsed[0]
        self.assertEqual(statement.count(allow), 1)
        self.assertIn(f"FROM cha.indicators {allow}", statement)
        self.assertLess(statement.index(allow), statement.index("WHERE rn = 1"))
        for blocked in (
            "cdc-places",
            "county-health-rankings",
            "dataset = 'acs'",
            "dataset <>",
            "dataset !=",
            "not in",
        ):
            self.assertNotIn(blocked, statement.lower())

    def test_create_if_not_exists_is_idempotent_and_insert_is_not(self):
        create = "CREATE TABLE IF NOT EXISTS cha.example (id int);"
        self.assertTrue(apply_athena_sql.classify(create)[0])
        mixed = create + "\nINSERT INTO cha.example VALUES (1);"
        self.assertFalse(apply_athena_sql.classify(mixed)[0])
        self.assertFalse(apply_athena_sql.classify("SELECT 1;")[0])

    def test_publish_workflow_applies_sql_after_signin_and_before_fetch(self):
        text = (ROOT / ".github" / "workflows" / "publish.yml").read_text(encoding="utf-8")
        sign_in = text.index("aws-actions/configure-aws-credentials")
        account = text.index("aws sts get-caller-identity --query Account --output text")
        apply = text.index("python scripts/apply_athena_sql.py")
        fetch = text.index("python scripts/fetch_from_athena.py")
        artifact = text.index("name: athena-rows")
        sort_plan = text.index("python scripts/apply_plan.py")
        self.assertLess(sign_in, account)
        self.assertLess(account, apply)
        self.assertLess(apply, fetch)
        self.assertLess(fetch, artifact)
        self.assertLess(artifact, sort_plan)
        region_lines = [line for line in text.splitlines() if "aws-region:" in line]
        self.assertEqual(
            region_lines,
            ["          aws-region: ${{ vars.AWS_REGION || 'us-east-1' }}"],
        )
        apply_step = text[text.index("- name: Apply idempotent Athena SQL"):fetch]
        self.assertIn("continue-on-error: true", apply_step)
        self.assertIn("aws sts get-caller-identity --query Account --output text", apply_step)

    def test_failed_apply_warns_and_does_not_stop(self):
        cfg = {"aws_region": "us-east-1", "athena_workgroup": "cha-orange-county-ny"}
        planned = apply_athena_sql.plan(ROOT / "pipeline" / "sql")

        def denied(statement, loaded):
            raise RuntimeError("AccessDeniedException: not authorized to perform: glue:UpdateTable")

        import io
        from contextlib import redirect_stdout

        buf = io.StringIO()
        with redirect_stdout(buf):
            code = apply_athena_sql.run_plan(cfg, planned, apply=denied)
        text = buf.getvalue()
        self.assertEqual(code, 0)
        self.assertIn("::warning::", text)
        self.assertIn("glue:CreateTable", text)
        self.assertIn("glue:UpdateTable", text)
        self.assertIn("existing view", text)
        self.assertIn("Skipped 01_check_table.sql", text)

    def test_other_athena_errors_are_not_blamed_on_permissions(self):
        cfg = {"aws_region": "us-east-1", "athena_workgroup": "cha-orange-county-ny"}
        planned = apply_athena_sql.plan(ROOT / "pipeline" / "sql")

        def missing_column(statement, loaded):
            raise RuntimeError("Column 'standard_error' cannot be resolved")

        import io
        from contextlib import redirect_stdout

        buf = io.StringIO()
        with redirect_stdout(buf):
            code = apply_athena_sql.run_plan(cfg, planned, apply=missing_column)
        text = buf.getvalue()
        self.assertEqual(code, 0)
        self.assertIn("::warning::", text)
        self.assertIn("Column 'standard_error' cannot be resolved", text)
        self.assertIn("Load public sources", text)
        self.assertNotIn("glue:CreateTable", text)
        self.assertNotIn("glue:UpdateTable", text)


if __name__ == "__main__":
    unittest.main()
