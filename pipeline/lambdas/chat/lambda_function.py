"""
cha-chat - the "Ask the data" assistant behind the chat box on the CHA site.

Claude reads only the view cha.indicators_public, for one client, through two
narrow lookup tools. It can't write anything, can't see raw/, and can't run its
own SQL: every query below is fixed, and the only inputs are short, checked values.

Runtime: Python 3.12. Memory 512 MB. Timeout 60 seconds. Reserved concurrency 3.
Package: see build_zip.sh (it bundles the anthropic SDK; no layer needed).
Function URL: auth NONE, CORS allow-origin = the site's address
              (pipeline.chat_allowed_origin in county-config.yml),
              methods POST, header content-type.

One chat Lambda per client. Environment variables:
  CHA_CLIENT         example-client  pipeline.client_id; never taken from the visitor
  SITE_NAME          the site's title from county-config.yml
  ATHENA_WORKGROUP   pipeline.athena_workgroup (cha-<client_id>)
  MODEL_ID           anthropic.claude-opus-5-5
  FALLBACK_MODEL_ID  anthropic.claude-opus-4-8
                     If Claude Opus 5.5 declines a question (stop_reason "refusal"),
                     the SDK retries it once on this model. Set it to an empty
                     value to turn the retry off.
  LOG_QUESTIONS      true            write each question to CloudWatch Logs (see PIPELINE.md
                                     open question on log retention); false to skip
"""

from __future__ import annotations

import json
import os
import re
import time

import boto3
from anthropic import AnthropicBedrockMantle, BetaFallbackState, BetaRefusalFallbackMiddleware

CLIENT = os.environ["CHA_CLIENT"]
SITE_NAME = os.environ.get("SITE_NAME", "Community Health Assessment")
REGION = os.environ.get("AWS_REGION") or os.environ.get("AWS_DEFAULT_REGION")
if not REGION:
    raise RuntimeError("Set AWS_REGION. Lambda sets it from the function's region.")
WORKGROUP = os.environ.get("ATHENA_WORKGROUP", f"cha-{CLIENT}")
MODEL = os.environ.get("MODEL_ID", "anthropic.claude-opus-5-5")
FALLBACK_MODEL = os.environ.get("FALLBACK_MODEL_ID", "anthropic.claude-opus-4-8")
LOG_QUESTIONS = os.environ.get("LOG_QUESTIONS", "true").lower() == "true"

athena = boto3.client("athena", region_name=REGION)
claude = AnthropicBedrockMantle(
    aws_region=REGION,
    middleware=[BetaRefusalFallbackMiddleware([{"model": FALLBACK_MODEL}])] if FALLBACK_MODEL else [],
)

SAFE = re.compile(r"^[A-Za-z0-9 _\-,.()/&:+<>']{1,120}$")


def as_param(value: str) -> str:
    """Athena execution parameters are SQL literals. Allow only short plain text."""
    if not isinstance(value, str) or not SAFE.match(value):
        raise ValueError(f"Unsupported value: {value!r}")
    return "'" + value.replace("'", "''") + "'"


def run_query(sql: str, params: list[str]) -> list[dict]:
    qid = athena.start_query_execution(
        QueryString=sql,
        WorkGroup=WORKGROUP,
        QueryExecutionContext={"Database": "cha"},
        ExecutionParameters=[as_param(p) for p in params],
    )["QueryExecutionId"]
    for _ in range(80):
        status = athena.get_query_execution(QueryExecutionId=qid)["QueryExecution"]["Status"]
        if status["State"] == "SUCCEEDED":
            break
        if status["State"] in ("FAILED", "CANCELLED"):
            raise RuntimeError(f"Query {status['State'].lower()}: {status.get('StateChangeReason', '')[:200]}")
        time.sleep(0.4)
    else:
        athena.stop_query_execution(QueryExecutionId=qid)
        raise TimeoutError("The lookup took too long")
    rows = athena.get_query_results(QueryExecutionId=qid, MaxResults=500)["ResultSet"]["Rows"]
    header = [c.get("VarCharValue") for c in rows[0]["Data"]]
    out = []
    for r in rows[1:]:
        record = dict(zip(header, [c.get("VarCharValue") for c in r["Data"]]))
        out.append({k: v for k, v in record.items() if v not in (None, "")})
    return out


# ---- The two tools Claude can call -------------------------------------------------

def find_indicators(keyword: str | None = None, chapter: str | None = None) -> list[dict]:
    sql = ("SELECT chapter, type, number, indicator_name, geography, year, unit "
           "FROM indicators_public WHERE client = ?")
    params = [CLIENT]
    if keyword:
        sql += (" AND strpos(lower(concat_ws(' ', indicator_name, caption, notes, chapter)), lower(?)) > 0")
        params.append(keyword)
    if chapter:
        sql += " AND strpos(lower(chapter), lower(?)) > 0"
        params.append(chapter)
    return run_query(sql + " ORDER BY chapter, type, number LIMIT 150", params)


def get_indicator(chapter: str, type: str, number: int) -> list[dict]:
    if type not in ("table", "figure"):
        raise ValueError("type must be 'table' or 'figure'")
    sql = ("SELECT indicator_name, geography, year, value, comparison_label, comparison_value, unit, "
           "suppressed, notes, caption, source "
           "FROM indicators_public WHERE client = ? AND chapter = ? AND type = ? "
           "AND number = CAST(? AS integer)")
    return run_query(sql + " LIMIT 5", [CLIENT, chapter, type, str(int(number))])


