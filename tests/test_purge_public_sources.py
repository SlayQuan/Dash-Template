"""Public-source purge. template, reference, and reference_sql are never deleted. No AWS calls."""

import io
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import purge_public_sources as purge  # noqa: E402


class DeleteSetTests(unittest.TestCase):
    def test_template_and_reference_can_never_be_in_the_delete_set(self):
        chosen = purge.datasets_to_delete()
        self.assertEqual(
            chosen,
            frozenset({"cdc-places", "county-health-rankings", "acs"}),
        )
        self.assertNotIn("template", chosen)
        self.assertNotIn("reference", chosen)
        self.assertNotIn("reference_sql", chosen)
        self.assertTrue(purge.PROTECTED_DATASETS.isdisjoint(chosen))
        for name in ("template", "reference", "reference_sql"):
            with self.assertRaises(purge.PurgeRefused):
                purge.object_prefix(name)
            with self.assertRaises(purge.PurgeRefused):
                purge.drop_partition_sql(name)
            with self.assertRaises(purge.PurgeRefused):
                purge.assert_key_allowed(
                    f"curated/indicators/client=orange-county-ny/dataset={name}/indicators.parquet"
                )
        original = purge.PUBLIC_DATASETS
        purge.PUBLIC_DATASETS = original | frozenset({"template", "reference", "reference_sql"})
        try:
            with self.assertRaises(purge.PurgeRefused):
                purge.datasets_to_delete()
        finally:
            purge.PUBLIC_DATASETS = original

    def test_excel_dataset_name_stays_protected(self):
        import load_to_athena

        self.assertIn(load_to_athena.EXCEL_DATASET, purge.PROTECTED_DATASETS)
        self.assertEqual(load_to_athena.EXCEL_DATASET, "template")
        self.assertIn("reference_sql", purge.PROTECTED_DATASETS)

    def test_other_datasets_are_refused(self):
        for name in ("", "csv-drop", "cdc-places-extra", "acs'", "template-backup"):
            with self.assertRaises(purge.PurgeRefused):
                purge.object_prefix(name)
            with self.assertRaises(purge.PurgeRefused):
                purge.drop_partition_sql(name)

    def test_partition_sql_drops_a_partition_and_never_a_table(self):
        for dataset in sorted(purge.datasets_to_delete()):
            sql = purge.drop_partition_sql(dataset)
            self.assertEqual(
                sql,
                "ALTER TABLE cha.indicators DROP IF EXISTS PARTITION "
                f"(client='orange-county-ny', dataset='{dataset}')",
            )
            self.assertNotIn("DROP TABLE", sql.upper())
            self.assertNotIn("template", sql)
            self.assertNotIn("reference", sql)


class KeyTests(unittest.TestCase):
    def test_non_allowed_keys_are_rejected(self):
        refused = [
            "curated/indicators/client=orange-county-ny/dataset=template/indicators.parquet",
            "curated/indicators/client=orange-county-ny/dataset=reference/indicators.parquet",
            "curated/indicators/client=orange-county-ny/dataset=reference_sql/indicators.parquet",
            "curated/indicators/client=erie-county-ny/dataset=cdc-places/indicators.parquet",
            "curated/indicators/client=orange-county-ny/dataset=cdc-places-extra/file.parquet",
            "curated/indicators/client=orange-county-ny/dataset=acs/../dataset=template/file.parquet",
            "curated/indicators/client=orange-county-ny/dataset=acs/../../client=erie-county-ny/dataset=acs/file.parquet",
            "other/prefix/dataset=acs/file.parquet",
            "curated/indicators/client=orange-county-ny-extra/dataset=acs/file.parquet",
            "",
            "/curated/indicators/client=orange-county-ny/dataset=acs/file.parquet",
        ]
        for key in refused:
            with self.assertRaises(purge.PurgeRefused, msg=key):
                purge.assert_key_allowed(key)
        for dataset in purge.datasets_to_delete():
            key = (
                "curated/indicators/client=orange-county-ny/"
                f"dataset={dataset}/indicators.parquet"
            )
            self.assertEqual(purge.assert_key_allowed(key), key)

    def test_a_batch_with_one_protected_key_is_not_deleted(self):
        class ExplodingS3:
            def delete_objects(self, **kwargs):
                raise AssertionError("delete_objects was called")

        keys = [
            "curated/indicators/client=orange-county-ny/dataset=acs/indicators.parquet",
            "curated/indicators/client=orange-county-ny/dataset=reference/indicators.parquet",
        ]
        with self.assertRaises(purge.PurgeRefused):
            purge.delete_keys(ExplodingS3(), purge.BUCKET, keys)

    def test_list_refuses_a_protected_prefix_before_listing(self):
        class ExplodingS3:
            def get_paginator(self, name):
                raise AssertionError(name)

        for dataset in ("template", "reference", "reference_sql"):
            prefix = f"curated/indicators/client=orange-county-ny/dataset={dataset}/"
            with self.assertRaises(purge.PurgeRefused):
                purge.list_prefix(ExplodingS3(), purge.BUCKET, prefix)

    def test_a_listed_key_outside_the_prefix_aborts_before_delete(self):
        bad = (
            "curated/indicators/client=orange-county-ny/"
            "dataset=acs/../dataset=template/indicators.parquet"
        )

        class Listing:
            def get_paginator(self, name):
                class Pages:
                    def paginate(self, Bucket, Prefix):
                        yield {"Contents": [{"Key": bad}]}

                return Pages()

            def delete_objects(self, **kwargs):
                raise AssertionError("delete_objects was called")

        prefix = purge.object_prefix("acs")
        with self.assertRaises(purge.PurgeRefused):
            purge.list_prefix(Listing(), purge.BUCKET, prefix)


