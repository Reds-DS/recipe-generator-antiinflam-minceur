"""Pydantic models for the 30-day meal plan feature."""
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from src.models.nutrition import NutritionInfo


MealTypeKey = Literal["petit-dejeuner", "dejeuner", "collation", "diner", "dessert"]


class CookbookManifest(BaseModel):
    """Per-cookbook configuration for the meal-plan feature."""
    name: str
    display_name: str | None = None
    objective: str
    diet_tags: list[str] = Field(default_factory=lambda: ["low-gi", "minceur"])
    appliance: str = "air_fryer"
    servings_per_recipe: int = 2
    target_daily_kcal: int = Field(default=1800, gt=0)
    kcal_tolerance: int = Field(default=200, ge=0)
    max_repeat_window_days: int = Field(default=7, ge=0)
    meal_structure: list[MealTypeKey] = Field(
        default_factory=lambda: ["petit-dejeuner", "dejeuner", "collation", "diner"]
    )


class MealSlot(BaseModel):
    """A single meal on a single day of the plan."""
    day: int = Field(ge=1)
    meal_type: MealTypeKey
    recipe_id: str
    recipe_title: str
    nutrition_per_serving: NutritionInfo


class DayPlan(BaseModel):
    day_number: int = Field(ge=1)
    slots: list[MealSlot]
    daily_totals: NutritionInfo


class CourseItemSource(BaseModel):
    day: int
    meal_type: MealTypeKey
    recipe_title: str
    quantity_g: float


class CourseItem(BaseModel):
    canonical_name: str
    display_name: str
    total_quantity_g: float = Field(ge=0)
    total_quantity_display: str
    category: str
    is_optional: bool = False
    source_recipes: list[CourseItemSource] = Field(default_factory=list)


class CourseList(BaseModel):
    cookbook_name: str
    plan_days: int
    label: str | None = None
    items_by_category: dict[str, list[CourseItem]] = Field(default_factory=dict)
    optional_items: list[CourseItem] = Field(default_factory=list)


class WeekSlice(BaseModel):
    """A 7-day (or 9-day for the last) slice of a 30-day meal plan."""
    week_number: int = Field(ge=1)
    label: str
    day_numbers: list[int]
    days: list[DayPlan]
    avg_daily_nutrition: NutritionInfo
    course_list: CourseList


class MealPlan(BaseModel):
    cookbook_name: str
    manifest: CookbookManifest
    seed: int
    created_at: datetime = Field(default_factory=datetime.now)
    days: list[DayPlan]
    avg_daily_nutrition: NutritionInfo
    weeks: list[WeekSlice] | None = None
