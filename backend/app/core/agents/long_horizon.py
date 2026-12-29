"""
Long-horizon planner V3 LFLLME.txt:1482
Generates multi-chapter outline with dependencies and open threads tracking.
"""

from dataclasses import dataclass
import logging
import re
from app.core.llm.gateway import LLMGateway

logger = logging.getLogger(__name__)


@dataclass
class ChapterPlan:
    index: int
    title: str
    goal: str
    scenes: list[dict]
    required_facts: list[str]
    open_threads: list[str]
    constraints: list[str]


class LongHorizonPlanner:
    """
    Generates outline for N chapters ahead, respecting canon, timeline, and plot threads.
    For MVP, deterministic stub + optional LLM refinement.
    """

    def __init__(self, gateway: LLMGateway | None = None):
        if gateway is not None:
            self.gateway = gateway
        else:
            from app.config import settings
            provider = settings.llm_default_provider
            if provider == "mock" and settings.openrouter_api_key:
                provider = "openrouter"
            self.gateway = LLMGateway(default_provider=provider, ollama_url=settings.ollama_base_url, openrouter_api_key=settings.openrouter_api_key, openrouter_base_url=settings.openrouter_base_url)

    def plan_outline(
        self,
        project_name: str,
        existing_chapters: int,
        target_chapters: int,
        premise: str = "",
        open_threads: list[str] | None = None,
        constraints: list[str] | None = None,
    ) -> list[ChapterPlan]:
        open_threads = open_threads or []
        constraints = constraints or []
        total = max(1, target_chapters - existing_chapters)
        plans: list[ChapterPlan] = []

        for i in range(total):
            idx = existing_chapters + i + 1
            # Deterministic title/goal generation; in production would call LLM
            title = f"Chapter {idx} — {self._title_for(idx, premise)}"
            goal = self._goal_for(idx, open_threads, constraints)
            scenes = [
                {"index": 1, "goal": f"Setup for {title}", "location": "unknown", "characters": []},
                {"index": 2, "goal": f"Confrontation in {title}", "location": "unknown", "characters": []},
                {"index": 3, "goal": f"Resolution of {title}", "location": "unknown", "characters": []},
            ]
            # Distribute open threads across chapters
            thread_slice = open_threads[i % len(open_threads) : (i % len(open_threads)) + 1] if open_threads else []
            plans.append(
                ChapterPlan(
                    index=idx,
                    title=title,
                    goal=goal,
                    scenes=scenes,
                    required_facts=[f"fact_ch{idx}_s{j}" for j in range(1, 4)],
                    open_threads=thread_slice,
                    constraints=constraints,
                )
            )
        return plans

    async def plan_outline_llm(
        self,
        project_name: str,
        existing_chapters: int,
        target_chapters: int,
        premise: str = "",
        open_threads: list[str] | None = None,
        constraints: list[str] | None = None,
    ) -> list[ChapterPlan]:
        """Generate an outline with the configured real LLM.

        The deterministic planner remains available for explicit mock/offline mode,
        but real mode no longer reports a stub as an LLM-generated outline.
        """
        import json

        open_threads = open_threads or []
        constraints = constraints or []
        base = self.plan_outline(
            project_name, existing_chapters, target_chapters, premise, open_threads, constraints
        )
        if self.gateway.default_provider == "mock" and not self.gateway.uses_koboldcpp("planner"):
            return base

        prompt = f"""Create a coherent long-form outline for {project_name}.
Existing chapters: {existing_chapters}
Target chapters: {target_chapters}
Premise: {premise or "(derive from the project context and open threads)"}
Open threads: {open_threads}
Constraints: {constraints}

Return ONLY valid JSON with this shape:
{{
  "chapters": [
    {{
      "index": {existing_chapters + 1},
      "title": "short chapter title",
      "goal": "specific narrative goal",
      "scenes": [
        {{"index": 1, "goal": "scene goal", "location": "location", "characters": ["name"]}}
      ],
      "required_facts": ["fact key or information needed"],
      "open_threads": ["thread advanced or unresolved"],
      "constraints": ["relevant constraint"]
    }}
  ]
}}
Create exactly {max(0, target_chapters - existing_chapters)} chapters."""
        try:
            resp = await self.gateway.generate_for_role(prompt, role="planner")
            if resp.actual_provider == "mock" or not resp.content.strip():
                raise RuntimeError("Planner unexpectedly returned mock/empty output.")
            text = resp.content.strip()
            if text.startswith("```"):
                text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=re.I | re.S).strip()
            data = json.loads(text)
            rows = data.get("chapters")
            if not isinstance(rows, list) or not rows:
                raise ValueError("planner response did not contain a non-empty chapters array")
            plans: list[ChapterPlan] = []
            expected = max(0, target_chapters - existing_chapters)
            for offset, row in enumerate(rows[:expected]):
                if not isinstance(row, dict):
                    continue
                idx = existing_chapters + offset + 1
                scenes = row.get("scenes") if isinstance(row.get("scenes"), list) else []
                if not scenes:
                    scenes = [{"index": 1, "goal": str(row.get("goal", "")), "location": "unknown", "characters": []}]
                plans.append(ChapterPlan(
                    index=idx,
                    title=str(row.get("title") or f"Chapter {idx}"),
                    goal=str(row.get("goal") or ""),
                    scenes=scenes,
                    required_facts=[str(x) for x in row.get("required_facts", []) if x],
                    open_threads=[str(x) for x in row.get("open_threads", []) if x],
                    constraints=[str(x) for x in row.get("constraints", []) if x],
                ))
            if len(plans) != expected:
                raise ValueError(f"planner returned {len(plans)} chapters; expected {expected}")
            return plans
        except Exception as exc:
            logger.error("Real outline generation failed: %s", exc, exc_info=True)
            raise RuntimeError(f"Outline generation failed: {exc}") from exc

    def _title_for(self, idx: int, premise: str) -> str:
        titles = ["The Letter", "Veyra", "The Market", "Revelation", "Confrontation", "Exile", "Return", "Reckoning", "Epilogue", "Legacy"]
        base = titles[(idx - 1) % len(titles)]
        if premise:
            # Add premise keyword
            kw = premise.split()[0][:10] if premise.split() else ""
            return f"{base} ({kw})" if kw else base
        return base

    def _goal_for(self, idx: int, threads: list[str], constraints: list[str]) -> str:
        if threads and idx % 3 == 0:
            return f"Advance thread: {threads[0]}"
        if constraints and idx % 5 == 0:
            return f"Respect constraint: {constraints[0][:40]}"
        return f"Develop chapter {idx} toward climax"
