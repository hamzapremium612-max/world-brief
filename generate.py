"""Step 2 of the daily brief: group headlines and write sections with Gemini.

Everything deterministic (fetching, 24h freshness filtering, untrusted-output
validation, HTML rendering) stays in fetch.py and render.py. This file handles
only the judgment steps:

  1. Group numbered headlines into 4 to 7 themes (Pakistan-relevant first).
  2. Write a grounded summary and an optional historical Precedent per theme.

Usage:  python generate.py items.json themes.json
"""
import json
import logging
import os
import sys
import time

from google import genai
from google.genai import types

logging.basicConfig(level=logging.INFO, format="%(asctime)s  %(levelname)s  %(message)s")

DEFAULT_MODELS = [
    "gemini-3.8-flash",
    "gemini-3.6-flash",
    "gemini-3-flash-preview",
    "gemini-2.5-flash",
]
NL = "\n"

GROUPING_RULES = """You are organising a daily world-affairs brief for one reader:
a Pakistani International Relations student who wants to understand what is
happening and why it matters, with particular interest in Pakistan, South Asia,
and the wider forces behind events.

Group the numbered headlines into 4 to 7 themes. A theme is a story or a force,
not a continent - "Ukraine and European security" beats "Europe".

RULES:
- Use ONLY the numbers given. Never invent a number.
- Every number must appear in exactly one theme.
- Put genuinely trivial items (sport, celebrity, local crime, lifestyle) in a
  final theme called "Also today", rather than forcing them somewhere.
- Order the themes by what matters most to this reader, Pakistan-relevant first
  where the story warrants it - not by how many items each theme has.
- Keep theme names crisp, specific, and literal.

Reply ONLY as valid JSON:
{"themes": [{"name": "...", "why_it_matters": "one clear sentence", "items": [0, 3]}]}"""

WRITER_RULES = """You write one section of a daily world-affairs brief for a
Pakistani International Relations student. He wants to understand what happened
and why it matters - not every detail, and never filler.

Return TWO separate JSON fields:

1. "summary" - 3 to 5 sentences, built ONLY from the headlines and feed
   summaries given to you. State what happened and what follows from it.
   Never add a fact, number, or name that is not in the items.
   Plain, direct sentences. No hype, no "in a significant development".
   Do NOT use em dashes.

2. "pattern" - a historical or structural echo, IF a genuinely strong one exists.
   Name the specific period or event you mean, and say in one or two sentences
   how it rhymes with today.

   STRICT RULES FOR "pattern":
   - This is your own knowledge. It has NO source and the reader is told so.
   - Test: would this parallel survive repeating to an International Relations
     professor without embarrassment? If not, return null.
   - Do NOT invent precise dates, figures, or quotations. If unsure of a number,
     leave it out and describe the structural parallel instead.
   - Most days, at least half of themes have NO genuine precedent worth naming.
     Return null when there is no strong echo. Never force a comparison.
   - If the theme is "Also today", ALWAYS return null.

Reply ONLY as valid JSON:
{"summary": "...", "pattern": "..." or null}"""


def model_candidates():
    preferred = (os.getenv("GEMINI_MODEL") or "").strip()
    candidates = []
    if preferred:
        candidates.append(preferred)
    for m in DEFAULT_MODELS:
        if m not in candidates:
            candidates.append(m)
    return candidates


def is_model_not_found(error):
    text = str(error).lower()
    return "404" in text or "not_found" in text or "not found" in text or "is not supported" in text


def is_permanent_error(error):
    text = str(error).lower()
    if "api_key_invalid" in text or "api key not valid" in text or "401" in text or "403" in text:
        return True
    if "limit: 0" in text or "billing" in text:
        return True
    return False


def strip_code_fences(text):
    cleaned = (text or "").strip()
    if cleaned.startswith("```"):
        lines = cleaned.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        cleaned = NL.join(lines).strip()
    return cleaned


