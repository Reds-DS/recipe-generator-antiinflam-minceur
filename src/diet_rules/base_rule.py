from abc import ABC, abstractmethod

from src.models.diet import RuleResult
from src.models.recipe import RecipeDraft


class BaseDietRule(ABC):
    """Abstract base for all diet validation rules. Pure functions — no side effects."""

    @property
    @abstractmethod
    def name(self) -> str: ...

    @abstractmethod
    def evaluate(self, draft: RecipeDraft) -> RuleResult: ...

    def _ok(self, warnings: list[str] | None = None) -> RuleResult:
        return RuleResult(rule_name=self.name, passed=True, warnings=warnings or [])

    def _fail(self, violations: list[str], warnings: list[str] | None = None) -> RuleResult:
        return RuleResult(
            rule_name=self.name,
            passed=False,
            violations=violations,
            warnings=warnings or [],
        )
