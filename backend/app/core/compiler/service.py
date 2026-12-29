from dataclasses import dataclass, fields


@dataclass
class BudgetAllocation:
    """
    Unified 24k prompt budget (Phase 4 fix for 20k vs 23k inconsistency).

    Ownership:
      SYSTEM (instructions)      2,000
      STATE (canon+char+plot)    4,000  (1k+2k+1k) + previous_scene 2k = 6k state total
      RETRIEVAL                  4,000
      STYLE                      3,000
      EXAMPLES                   5,000
      TASK                       2,000
      CONSTRAINTS                2,000
      ---------------------------------
      TOTAL                     24,000
    Previous_scene reduced 4k→2k to make room; dynamic rebalancer
    reallocates unused budgets (e.g., no relationships → retrieval/style).
    """

    canon: int = 1000
    character_state: int = 2000
    plot: int = 1000
    previous_scene: int = 2000  # was 4000 — rebalanced to fit 24k
    retrieved_passages: int = 4000
    style: int = 3000  # was 2000
    examples: int = 5000  # was 4000
    instructions: int = 2000
    task: int = 2000  # new — was hardcoded separate 2000
    constraints: int = 2000  # new — was hardcoded 1000, now 2000

    @property
    def total(self) -> int:
        return (
            self.canon
            + self.character_state
            + self.plot
            + self.previous_scene
            + self.retrieved_passages
            + self.style
            + self.examples
            + self.instructions
            + self.task
            + self.constraints
        )

    def with_dynamic_rebalance(self, *, has_relationships: bool = True, has_previous: bool = True, has_style_examples: bool = True) -> "BudgetAllocation":
        """
        Dynamic allocator (Phase 4): shift unused budgets.
        - No relationships → +1000 to retrieval
        - No previous_scene → +1000 to retrieval, +500 to style
        - No style examples → +1000 to retrieval
        Always preserves 24k total.
        """
        b = BudgetAllocation(
            canon=self.canon,
            character_state=self.character_state,
            plot=self.plot,
            previous_scene=self.previous_scene,
            retrieved_passages=self.retrieved_passages,
            style=self.style,
            examples=self.examples,
            instructions=self.instructions,
            task=self.task,
            constraints=self.constraints,
        )
        freed = 0
        if not has_relationships:
            # State budget over-allocated for empty graph
            freed += 1000
            b.character_state = max(1000, b.character_state - 500)
            b.plot = max(500, b.plot - 500)
        if not has_previous:
            freed += 1500
            b.previous_scene = 500
        if not has_style_examples:
            freed += 1000
            b.examples = 4000
        if freed:
            # distribute freed to retrieval/style
            b.retrieved_passages += int(freed * 0.6)
            b.style += freed - int(freed * 0.6)
        return b


import re

# Ranges for CJK Unified Ideographs, Hiragana, Katakana, Hangul
_CJK_REGEX = re.compile(
    r"[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\uff66-\uff9f\uac00-\ud7af]"
)


