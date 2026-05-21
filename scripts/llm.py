import re
import json
import ollama

MODEL = "llama3.1:8b"


def ensure_model():
    print(f"  checking model {MODEL}...")
    ollama.pull(MODEL)
    print(f"  model ready")

PROMPT_TEMPLATE = """You are extracting structured data from a plant variety passport record published in India's Plant Variety Journal (PPVFRA).

Return ONLY a single valid JSON object. No markdown, no explanation, no extra text.
Use null for missing fields. Use [] for empty lists.

FIELD EXTRACTION RULES:

denomination: The variety name on the line immediately after "Passport data of the variety".

registration_no: A code in the format REG/YYYY/NNNN found in the opening paragraph (e.g. REG/2022/0185).

crop_name: Common crop name in title case (e.g. "Groundnut", "Rice", "Pearl Millet", "Guava").

crop_scientific_name: Scientific name in parentheses after crop name (e.g. "Arachis hypogaea L.").

crop_category: Classify into exactly one of:
  "Cereal"   — Rice, Wheat, Maize, Pearl Millet, Sorghum, Barley
  "Oilseed"  — Groundnut, Mustard, Sunflower, Soybean, Sesame, Castor, Linseed
  "Pulse"    — Chickpea, Pigeon Pea, Lentil, Mung Bean, Black Gram, Cowpea
  "Vegetable"— Tomato, Potato, Onion, Brinjal, Cauliflower, Cabbage, Bitter Gourd, Peas
  "Fruit"    — Mango, Banana, Guava, Papaya, Pomegranate, Citrus, Apple, Grape, Lotus
  "Spice"    — Turmeric, Ginger, Chilli, Coriander, Cumin, Fenugreek
  "Fiber"    — Cotton, Jute
  "Other"

variety_type: Exactly one of: "New", "Farmer", "Extant (VCK)"

classification: From "Classification of variety" field. Exactly one of: "Typical", "Hybrid"

season: Infer from the "Time of sowing" row. Return a LIST — some varieties grow in multiple seasons.
  Each item must be exactly one of: "Kharif", "Rabi", "Zaid", "Perennial"
  Kharif = sown June-September. Rabi = sown October-February. Zaid = sown March-May.
  Perennial = grown year-round or ornamental with no defined season.
  Example: ["Kharif", "Rabi"] if both seasons are mentioned.

days_to_maturity: Exactly one of: "Early", "Medium", "Late"

irrigation_type: Exactly one of: "Irrigated", "Rainfed", "Both"

soil_fertility: From "Low fertility/High fertility" row. Exactly one of: "Low", "Medium", "High", "Low to High"

suitability_states: List of Indian state names from "Suitability Area" or "Production condition" field.
  Map district/region names to their state. Use only these standard names:
  "Andhra Pradesh", "Arunachal Pradesh", "Assam", "Bihar", "Chhattisgarh", "Goa", "Gujarat",
  "Haryana", "Himachal Pradesh", "Jharkhand", "Karnataka", "Kerala", "Madhya Pradesh",
  "Maharashtra", "Manipur", "Meghalaya", "Mizoram", "Nagaland", "Odisha", "Punjab",
  "Rajasthan", "Sikkim", "Tamil Nadu", "Telangana", "Tripura", "Uttar Pradesh",
  "Uttarakhand", "West Bengal", "Delhi", "Jammu & Kashmir", "Ladakh"
  If "all India" or "entire country" → ["All India"].

applicant_name: The organization or person listed as applicant (not the agent filing on their behalf).

date_of_filing: From "Date of receipt" field. Format: DD/MM/YYYY

date_of_acceptance: From "Date of acceptance" field. Format: DD/MM/YYYY

reference_varieties: List of variety names from "Name of reference variety". Split on "and", "&", commas.

OUTPUT FORMAT:
{{
  "denomination": null,
  "registration_no": null,
  "crop_name": null,
  "crop_scientific_name": null,
  "crop_category": null,
  "variety_type": null,
  "classification": null,
  "season": [],
  "days_to_maturity": null,
  "irrigation_type": null,
  "soil_fertility": null,
  "suitability_states": [],
  "applicant_name": null,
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
    prompt = PROMPT_TEMPLATE.format(text=chunk_text[:8000])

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