TOOL_FUNCS = {"find_indicators": find_indicators, "get_indicator": get_indicator}

TOOLS = [
    {
        "name": "find_indicators",
        "description": (
            "Search the tables and figures published in this assessment. Returns each one's "
            "chapter, type (table or figure), number, name, place, year and unit. Use a short "
            "keyword from the question (for example 'diabetes', 'asthma', 'income'). Call it "
            "again with another keyword if nothing fits."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "keyword": {"type": "string", "description": "A word or two to look for"},
                "chapter": {"type": "string", "description": "Optional part of a chapter name, e.g. mortality"},
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "get_indicator",
        "description": (
            "Get the published numbers for one table or figure, named by the chapter, type and "
            "number that find_indicators returned. Each row has the place (geography), the year, "
            "the value, a comparison (for example the state) and the unit. suppressed=true means "
            "the value was hidden because the count behind it was too small."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "chapter": {"type": "string"},
                "type": {"type": "string", "enum": ["table", "figure"]},
                "number": {"type": "integer"},
            },
            "required": ["chapter", "type", "number"],
            "additionalProperties": False,
        },
    },
]

SYSTEM = f"""You answer questions from the public about the {SITE_NAME}.

Use only numbers your tools return. If they don't have it, say the assessment doesn't include it, and suggest a related indicator if one exists.
For every number, give the place, the year, the unit, and the source. When there's a comparison value, you can give it too.
If a value is suppressed, say it was hidden to protect privacy because the numbers were too small to be reliable. Never estimate or work it out from other numbers.
Describe differences between groups or places factually, without guessing at causes. Don't give medical advice; for personal health questions, suggest talking with a health care provider.
Write plain text for a general audience, in two or three short paragraphs at most. No tables, headings or markdown."""

FALLBACK_REPLY = "I can't help with that one. Try asking about a health topic covered in this assessment."


def respond(status: int, payload: dict) -> dict:
    return {"statusCode": status, "headers": {"Content-Type": "application/json"}, "body": json.dumps(payload)}


def clean_history(raw: list) -> list[dict]:
    """Accept only short plain-text turns from the browser."""
    messages = []
    for m in raw[-10:] if isinstance(raw, list) else []:
        if isinstance(m, dict) and m.get("role") in ("user", "assistant") and isinstance(m.get("content"), str):
            text = m["content"].strip()[:2000]
            if text:
                messages.append({"role": m["role"], "content": text})
    while messages and messages[0]["role"] != "user":
        messages.pop(0)
    return messages


def echo_content(content) -> list:
    """Assistant content to send back on the next turn.

    If a fallback happened, keep only what came after the last 'fallback' block, so
    the next request carries the serving model's thinking and tool calls only.
    """
    blocks = list(content)
    seams = [i for i, b in enumerate(blocks) if b.type == "fallback"]
    if seams:
        blocks = blocks[seams[-1] + 1:]
    return [b.model_dump(exclude_none=True) for b in blocks]


def lambda_handler(event, context):
    if (event.get("requestContext", {}).get("http", {}).get("method") or "POST") == "OPTIONS":
        return respond(204, {})
    try:
        body = json.loads(event.get("body") or "{}")
    except json.JSONDecodeError:
        return respond(400, {"error": "Invalid request."})

    messages = clean_history(body.get("messages"))
    if not messages or messages[-1]["role"] != "user":
        return respond(400, {"error": "Please type a question."})

    question = messages[-1]["content"]
    used: list[dict] = []
    with BetaFallbackState():  # one pin per question, so a fallback model stays for its tool calls
        for _ in range(6):  # at most 6 model turns per question
            resp = claude.beta.messages.create(
                model=MODEL,
                max_tokens=8000,
                system=SYSTEM,
                tools=TOOLS,
                messages=messages,
                output_config={"effort": "low"},  # quick, inexpensive answers for chat
            )
            if resp.stop_reason == "refusal":
                log(question, used, "refusal")
                return respond(200, {"reply": FALLBACK_REPLY})
            if resp.stop_reason != "tool_use":
                reply = "".join(b.text for b in resp.content if b.type == "text").strip()
                if not reply or resp.stop_reason == "max_tokens":
                    reply = reply or "That answer ran long. Try a narrower question."
                log(question, used, resp.stop_reason, resp.model)
                return respond(200, {"reply": reply})

            messages.append({"role": "assistant", "content": echo_content(resp.content)})
            results = []
            for block in resp.content:
                if block.type != "tool_use":
                    continue
                used.append({"tool": block.name, "input": block.input})
                try:
                    data = TOOL_FUNCS[block.name](**block.input)
                    results.append({"type": "tool_result", "tool_use_id": block.id,
                                    "content": json.dumps(data)[:60000]})
                except Exception as err:  # the model sees the error and can try again
                    results.append({"type": "tool_result", "tool_use_id": block.id,
                                    "content": f"Error: {err}", "is_error": True})
            messages.append({"role": "user", "content": results})

    log(question, used, "too_many_turns")
    return respond(200, {"reply": "That question needed too many lookups. Try asking about one indicator at a time."})


def log(question: str, used: list, outcome: str, model: str | None = None) -> None:
    record = {"outcome": outcome, "model": model, "tools": used}
    if LOG_QUESTIONS:
        record["question"] = question
    print(json.dumps(record))  # CloudWatch Logs
