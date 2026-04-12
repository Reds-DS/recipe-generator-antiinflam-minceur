"""
Build an InDesign-safe tab-delimited TXT file from generated recipe .md files.
Reusable module — called from CLI or scripts/build_csv.py.
"""
import csv
import re
from pathlib import Path

NUM_INGREDIENTS = 13
NUM_INSTRUCTIONS = 6


def clean_field(value: str) -> str:
    """Clean text for safer InDesign Data Merge import."""
    if not value:
        return ""
    value = value.replace("**", "")
    value = value.replace("\xa0", " ")
    value = value.replace("\u202f", " ")
    value = re.sub(r"\s+", " ", value)
    return value.strip()


def safe_search(pattern: str, text: str, flags: int = 0, default: str = "") -> str:
    match = re.search(pattern, text, flags)
    return clean_field(match.group(1)) if match else default


def parse_bullet_list(section_text: str) -> list[str]:
    items = []
    for line in section_text.strip().splitlines():
        stripped = line.strip()
        if stripped.startswith("-"):
            item = clean_field(stripped.lstrip("-").strip())
            if item:
                items.append(item)
    return items


def parse_numbered_list(section_text: str) -> list[str]:
    items = []
    for line in section_text.strip().splitlines():
        stripped = line.strip()
        if re.match(r"^\d+\.\s+", stripped):
            item = clean_field(re.sub(r"^\d+\.\s*", "", stripped))
            if item:
                items.append(item)
    return items


def parse_nutrition_table(text: str) -> dict[str, str]:
    result = {
        "Calories": "",
        "Proteine": "",
        "Glucides": "",
        "Sugar": "",
        "Lipides": "",
        "Fiber": "",
    }
    table_match = re.search(
        r"\| *Énergie.*?\n\|[-| :]+\n\|(.+?)\|(?:\n|$)",
        text,
        re.S,
    )
    if not table_match:
        return result
    vals = [clean_field(v) for v in table_match.group(1).split("|")]
    if len(vals) >= 5:
        result["Calories"] = vals[0]
        result["Proteine"] = vals[1]
        result["Glucides"] = vals[2]
        result["Lipides"] = vals[3]
        result["Fiber"] = vals[4]
    if len(vals) > 6:
        result["Sugar"] = vals[6]
    return result


def parse_recipe(md_path: Path) -> dict:
    text = md_path.read_text(encoding="utf-8")

    title = safe_search(r"^# (.+)$", text, flags=re.M)
    introduction = safe_search(
        r"^# .+\n\n(.+?)\n\n## Informations",
        text,
        flags=re.S,
    )
    prep = safe_search(r"\*\*Préparation\s*:\*\*\s*(.+)", text)
    cook = safe_search(r"\*\*Cuisson\s*:\*\*\s*(.+)", text)
    temp = safe_search(r"\*\*Température\s*:\*\*\s*(.+)", text)

    ingr_section_match = re.search(
        r"## Ingrédients\n(.*?)\n\n## Préparation", text, re.S
    )
    ingr_list = parse_bullet_list(ingr_section_match.group(1)) if ingr_section_match else []

    instr_section_match = re.search(
        r"## Préparation\n(.*?)\n\n##", text, re.S
    )
    instr_list = parse_numbered_list(instr_section_match.group(1)) if instr_section_match else []

    nutrition = parse_nutrition_table(text)

    # Extract variation and conservation
    variation = safe_search(r"## Variante\n(.+?)(?:\n\n|$)", text, flags=re.S)
    conservation = safe_search(r"## Conservation\n(.+?)(?:\n\n|$)", text, flags=re.S)

    row: dict[str, str] = {
        "Title": title,
        "Introduction": introduction,
        "Preparation_time": prep,
        "Cooking": cook,
        "Temperature": temp,
        "Variation": variation,
        "Conservation": conservation,
        "Calories": nutrition["Calories"],
        "Proteine": nutrition["Proteine"],
        "Glucides": nutrition["Glucides"],
        "Sugar": nutrition["Sugar"],
        "Lipides": nutrition["Lipides"],
        "Fiber": nutrition["Fiber"],
        "@Image": str(md_path.parent.parent / "IMG" / (md_path.stem + ".png")),
    }

    for i in range(NUM_INGREDIENTS):
        row[f"Ingredient_{i + 1}"] = ingr_list[i] if i < len(ingr_list) else ""

    for i in range(NUM_INSTRUCTIONS):
        row[f"Instruction_{i + 1}"] = instr_list[i] if i < len(instr_list) else ""

    return row


def build_indesign_txt(
    source_dirs: list[Path],
    output_dir: Path,
    host_base_path: str = "",
) -> int:
    """Build tab-delimited exports from .md files, one file per meal type.

    Each file has 2 recipes per row with duplicated columns (suffixed _1 and _2).
    Recipes are paired sequentially within each meal type.
    If host_base_path is set, image paths are rewritten from the container /app/data
    prefix to the host filesystem path (e.g. C:\\Users\\...\\data).
    Returns total recipe count across all files.
    """
    base_headers = [
        "Title",
        "Introduction",
        "Preparation_time",
        "Cooking",
        "Temperature",
    ]
    base_headers += [f"Ingredient_{i + 1}" for i in range(NUM_INGREDIENTS)]
    base_headers += [f"Instruction_{i + 1}" for i in range(NUM_INSTRUCTIONS)]
    base_headers += ["Variation", "Conservation"]
    base_headers += ["Calories", "Proteine", "Glucides", "Sugar", "Lipides", "Fiber"]
    base_headers += ["@Image"]

    headers = [f"{h}_1" for h in base_headers] + [f"{h}_2" for h in base_headers]

    output_dir.mkdir(parents=True, exist_ok=True)
    total = 0

    for d in source_dirs:
        md_files = sorted(d.glob("*.md"))
        if not md_files:
            continue
        recipes = [parse_recipe(md) for md in md_files]
        if host_base_path:
            for r in recipes:
                r["@Image"] = r["@Image"].replace("/app/data", host_base_path).replace("/", "\\")
        total += len(recipes)

        # Pair recipes 2 by 2
        paired_rows: list[dict[str, str]] = []
        for i in range(0, len(recipes), 2):
            left = {f"{k}_1": v for k, v in recipes[i].items()}
            if i + 1 < len(recipes):
                right = {f"{k}_2": v for k, v in recipes[i + 1].items()}
            else:
                right = {f"{h}_2": "" for h in base_headers}
            paired_rows.append({**left, **right})

        # File name from meal type folder (e.g. "Déjeuner" -> "dejeuner")
        meal_name = d.parent.name
        safe_name = (
            meal_name.lower()
            .replace("é", "e")
            .replace("î", "i")
            .replace("è", "e")
            .replace("-", "_")
        )
        file_path = output_dir / f"{safe_name}_indesign.txt"

        with open(file_path, "w", newline="", encoding="utf-16") as f:
            writer = csv.DictWriter(
                f,
                fieldnames=headers,
                delimiter="\t",
                quoting=csv.QUOTE_MINIMAL,
                extrasaction="ignore",
            )
            writer.writeheader()
            writer.writerows(paired_rows)

        # Also write CSV (comma-separated, UTF-8)
        csv_path = output_dir / f"{safe_name}_indesign.csv"
        with open(csv_path, "w", newline="", encoding="utf-8-sig") as f:
            writer = csv.DictWriter(
                f,
                fieldnames=headers,
                delimiter=";",
                quoting=csv.QUOTE_MINIMAL,
                extrasaction="ignore",
            )
            writer.writeheader()
            writer.writerows(paired_rows)

    return total