class CountTests(unittest.TestCase):
    def test_a_drop_in_a_kept_dataset_is_a_failure_and_a_public_drop_is_not(self):
        before = {
            ("orange-county-ny", "reference"): 652,
            ("orange-county-ny", "reference_sql"): 612,
            ("orange-county-ny", "template"): 10,
            ("orange-county-ny", "cdc-places"): 100,
            ("orange-county-ny", "acs"): 40,
            ("erie-county-ny", "acs"): 5,
        }
        after_ok = {
            ("orange-county-ny", "reference"): 652,
            ("orange-county-ny", "reference_sql"): 612,
            ("orange-county-ny", "template"): 10,
            ("orange-county-ny", "cdc-places"): 0,
            ("erie-county-ny", "acs"): 5,
        }
        self.assertEqual(purge.kept_count_losses(before, after_ok), [])
        shrunk = dict(after_ok)
        shrunk[("orange-county-ny", "reference")] = 651
        self.assertEqual(
            purge.kept_count_losses(before, shrunk),
            [("orange-county-ny", "reference", 652, 651)],
        )
        sql_shrunk = dict(after_ok)
        sql_shrunk[("orange-county-ny", "reference_sql")] = 0
        self.assertEqual(
            purge.kept_count_losses(before, sql_shrunk),
            [("orange-county-ny", "reference_sql", 612, 0)],
        )
        other = dict(after_ok)
        other[("erie-county-ny", "acs")] = 4
        self.assertEqual(
            purge.kept_count_losses(before, other),
            [("erie-county-ny", "acs", 5, 4)],
        )
        vanished = dict(after_ok)
        del vanished[("orange-county-ny", "template")]
        self.assertIn(
            ("orange-county-ny", "template", 10, 0),
            purge.kept_count_losses(before, vanished),
        )

    def test_missing_keep_datasets_count_as_zero_and_a_change_is_reported(self):
        before = {("orange-county-ny", "reference_sql"): 612}
        self.assertEqual(
            purge.keep_count_changes(before, {("orange-county-ny", "reference_sql"): 612}),
            [],
        )
        self.assertEqual(
            purge.keep_count_changes(before, {("orange-county-ny", "reference_sql"): 613}),
            [("orange-county-ny", "reference_sql", 612, 613)],
        )
        self.assertEqual(
            purge.keep_count_changes(before, {}),
            [("orange-county-ny", "reference_sql", 612, 0)],
        )
        self.assertEqual(
            purge.keep_count_changes(
                before,
                {
                    ("orange-county-ny", "reference_sql"): 612,
                    ("orange-county-ny", "template"): 1,
                },
            ),
            [("orange-county-ny", "template", 0, 1)],
        )
        purge._require_some_keep_rows(before)
        with self.assertRaises(purge.PurgeRefused):
            purge._require_some_keep_rows({})
        with self.assertRaises(purge.PurgeRefused):
            purge._require_some_keep_rows({
                ("orange-county-ny", "template"): 0,
                ("orange-county-ny", "reference"): 0,
                ("orange-county-ny", "reference_sql"): 0,
            })

    def test_count_sql_is_the_grouped_count(self):
        self.assertEqual(
            purge.COUNT_SQL,
            "SELECT client, dataset, COUNT(*) FROM cha.indicators GROUP BY 1,2",
        )
        parsed = purge.parse_counts([("orange-county-ny", "reference", "652")])
        self.assertEqual(parsed[("orange-county-ny", "reference")], 652)


