"""
pipeline_config.py — reads the `pipeline:` block of county-config.yml.

Environment variables override the file (that's how GitHub Actions can set them):
  CHA_CLIENT, CHA_BUCKET, AWS_REGION, ATHENA_WORKGROUP
"""

import os
import re
import sys
from pathlib import Path

import yaml  # pip install pyyaml

ROOT = Path(__file__).resolve().parent.parent
CONFIG = ROOT / "county-config.yml"

ENV_OVERRIDES = {
    "CHA_CLIENT": "client_id",
    "CHA_BUCKET": "bucket",
    "AWS_REGION": "aws_region",
    "ATHENA_WORKGROUP": "athena_workgroup",
}


def load(path=CONFIG):
    data = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    cfg = {}
    cfg.update(data.get("pipeline") or {})
    for env, key in ENV_OVERRIDES.items():
        if os.environ.get(env):
            cfg[key] = os.environ[env]
    if not str(cfg.get("aws_region") or "").strip():
        sys.exit("Set pipeline.aws_region in county-config.yml, or set the AWS_REGION environment variable.")
    client = str(cfg.get("client_id") or "")
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{1,39}", client):
        sys.exit("pipeline.client_id in county-config.yml must be lowercase letters, numbers "
                 "and dashes, for example 'example-client'.")
    cfg.setdefault("athena_workgroup", f"cha-{client}")
    cfg["site_title"] = data.get("title", "Community Health Assessment")
    return cfg


def needs_real_value(cfg, key):
    value = str(cfg.get(key) or "")
    if not value or "YOUR-" in value:
        sys.exit(f"Set pipeline.{key} in county-config.yml (it's still a placeholder).")
    return value
