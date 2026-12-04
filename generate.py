"""Step 2 of the daily brief: group headlines and write sections with Gemini.

Everything deterministic (fetching, 24h freshness filtering, untrusted-output
validation, HTML rendering) stays in fetch.py and render.py. This file handles
only the judgment step in a SINGLE structured Gemini call:

  - Group all numbered headlines into 4 to 7 themes (Pakistan-relevant first).
  - Write a grounded 3 to 5 sentence summary per theme.
  - Judge whether a genuine historical Precedent exists (at most 2 to 3 themes).

Why 1 call instead of 8 sequential calls:
  1. Uses 1/8th of the shared free-tier Gemini daily quota.
  2. Finishes in ~30 to 60 seconds instead of 15+ minutes under high demand.
  3. Seeing all themes together lets the model enforce the Precedent ceiling
     (most themes get null, never forcing a parallel).
  4. render.py still distrusts the JSON output and verifies every item index.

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
REQUEST_TIMEOUT_MS = 120_000
NL = "\n"

BRIEF_RULES = """You write a daily world-and-Pakistan-affairs brief for one reader:
a Pakistani International Relations student who wants to understand what is
happening and why it matters, with particular interest in Pakistan, South Asia,
and the wider forces behind events.

Given the numbered news items (each with source, headline, and short summary):

1. GROUP all items into 4 to 7 themes.
   - A theme is a story or force, not a continent ("Iran nuclear standoff" beats "Middle East").
   - Use ONLY the item numbers given. Never invent a number.
   - Every number from 0 to N-1 MUST appear in exactly one theme.
   - Put genuinely trivial items (sport, celebrity, local crime, lifestyle) in a
     final theme called "Also today".
   - Order themes by what matters most to this reader, Pakistan-relevant first
     where the story warrants it.

2. WRITE two separate fields for each theme:
   - "why_it_matters": one crisp sentence explaining why this matters today.
   - "summary": 3 to 5 plain, direct sentences built ONLY from the headlines and
     summaries assigned to that theme. Never add a fact, number, or name that is
     not in the provided items. No hype, no filler, no em dashes.
   - "pattern": a historical or structural echo, ONLY IF a genuinely strong one
     exists. Name the specific period or event and explain in 1 to 2 sentences
     how it rhymes with today.

   STRICT RULES FOR "pattern":
   - This is unverified interpretation and the reader is told so.
   - Test: would this parallel survive repeating to an International Relations
     professor without embarrassment? If not, return null.
   - Do NOT invent precise dates, figures, or quotes.
   - Return a pattern for AT MOST 2 to 3 themes in the entire brief. Most themes
     MUST have pattern = null. Never force a comparison.
   - For "Also today", ALWAYS set "pattern": null.

Reply ONLY as valid JSON matching this exact schema:
{
  "themes": [
    {
      "name": "...",
      "why_it_matters": "...",
      "items": [0, 3],
      "summary": "...",
      "pattern": "..." or null
    }
  ]
}"""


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


def is_overloaded(error):
    text = str(error).lower()
    return "503" in text or "unavailable" in text or "429" in text or "resource_exhausted" in text or "overloaded" in text


def is_auth_error(error):
    text = str(error).lower()
    return "api_key_invalid" in text or "api key not valid" in text or "401" in text or "403" in text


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


def build_prompt(items):
    lines = [f"TOTAL ITEMS: {len(items)} (indices 0 through {len(items) - 1})", ""]
    for i, item in enumerate(items):
        lines.append(f"{i}. [{item['source']}] {item['title']}")
        summary = (item.get("summary") or "").strip()
        if summary:
            lines.append("   " + summary[:240])
    return NL.join(lines)


def generate_brief(client, models, items):
    user_prompt = build_prompt(items)
    last_error = None

    for model in models:
        for attempt in range(1, 3):
            try:
                logging.info("Calling %s (attempt %d/2) for %d items...", model, attempt, len(items))
                response = client.models.generate_content(
                    model=model,
                    contents=user_prompt,
                    config=types.GenerateContentConfig(
                        system_instruction=BRIEF_RULES,
                        temperature=0.25,
                        response_mime_type="application/json",
                    ),
                )
                raw = strip_code_fences(response.text)
                if not raw:
                    raise ValueError("Gemini returned an empty response body")
                parsed = json.loads(raw)
                themes = parsed if isinstance(parsed, list) else parsed.get("themes")
                if not isinstance(themes, list) or not themes:
                    raise ValueError("Missing non-empty 'themes' list in JSON output")
                return themes, model
            except json.JSONDecodeError as error:
                last_error = error
                logging.warning("Model %s attempt %d returned invalid JSON: %s", model, attempt, error)
                time.sleep(5)
            except Exception as error:
                last_error = error
                if is_auth_error(error):
                    logging.error("Authentication error on %s: %s", model, error)
                    raise
                if is_model_not_found(error):
                    logging.warning("Model %s unavailable (%s). Trying next model.", model, error)
                    break
                if is_overloaded(error):
                    logging.warning("Model %s overloaded/rate-limited (attempt %d): %s", model, attempt, error)
                    if attempt == 1:
                        time.sleep(10)
                    else:
                        logging.warning("Falling back to next Flash model after repeated 503/429 on %s.", model)
                        break
                else:
                    logging.warning("Model %s attempt %d failed: %s: %s", model, attempt, type(error).__name__, error)
                    time.sleep(10)

    raise RuntimeError("All Gemini models failed. Last error: " + str(last_error))


def normalize_themes(themes):
    cleaned = []
    for theme in themes:
        name = str(theme.get("name", "Untitled")).strip() or "Untitled"
        pattern = theme.get("pattern")
        if isinstance(pattern, str):
            pattern = pattern.strip() or None
        else:
            pattern = None
        if name.lower() == "also today":
            pattern = None
        cleaned.append({
            "name": name,
            "why_it_matters": str(theme.get("why_it_matters") or "").strip(),
            "items": theme.get("items", []),
            "summary": str(theme.get("summary") or "").strip(),
            "pattern": pattern,
        })
    return cleaned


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

    client = genai.Client(
        api_key=api_key,
        http_options=types.HttpOptions(timeout=REQUEST_TIMEOUT_MS),
    )
    models = model_candidates()

    themes, active_model = generate_brief(client, models, items)
    themes = normalize_themes(themes)

    precedent_count = sum(1 for t in themes if t["pattern"])
    logging.info("Generated %d themes (%d with precedent) via %s.", len(themes), precedent_count, active_model)
    for idx, t in enumerate(themes, start=1):
        flag = "with precedent" if t["pattern"] else "no precedent"
        logging.info("  [%d/%d] %s (%d items, %s)", idx, len(themes), t["name"][:55], len(t["items"]), flag)

    result = {
        "model": active_model,
        "themes": themes,
    }
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(result, f, indent=2, ensure_ascii=False)

    print(f"wrote {out_path} ({len(themes)} themes via {active_model})")


if __name__ == "__main__":
    main()
