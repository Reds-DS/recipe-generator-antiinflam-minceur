"""
Stage 5b — Critic (LLM).
A culinary editor reviews the recipe across 9 quality dimensions.
Returns structured feedback; blocking issues trigger a Stage 2 re-draft.
"""
import json
from dataclasses import dataclass, field

from pydantic import ValidationError

from src.llm import client as llm
from src.llm.output_schemas import CriticOutput
from src.llm.prompts import critic as critic_prompts
from src.models.nutrition import NutritionInfo
from src.models.recipe import RecipeBrief, RecipeDraft


@dataclass
class CriticResult:
    passed: bool
    warnings: list[str] = field(default_factory=list)
    blocking_feedback: list[str] = field(default_factory=list)
    raw_output: CriticOutput | None = None


def build_request(
    draft: RecipeDraft,
    nutrition: NutritionInfo,
    brief: RecipeBrief,
) -> tuple[str, str, int, int]:
    """Return (system, user, max_tokens, thinking_budget) without calling LLM."""
    schema_json = json.dumps(
        CriticOutput.model_json_schema(), ensure_ascii=False, indent=2
    )
    user = critic_prompts.build_user(draft, nutrition, brief, schema_json)
    return critic_prompts.SYSTEM, user, 2048, 4000


def parse_response(raw: str) -> CriticResult:
    """Parse raw LLM text into CriticResult."""
    if "{" not in raw:
        return CriticResult(
            passed=True,
            warnings=["Critique : réponse LLM non-JSON, validation ignorée."],
        )

    start = raw.find("{")
    end = raw.rfind("}") + 1
    try:
        output = CriticOutput.model_validate_json(raw[start:end])
    except (ValidationError, ValueError) as e:
        return CriticResult(
            passed=True,
            warnings=[f"Critique : parsing échoué ({e}), validation ignorée."],
        )

    warnings: list[str] = []
    blocking: list[str] = []

    for dim in output.dimensions:
        if dim.passed:
            continue
        if dim.severity == "minor":
            warnings.append(f"[{dim.dimension}] {dim.feedback}")
        else:
            blocking.append(f"[{dim.dimension}] {dim.feedback}")

    passed = len(blocking) == 0
    return CriticResult(
        passed=passed,
        warnings=warnings,
        blocking_feedback=blocking,
        raw_output=output,
    )


def run(
    draft: RecipeDraft,
    nutrition: NutritionInfo,
    brief: RecipeBrief,
) -> CriticResult:
    system, user, max_tokens, thinking_budget = build_request(draft, nutrition, brief)
    text = llm.create_message(
        system=system, user=user, max_tokens=max_tokens, thinking_budget=thinking_budget,
    )
    return parse_response(text)


def build_correction_prompt(result: CriticResult) -> str:
    lines = [
        "Un critique culinaire expert a identifié les problèmes MAJEURS suivants :"
    ]
    for i, fb in enumerate(result.blocking_feedback, 1):
        lines.append(f"{i}. {fb}")
    lines.append(
        "\nCorrige la recette en tenant compte de ces retours. "
        "Ne change que ce qui est nécessaire pour résoudre ces problèmes."
    )
    return "\n".join(lines)
