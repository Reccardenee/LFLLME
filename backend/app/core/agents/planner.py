from app.core.agents.contracts import AgentInput, AgentOutput


class PlannerAgent:
    """
    Planner LFLLME.txt:618 — decides scene plan before writing.
    Input: user request + project state
    Output: scene plan (narrative AST) LFLLME.txt:592
    """

    def plan(self, inp: AgentInput) -> AgentOutput:
        task = inp.task.strip()
        if not task:
            return AgentOutput(success=False, content="Empty task")

        # Minimal planner: extract characters/location/goal from context or task
        # In production this would be LLM-based with better reasoning
        characters = inp.context.get("characters", [])
        location = inp.context.get("location", "unknown")
        project_facts = inp.context.get("facts", [])

        scene_plan = {
            "goal": task,
            "characters": characters,
            "location": location,
            "events": [],
            "emotional_arc": [],
            "required_information": [f["key"] for f in project_facts if f.get("key")] if isinstance(project_facts, list) else [],
            "forbidden_information": inp.context.get("forbidden", []),
            "continuity_constraints": inp.context.get("constraints", []),
            "style_requirements": inp.context.get("style", {}),
        }

        return AgentOutput(
            success=True,
            content=f"Plan for: {task}",
            metadata={"scene_plan": scene_plan},
            confidence=0.9,
        )