class RunTests(unittest.TestCase):
    def _cfg(self, **overrides):
        cfg = {
            "client_id": purge.CLIENT_ID,
            "bucket": purge.BUCKET,
            "aws_region": purge.EXPECTED_REGION,
            "athena_workgroup": purge.EXPECTED_WORKGROUP,
        }
        cfg.update(overrides)
        return cfg

    def _counts(self):
        return {
            ("orange-county-ny", "reference"): 652,
            ("orange-county-ny", "reference_sql"): 612,
            ("orange-county-ny", "template"): 4,
            ("orange-county-ny", "cdc-places"): 20,
            ("orange-county-ny", "county-health-rankings"): 8,
            ("orange-county-ny", "acs"): 6,
        }

    def test_dry_run_lists_and_does_not_delete(self):
        class S3:
            def __init__(self):
                self.deleted = []

            def get_paginator(self, name):
                outer = self

                class Pages:
                    def paginate(self, Bucket, Prefix):
                        dataset = Prefix.split("dataset=", 1)[1].strip("/")
                        yield {
                            "Contents": [{
                                "Key": Prefix + "indicators.parquet",
                            }],
                        }
                        outer.seen = dataset

                return Pages()

            def delete_objects(self, **kwargs):
                self.deleted.append(kwargs)
                raise AssertionError("delete_objects was called")

        s3 = S3()
        calls = []

        def apply(statement, cfg):
            calls.append(statement)
            raise AssertionError("Athena was called")

        code = purge.run(False, self._cfg(), purge.EXPECTED_ACCOUNT, s3, self._counts, apply)
        self.assertEqual(code, 0)
        self.assertEqual(s3.deleted, [])
        self.assertEqual(calls, [])

    def test_execute_proceeds_when_template_and_reference_are_absent(self):
        class S3:
            def __init__(self):
                self.deleted = []

            def get_paginator(self, name):
                class Pages:
                    def paginate(self, Bucket, Prefix):
                        if "dataset=acs/" in Prefix:
                            yield {"Contents": []}
                        else:
                            yield {"Contents": [{"Key": Prefix + "indicators.parquet"}]}

                return Pages()

            def delete_objects(self, Bucket, Delete):
                keys = [item["Key"] for item in Delete["Objects"]]
                self.deleted.extend(keys)
                return {"Deleted": [{"Key": key} for key in keys]}

        before = {
            ("orange-county-ny", "reference_sql"): 612,
            ("orange-county-ny", "cdc-places"): 80,
            ("orange-county-ny", "county-health-rankings"): 168,
        }
        after = {("orange-county-ny", "reference_sql"): 612}
        seen = {"n": 0}

        def read_counts():
            seen["n"] += 1
            return before if seen["n"] == 1 else after

        s3 = S3()
        buf = io.StringIO()
        err = io.StringIO()
        with redirect_stdout(buf), redirect_stderr(err):
            code = purge.run(
                True,
                self._cfg(),
                purge.EXPECTED_ACCOUNT,
                s3,
                read_counts,
                lambda statement, cfg: {"QueryExecutionId": "q"},
            )
        log = buf.getvalue()
        self.assertEqual(code, 0, err.getvalue())
        self.assertEqual(err.getvalue(), "")
        self.assertEqual(len(s3.deleted), 2)
        for key in s3.deleted:
            purge.assert_key_allowed(key)
            self.assertNotIn("dataset=template", key)
            self.assertNotIn("dataset=reference", key)
        self.assertIn("  reference_sql: 612", log)
        self.assertIn("  template: absent", log)
        self.assertIn("  reference: absent", log)
        self.assertIn("Note: template is absent", log)
        self.assertIn("Note: reference is absent", log)
        self.assertNotIn("Refusing to delete", log)

    def test_execute_refuses_when_every_keep_dataset_is_absent(self):
        class S3:
            def __init__(self):
                self.deleted = []

            def get_paginator(self, name):
                class Pages:
                    def paginate(self, Bucket, Prefix):
                        yield {"Contents": []}

                return Pages()

            def delete_objects(self, **kwargs):
                self.deleted.append(kwargs)
                raise AssertionError("delete_objects was called")

        def apply(statement, cfg):
            raise AssertionError("Athena was called")

        s3 = S3()
        before = {
            ("orange-county-ny", "cdc-places"): 80,
            ("orange-county-ny", "county-health-rankings"): 168,
        }
        buf = io.StringIO()
        with redirect_stdout(buf):
            with self.assertRaises(purge.PurgeRefused) as caught:
                purge.run(True, self._cfg(), purge.EXPECTED_ACCOUNT, s3, lambda: before, apply)
        log = buf.getvalue()
        self.assertEqual(s3.deleted, [])
        message = str(caught.exception)
        self.assertIn("template", message)
        self.assertIn("reference", message)
        self.assertIn("reference_sql", message)
        self.assertIn("greater than 0", message)
        for name in ("template", "reference", "reference_sql"):
            self.assertIn(f"  {name}: absent", log)
            self.assertIn(f"Note: {name} is absent", log)

    def test_execute_fails_when_a_keep_count_changes(self):
        class S3:
            def get_paginator(self, name):
                class Pages:
                    def paginate(self, Bucket, Prefix):
                        yield {"Contents": []}

                return Pages()

            def delete_objects(self, **kwargs):
                raise AssertionError("delete_objects was called")

        before = {
            ("orange-county-ny", "reference_sql"): 612,
            ("orange-county-ny", "cdc-places"): 80,
        }
        after = {("orange-county-ny", "reference_sql"): 613}
        seen = {"n": 0}

        def read_counts():
            seen["n"] += 1
            return before if seen["n"] == 1 else after

        err = io.StringIO()
        with redirect_stdout(io.StringIO()), redirect_stderr(err):
            code = purge.run(
                True,
                self._cfg(),
                purge.EXPECTED_ACCOUNT,
                S3(),
                read_counts,
                lambda statement, cfg: {"QueryExecutionId": "q"},
            )
        self.assertEqual(code, 1)
        self.assertIn("dataset=reference_sql", err.getvalue())
        self.assertIn("612 -> 613", err.getvalue())

    def test_execute_deletes_only_allowed_keys_and_warns_on_denied_partition(self):
        class S3:
            def __init__(self):
                self.deleted = []

            def get_paginator(self, name):
                class Pages:
                    def paginate(self, Bucket, Prefix):
                        yield {"Contents": [{"Key": Prefix + "indicators.parquet"}]}

                return Pages()

            def delete_objects(self, Bucket, Delete):
                keys = [item["Key"] for item in Delete["Objects"]]
                self.deleted.extend(keys)
                return {"Deleted": [{"Key": key} for key in keys]}

        s3 = S3()
        applied = []
        after = self._counts()
        after[("orange-county-ny", "cdc-places")] = 0
        after[("orange-county-ny", "county-health-rankings")] = 0
        after[("orange-county-ny", "acs")] = 0
        seen = {"n": 0}

        def read_counts():
            seen["n"] += 1
            return self._counts() if seen["n"] == 1 else after

        def apply(statement, cfg):
            applied.append(statement)
            if statement.upper().startswith("ALTER TABLE"):
                raise RuntimeError("AccessDeniedException: glue:DeletePartition")
            return {"QueryExecutionId": "q-view"}

        buf = io.StringIO()
        err = io.StringIO()
        with redirect_stdout(buf), redirect_stderr(err):
            code = purge.run(
                True,
                self._cfg(),
                purge.EXPECTED_ACCOUNT,
                s3,
                read_counts,
                apply,
            )
        self.assertEqual(code, 0, err.getvalue())
        self.assertEqual(len(s3.deleted), 3)
        for key in s3.deleted:
            purge.assert_key_allowed(key)
            self.assertNotIn("dataset=template", key)
            self.assertNotIn("dataset=reference", key)
        drops = [sql for sql in applied if sql.upper().startswith("ALTER TABLE")]
        self.assertEqual(len(drops), 3)
        for sql in drops:
            self.assertIn("DROP IF EXISTS PARTITION", sql)
            self.assertNotIn("DROP TABLE", sql.upper())
        self.assertTrue(any(sql.upper().startswith("CREATE OR REPLACE VIEW") for sql in applied))
        self.assertIn("::warning::", buf.getvalue())
        self.assertIn("glue:DeletePartition", buf.getvalue())
        self.assertEqual(err.getvalue(), "")

    def test_execute_fails_when_reference_count_drops(self):
        class S3:
            def __init__(self):
                self.deleted = []

            def get_paginator(self, name):
                class Pages:
                    def paginate(self, Bucket, Prefix):
                        yield {"Contents": []}

                return Pages()

            def delete_objects(self, **kwargs):
                raise AssertionError("delete_objects was called")

        after = self._counts()
        after[("orange-county-ny", "reference")] = 651
        seen = {"n": 0}

        def read_counts():
            seen["n"] += 1
            return self._counts() if seen["n"] == 1 else after

        err = io.StringIO()
        with redirect_stdout(io.StringIO()), redirect_stderr(err):
            code = purge.run(
                True,
                self._cfg(),
                purge.EXPECTED_ACCOUNT,
                S3(),
                read_counts,
                lambda statement, cfg: {"QueryExecutionId": "q"},
            )
        self.assertEqual(code, 1)
        self.assertIn("dataset=reference", err.getvalue())
        self.assertIn("652 -> 651", err.getvalue())

    def test_wrong_account_or_client_is_refused_before_listing(self):
        class S3:
            def get_paginator(self, name):
                raise AssertionError(name)

        with self.assertRaises(purge.PurgeRefused):
            purge.run(False, self._cfg(), "000000000000", S3(), self._counts, lambda *_a: None)
        with self.assertRaises(purge.PurgeRefused):
            purge.run(
                False,
                self._cfg(client_id="erie-county-ny"),
                purge.EXPECTED_ACCOUNT,
                S3(),
                self._counts,
                lambda *_a: None,
            )

    def test_access_denied_matches_athena_permission_errors_only(self):
        self.assertTrue(purge.is_access_denied(RuntimeError("AccessDeniedException: glue:DeletePartition")))
        self.assertTrue(purge.is_access_denied(RuntimeError(
            "Insufficient permissions to execute the query. "
            "is not authorized to perform: glue:DeletePartition"
        )))
        self.assertFalse(purge.is_access_denied(RuntimeError("mismatched input ')'")))