# Language-aware token estimation: ~4 chars per token for Latin alphabets, ~1.2 tokens per char for CJK
def estimate_tokens(text: str) -> int:
    if not text:
        return 0
    cjk_count = len(_CJK_REGEX.findall(text))
    latin_count = len(text) - cjk_count
    tokens = (latin_count // 4) + int(cjk_count * 1.2)
    return max(1, tokens)


def truncate_to_tokens(text: str, max_tokens: int) -> str:
    if estimate_tokens(text) <= max_tokens:
        return text
    # Binary search to guarantee token budget is respected across multilingual text
    low = 0
    high = len(text)
    best = 0
    while low <= high:
        mid = (low + high) // 2
        if estimate_tokens(text[:mid]) <= max_tokens:
            best = mid
            low = mid + 1
        else:
            high = mid - 1
    return text[:best] + "…[truncated]"


class ContextCompiler:
    """
    Context Compiler LFLLME.txt:688
    Input: user request + project state + scene plan
    Output: optimized model context within budget LFLLME.txt:725
    """

    def __init__(self, budget: BudgetAllocation | None = None, *, max_prompt_tokens: int | None = None):
        self.budget = budget or BudgetAllocation()
        self.max_prompt_tokens = max_prompt_tokens

    def compile(
        self,
        system_instructions: str = "",
        canon: str = "",
        character_state: str = "",
        plot_state: str = "",
        previous_scene: str = "",
        retrieved_passages: list[str] | None = None,
        style_profile: str = "",
        style_examples: str = "",
        current_task: str = "",
        constraints: str = "",
        has_relationships: bool | None = None,
        has_previous: bool | None = None,
        has_style_examples: bool | None = None,
    ) -> dict:
        """
        Returns dict with 'prompt' (final assembled context) and 'usage' breakdown.
        Each section is truncated to its budget allocation.
        Phase 4: uses unified 24k budget (task/constraints inside allocation) and
        optional dynamic rebalancer when has_* hints are provided.
        """
        retrieved_passages = retrieved_passages or []

        # Dynamic rebalancer (Phase 4) — only if caller hints provided
        budget = self.budget
        if has_relationships is not None or has_previous is not None or has_style_examples is not None:
            budget = self.budget.with_dynamic_rebalance(
                has_relationships=bool(has_relationships) if has_relationships is not None else True,
                has_previous=bool(has_previous) if has_previous is not None else bool(previous_scene),
                has_style_examples=bool(has_style_examples) if has_style_examples is not None else bool(style_examples),
            )

        if self.max_prompt_tokens is not None and budget.total > self.max_prompt_tokens:
            ratio = self.max_prompt_tokens / budget.total
            budget = BudgetAllocation(**{
                field.name: int(getattr(budget, field.name) * ratio) for field in fields(budget)
            })

        sections = {
            "canon": truncate_to_tokens(canon, budget.canon),
            "character_state": truncate_to_tokens(character_state, budget.character_state),
            "plot": truncate_to_tokens(plot_state, budget.plot),
            "previous_scene": truncate_to_tokens(previous_scene, budget.previous_scene),
            "retrieved": truncate_to_tokens(
                "\n\n".join(retrieved_passages), budget.retrieved_passages
            ),
            "style": truncate_to_tokens(style_profile, budget.style),
            "examples": truncate_to_tokens(style_examples, budget.examples),
            "instructions": truncate_to_tokens(system_instructions, budget.instructions),
        }

        # Assemble final prompt in priority order
        parts: list[str] = []
        if sections["instructions"]:
            parts.append(f"# Instructions\n{sections['instructions']}")
        if sections["canon"]:
            parts.append(f"# Canon (source of truth)\n{sections['canon']}")
        if sections["character_state"]:
            parts.append(f"# Character State\n{sections['character_state']}")
        if sections["plot"]:
            parts.append(f"# Plot State\n{sections['plot']}")
        if sections["previous_scene"]:
            parts.append(f"# Previous Scene\n{sections['previous_scene']}")
        if sections["retrieved"]:
            parts.append(f"# Retrieved Context\n{sections['retrieved']}")
        if sections["style"]:
            parts.append(f"# Style Profile\n{sections['style']}")
        if sections["examples"]:
            parts.append(f"# Style Examples\n{sections['examples']}")
        if current_task:
            parts.append(f"# Current Task\n{truncate_to_tokens(current_task, budget.task)}")
        if constraints:
            parts.append(f"# Constraints\n{truncate_to_tokens(constraints, budget.constraints)}")

        prompt = "\n\n".join(parts)

        usage = {k: estimate_tokens(v) for k, v in sections.items()}
        usage["current_task"] = estimate_tokens(current_task)
        usage["constraints"] = estimate_tokens(constraints)
        usage["total"] = estimate_tokens(prompt)
        usage["budget_total"] = budget.total

        return {"prompt": prompt, "sections": sections, "usage": usage, "budget": budget}