def call_gemini_json(client, models, system_prompt, user_prompt, temperature):
    """Call Gemini expecting JSON. Falls back across models only on 404."""
    last_error = None

    for model in models:
        for attempt in range(1, 4):
            try:
                response = client.models.generate_content(
                    model=model,
                    contents=user_prompt,
                    config=types.GenerateContentConfig(
                        system_instruction=system_prompt,
                        temperature=temperature,
                        response_mime_type="application/json",
                    ),
                )
                raw = strip_code_fences(response.text)
                if not raw:
                    raise ValueError("Gemini returned an empty response body")
                parsed = json.loads(raw)
                return parsed, model
            except json.JSONDecodeError as error:
                last_error = error
                logging.warning("Model %s attempt %d returned invalid JSON: %s", model, attempt, error)
                time.sleep(attempt * 5)
            except Exception as error:
                last_error = error
                if is_model_not_found(error):
                    logging.warning("Model %s unavailable (%s). Trying next candidate.", model, error)
                    break
                if is_permanent_error(error):
                    logging.error("Permanent Gemini API error on %s: %s", model, error)
                    raise
                logging.warning("Model %s attempt %d failed: %s: %s", model, attempt, type(error).__name__, error)
                time.sleep(attempt * 10)

    raise RuntimeError("All Gemini attempts failed. Last error: " + str(last_error))


def group_items(client, models, items):
    lines = []
    for i, item in enumerate(items):
        lines.append(f"{i}. [{item['source']}] {item['title']}")
    user_prompt = NL.join(lines)

    data, used_model = call_gemini_json(
        client, models, GROUPING_RULES, user_prompt, temperature=0.0
    )
    if isinstance(data, list):
        themes = data
    elif isinstance(data, dict):
        themes = data.get("themes")
    else:
        themes = None

    if not isinstance(themes, list) or not themes:
        raise ValueError("Grouping output missing non-empty 'themes' list: " + repr(data)[:300])

    return themes, used_model


def write_section(client, active_model, theme, items):
    lines = []
    for n in theme.get("items", []):
        if isinstance(n, int) and 0 <= n < len(items):
            item = items[n]
            lines.append(f"- [{item['source']}] {item['title']}")
            summary = (item.get("summary") or "").strip()
            if summary:
                lines.append("  " + summary[:260])

    if not lines:
        return {"summary": "", "pattern": None}

    user_prompt = "THEME: " + str(theme.get("name", "Untitled")) + NL + NL + "ITEMS:" + NL + NL.join(lines)
    data, _ = call_gemini_json(
        client, [active_model], WRITER_RULES, user_prompt, temperature=0.35
    )

    summary = str(data.get("summary") or "").strip()
    pattern = data.get("pattern")
    if isinstance(pattern, str):
        pattern = pattern.strip() or None
    else:
        pattern = None

    if str(theme.get("name", "")).strip().lower() == "also today":
        pattern = None

    return {"summary": summary, "pattern": pattern}


def main():
    if len(sys.argv) < 3:
        print("Usage: python generate.py items.json themes.json")
        sys.exit(1)

    items_path, out_path = sys.argv[1], sys.argv[2]
    api_key = (os.getenv("GEMINI_API_KEY") or "").strip()
    if not api_key:
        print("ERROR: GEMINI_API_KEY environment variable is missing.")
        sys.exit(1)

    with open(items_path, encoding="utf-8") as f:
        payload = json.load(f)

    items = payload.get("items", [])
    if not items:
        print("ERROR: items.json contains zero items. Refusing to call Gemini.")
        sys.exit(2)

    client = genai.Client(api_key=api_key)
    models = model_candidates()

    logging.info("Grouping %d items (candidates: %s)...", len(items), ", ".join(models))
    themes, active_model = group_items(client, models, items)
    logging.info("Grouped into %d themes using model %s.", len(themes), active_model)

    for idx, theme in enumerate(themes, start=1):
        name = str(theme.get("name", "Untitled"))
        written = write_section(client, active_model, theme, items)
        theme["summary"] = written["summary"]
        theme["pattern"] = written["pattern"]
        flag = "with precedent" if written["pattern"] else "no precedent"
        logging.info("  [%d/%d] %s (%s)", idx, len(themes), name[:50], flag)
        if idx < len(themes):
            time.sleep(2)

    result = {
        "model": active_model,
        "themes": themes,
    }
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(result, f, indent=2, ensure_ascii=False)

    print(f"wrote {out_path} ({len(themes)} themes via {active_model})")


if __name__ == "__main__":
    main()