class WorkflowTests(unittest.TestCase):
    def test_purge_workflow_is_manual_dry_run_and_uses_the_loader_role(self):
        purge_text = (ROOT / ".github" / "workflows" / "purge-public-sources.yml").read_text(encoding="utf-8")
        loader = (ROOT / ".github" / "workflows" / "load-public-sources.yml").read_text(encoding="utf-8")
        self.assertIn("workflow_dispatch:", purge_text)
        self.assertNotIn("schedule:", purge_text)
        self.assertNotIn("cron:", purge_text)
        self.assertNotIn("pull_request:", purge_text)
        self.assertNotIn("\n  push:", purge_text)
        self.assertNotIn("schedule:", loader)
        self.assertNotIn("cron:", loader)
        self.assertIn("workflow_dispatch:", loader)
        for snippet in (
            "id-token: write",
            "contents: read",
            "name: github-pages",
            "aws-actions/configure-aws-credentials@v6",
            "role-to-assume: ${{ vars.AWS_ROLE_ARN }}",
            "aws-region: ${{ vars.AWS_REGION || 'us-east-1' }}",
        ):
            self.assertIn(snippet, purge_text)
            self.assertIn(snippet, loader)
        block = purge_text[purge_text.index("dry_run:"):purge_text.index("permissions:")]
        self.assertIn("type: boolean", block)
        self.assertIn("default: true", block)
        self.assertIn('[ "${DRY_RUN}" = "false" ]', purge_text)
        self.assertLess(purge_text.index('= "false"'), purge_text.index("--execute"))
        self.assertIn("python scripts/purge_public_sources.py\n", purge_text)

    def test_public_view_plan_is_the_idempotent_published_view(self):
        path, parsed = purge.public_view_plan()
        self.assertEqual(path.name, "02_create_indicators_public_view.sql")
        self.assertEqual(len(parsed), 1)
        self.assertTrue(parsed[0].upper().startswith("CREATE OR REPLACE VIEW"))
        self.assertIn("WHERE dataset IN ('template','reference','reference_sql')", parsed[0])
        self.assertLess(parsed[0].index("WHERE dataset IN ("), parsed[0].index("WHERE rn = 1"))
        self.assertNotIn("cdc-places", parsed[0].lower())
        self.assertNotIn("DROP TABLE", parsed[0].upper())


if __name__ == "__main__":
    unittest.main()
