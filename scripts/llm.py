import re
import json
import ollama

MODEL = "llama3.2"

PROMPT_TEMPLATE = """Extract fields from this plant variety passport record.
Return ONLY a JSON object with exactly these fields. Use null if not found. No extra text.

{{
  "variety_name": null,
  "application_no": null,
  "crop_species": null,
  "variety_type": null,
  "applicant_name": null,
  "applicant_address": null,
  "date_of_filing": null,
  "date_of_acceptance": null,
  "reference_varieties": []
}}

Text:
{text}

JSON:"""


def clean_json(raw: str) -> str:
    # strip markdown code fences
    raw = re.sub(r"^```[a-z]*\n?", "", raw.strip())
    raw = raw.rstrip("`").strip()

    # extract first {...} block if there's extra text
    match = re.search(r"\{.*\}", raw, re.DOTALL)
    if match:
        raw = match.group(0)

    # remove trailing commas before } or ]
    raw = re.sub(r",\s*([}\]])", r"\1", raw)

    return raw


def extract_variety_json(chunk_text: str) -> dict:
    prompt = PROMPT_TEMPLATE.format(text=chunk_text[:3000])  # cap to avoid context overflow

    response = ollama.chat(
        model=MODEL,
        messages=[{"role": "user", "content": prompt}]
    )

    raw = response["message"]["content"].strip()
    raw = clean_json(raw)

    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return {"error": "failed to parse", "raw": raw}
