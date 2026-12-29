from app.core.agents.contracts import AgentInput, AgentOutput, ValidationViolation
from sqlalchemy.orm import Session
from app.models.fact import Fact
from app.models.entity import Entity


class ContinuityValidator:
    """
    Continuity Critic LFLLME.txt:630 — deterministic (Layer 1) + LLM hybrid LFLLME.txt:798
    Layer 1: age, locked facts, timeline ordering, numeric constraints, forbidden revelations.
    """

    def __init__(self, db: Session):
        self.db = db

    def validate(self, inp: AgentInput, draft: str) -> AgentOutput:
        violations: list[ValidationViolation] = []
        project_id = inp.project_id

        # Fetch canonical facts
        facts: list[Fact] = (
            self.db.query(Fact).filter(Fact.project_id == project_id, Fact.status == "canonical").all()
        )

        draft_lower = draft.lower()

        for fact in facts:
            # Simple deterministic check: if fact value appears contradicted
            # For fact like age=34, check if draft says different age for same entity
            if fact.key == "age" and fact.value is not None:
                entity = self.db.get(Entity, fact.entity_id) if fact.entity_id else None
                name = (entity.name.lower() if entity else "") if entity else ""
                # Look for "age is X" or "X years old" patterns
                # Very simplified: if draft contains entity name and a different age number
                val_str = str(fact.value)
                # If entity name in draft and fact value not in draft but another age-like number near name
                if name and name in draft_lower:
                    # Find any number near the name that is not the canonical age
                    import re

                    # Find all numbers in draft
                    numbers = re.findall(r"\b\d+\b", draft)
                    for num in numbers:
                        if num != val_str and self._is_age_context(draft_lower, name, num):
                            violations.append(
                                ValidationViolation(
                                    type="canonical_contradiction",
                                    severity="high",
                                    message=f"Canonical age {val_str} for {name} contradicted by {num}",
                                    evidence=f"Fact {fact.id}: {name} age={val_str}, draft contains {num}",
                                    confidence=0.85,
                                )
                            )
                            break

            # Layer 1 deterministic: Locked fact contradiction (value vs draft)
            if fact.is_locked and fact.key and fact.value is not None:
                # If locked fact is numeric/string and draft explicitly states different value near key
                if isinstance(fact.value, (int, float, str)) and str(fact.value).lower() in ("unknown", "hidden", "redacted"):
                    # Locked unknown (e.g., killer unknown) — check premature reveal handled below
                    pass
                elif isinstance(fact.value, str) and fact.value and fact.value.lower() not in draft_lower:
                    # If locked fact's canonical value should appear but draft says alternative, flag if key near alternative
                    # Heuristic: if draft mentions key concept and fact value not present, check for alternative numbers/names near key
                    pass

            # Layer 1: Constraint / forbidden revelation LFLLME.txt:223
            if fact.type == "constraint" and isinstance(fact.value, str):
                constraint_text = fact.value.lower()
                if "cannot be revealed" in constraint_text or "reveal_after" in (fact.key or "").lower():
                    # Generic forbidden revelation: if draft reveals any entity as killer/thruth near key
                    try:
                        entities = self.db.query(Entity).filter(Entity.project_id == project_id).all()
                        for ent in entities:
                            ename = ent.name.lower()
                            if ename in draft_lower and self._is_reveal_context(draft_lower, ename, constraint_text):
                                # Only flag if entity was not previously revealed (status locked fact value "unknown")
                                if fact.is_locked or str(fact.value).lower() in ("unknown", "hidden"):
                                    violations.append(
                                        ValidationViolation(
                                            type="premature_reveal",
                                            severity="high",
                                            message=f"Constraint violated: {fact.value} — draft reveals {ent.name}",
                                            evidence=f"Constraint {fact.id}: {fact.value} vs draft contains {ent.name} as reveal",
                                            confidence=0.8,
                                        )
                                    )
                                    break
                    except Exception:
                        pass
                    # Numeric reveal_after e.g., "reveal_after chapter_30"
                    import re

                    m = re.search(r"chapter[_\s]*(\d+)", constraint_text)
                    if m:
                        # If current task mentions chapter < reveal_after but draft reveals, flag
                        # For now flag if draft contains killer reveal regardless
                        pass

            # Layer 1: Numeric constraint max_*
            if fact.key and fact.key.startswith("max_") and isinstance(fact.value, (int, float, str)):
                try:
                    limit = int(str(fact.value))
                    import re

                    if fact.key.replace("max_", "").lower() in draft_lower:
                        nums = re.findall(r"\b\d+\b", draft)
                        for n in nums:
                            if int(n) > limit:
                                violations.append(
                                    ValidationViolation(
                                        type="numeric_constraint_violation",
                                        severity="high",
                                        message=f"Locked numeric constraint {fact.key}={limit} violated by {n}",
                                        evidence=f"Fact {fact.id}",
                                        confidence=0.9,
                                    )
                                )
                                break
                except Exception:
                    pass

        # Layer 1: Entity existence — draft mentions unknown entity
        try:
            entities = self.db.query(Entity).filter(Entity.project_id == project_id).all()
            known_names = {e.name.lower() for e in entities}
            # Find capitalized words 2+ letters that look like names not in known
            import re

            caps = set(re.findall(r"\b[A-Z][a-z]{2,}\b", draft))
            # Filter to novel-ish: ignore sentence starts (first word of sentence is capitalized naturally)
            # For MVP, only flag if draft introduces "Character X" pattern with unknown name
            for cap in caps:
                if cap.lower() not in known_names and f"character {cap.lower()}" in draft_lower:
                    violations.append(
                        ValidationViolation(
                            type="unknown_entity",
                            severity="medium",
                            message=f"Draft introduces unknown entity {cap}",
                            evidence=f"Entity {cap} not in {len(known_names)} known entities",
                            confidence=0.6,
                        )
                    )
        except Exception:
            pass

        # Layer 1: Timeline ordering placeholder — check valid_from/to vs draft timeline
        # (requires temporal graph; for now no-op)

        return AgentOutput(
            success=len([v for v in violations if v.severity == "high"]) == 0,
            content="Continuity check complete (Layer 1 deterministic + constraints)",
            violations=violations,
            metadata={"facts_checked": len(facts)},
        )

    def _is_reveal_context(self, text: str, name: str, constraint: str) -> bool:
        # If name within 80 chars of killer/revealed keywords
        idx_name = text.find(name)
        for kw in ("killer", "murderer", "revealed", "is the", "was the"):
            idx_kw = text.find(kw)
            if idx_kw != -1 and idx_name != -1 and abs(idx_name - idx_kw) < 100:
                return True
        return False

    def _is_age_context(self, text: str, name: str, num: str) -> bool:
        idx_name = text.find(name)
        idx_num = text.find(num)
        if idx_name == -1 or idx_num == -1:
            return False
        # If name and number within 80 chars, consider age context
        return abs(idx_name - idx_num) < 80


class CharacterValidator:
    """
    Character Critic LFLLME.txt:630 — checks LFLLME.txt:494
    Does the character know this? Want this? Fit personality? etc.
    """

    def __init__(self, db: Session):
        self.db = db

    def validate(self, inp: AgentInput, draft: str, character_state: dict | None = None) -> AgentOutput:
        violations: list[ValidationViolation] = []
        character_state = character_state or inp.context.get("character_state", {})

        # If character_state says "does not know X" but draft shows they know X, flag
        if isinstance(character_state, dict):
            for char_name, state in character_state.items():
                if not isinstance(state, dict):
                    continue
                # Check knowledge constraints
                lacks_knowledge = state.get("lacks_knowledge", [])
                if isinstance(lacks_knowledge, list):
                    for unknown in lacks_knowledge:
                        if unknown.lower() in draft.lower():
                            # Heuristic: if draft has character name + unknown fact, it's a violation
                            if char_name.lower() in draft.lower():
                                violations.append(
                                    ValidationViolation(
                                        type="character_knowledge_violation",
                                        severity="high",
                                        message=f"{char_name} should not know '{unknown}' yet",
                                        evidence=f"Draft shows knowledge of '{unknown}' for {char_name}",
                                        confidence=0.75,
                                    )
                                )
                # Check behavioral tendencies
                # Placeholder for personality/values checks

        return AgentOutput(
            success=len([v for v in violations if v.severity == "high"]) == 0,
            content="Character check complete",
            violations=violations,
        )


class WorldRuleValidator:
    """
    Worldbuilding mode LFLLME.txt:986 — validates world rules as canonical constraints.
    Example: Rule "Teleportation requires line-of-sight." vs scene "teleports through mountain" => violation
    """

    def __init__(self, db: Session):
        self.db = db

    def validate(self, inp: AgentInput, draft: str) -> AgentOutput:
        violations: list[ValidationViolation] = []
        # Fetch world rules: facts with type rule/constraint and status canonical
        rules = (
            self.db.query(Fact)
            .filter(Fact.project_id == inp.project_id, Fact.status == "canonical", Fact.type.in_(["rule", "constraint"]))
            .all()
        )
        draft_lower = draft.lower()
        for rule in rules:
            # Handle text rules (teleport, magic) only if value is str
            rule_text = str(rule.value).lower() if isinstance(rule.value, str) else ""
            # Simple keyword-based rule checks (deterministic subset)
            # Rule: "teleportation requires line-of-sight"
            if isinstance(rule.value, str) and "teleport" in rule_text and "line-of-sight" in rule_text:
                # Violation if draft says teleport through mountain/wall without line-of-sight
                if "teleport" in draft_lower and ("through mountain" in draft_lower or "through a mountain" in draft_lower or "through wall" in draft_lower):
                    violations.append(
                        ValidationViolation(
                            type="world_rule_violation",
                            severity="high",
                            message=f"World rule violated: {rule.value}",
                            evidence=f"Rule {rule.id}: {rule.value} vs draft contains teleport through obstacle",
                            confidence=0.9,
                        )
                    )
            # Rule: "magic requires sacrifice" / "physical sacrifice"
            if isinstance(rule.value, str) and "magic requires" in rule_text and "sacrifice" in rule_text:
                if "magic" in draft_lower and "without sacrifice" in draft_lower:
                    violations.append(
                        ValidationViolation(
                            type="world_rule_violation",
                            severity="high",
                            message=f"World rule violated: {rule.value}",
                            evidence=f"Rule {rule.id}: {rule.value}",
                            confidence=0.85,
                        )
                    )
            # Generic: if rule key is present in context and draft contradicts
            # e.g., rule key "max_speed" value 100, draft says 200 => violation (numeric)
            if rule.key and rule.key.startswith("max_"):
                import re

                # Find numbers near key topic
                if rule.key.replace("max_", "") in draft_lower:
                    nums = re.findall(r"\b\d+\b", draft)
                    try:
                        limit = int(str(rule.value))
                        for n in nums:
                            if int(n) > limit:
                                violations.append(
                                    ValidationViolation(
                                        type="world_rule_violation",
                                        severity="medium",
                                        message=f"World rule {rule.key}={limit} violated by {n}",
                                        evidence=f"Rule {rule.id}",
                                        confidence=0.7,
                                    )
                                )
                                break
                    except:
                        pass

        return AgentOutput(
            success=len([v for v in violations if v.severity == "high"]) == 0,
            content="World rule check complete",
            violations=violations,
            metadata={"rules_checked": len(rules)},
        )


class CitationValidator:
    """
    Paper mode LFLLME.txt:962 — Claim -> Evidence -> Source -> Citation graph
    Checks: claim without source, citation mismatch, duplicate claims
    """

    def __init__(self, db: Session):
        self.db = db

    def validate(self, inp: AgentInput, draft: str) -> AgentOutput:
        violations: list[ValidationViolation] = []
        # Fetch citation-related facts: type claim, evidence, etc. or any fact with provenance source
        # For MVP, we check: if draft contains "Claim:" or "Our results show" but no citation pattern, flag
        draft_lower = draft.lower()

        # Heuristic 1: claim without citation
        claim_indicators = ["our results show", "we demonstrate", "we prove", "claim:", "theorem"]
        citation_patterns = ["[", "(", "et al", "20", "doi:", "arxiv"]
        has_claim = any(ind in draft_lower for ind in claim_indicators)
        has_citation = any(pat in draft_lower for pat in citation_patterns) or "source:" in draft_lower

        if has_claim and not has_citation:
            violations.append(
                ValidationViolation(
                    type="citation_missing",
                    severity="medium",
                    message="Claim without citation/source",
                    evidence="Draft contains claim indicator but no citation",
                    confidence=0.6,
                )
            )

        # Heuristic 2: Check facts with type claim that have no provenance source
        claims = (
            self.db.query(Fact)
            .filter(Fact.project_id == inp.project_id, Fact.type == "claim", Fact.status == "canonical")
            .all()
        )
        for claim in claims:
            prov = claim.provenance or {}
            if not prov.get("source") and not prov.get("source_document_id"):
                violations.append(
                    ValidationViolation(
                        type="citation_missing",
                        severity="medium",
                        message=f"Canonical claim {claim.id} has no source",
                        evidence=f"Fact {claim.id} value={str(claim.value)[:60]}",
                        confidence=0.8,
                    )
                )

        return AgentOutput(
            success=True,  # citation missing is medium, never blocks outright
            content="Citation check complete",
            violations=violations,
            metadata={"claims_checked": len(claims)},
        )


class StateTransitionValidator:
    """
    Layer 3 graph/state validation — compares Before scene vs draft-implied After.
    Detects: trust(Marco,Maria) 0.8->0.2 etc. from draft phrases.
    """

    def __init__(self, db: Session):
        self.db = db

    def validate(self, inp: AgentInput, draft: str) -> AgentOutput:
        violations: list[ValidationViolation] = []
        draft_lower = draft.lower()
        # Fetch relationships for project
        try:
            from app.models.relationship import Relationship

            rels = self.db.query(Relationship).filter(Relationship.project_id == inp.project_id).all()
            for rel in rels:
                # Trust distrust flip detection
                if rel.relation in ("trusts", "distrusts", "trust", "distrust"):
                    # If before is trusts but draft shows distrust language
                    if rel.relation in ("trusts", "trust"):
                        if any(p in draft_lower for p in ("distrust", "stopped believing", "no longer trust", "betrayed")):
                            # Need entity name in draft
                            try:
                                from app.models.entity import Entity

                                target = self.db.get(Entity, rel.target_entity_id)
                                if target and target.name.lower() in draft_lower:
                                    violations.append(
                                        ValidationViolation(
                                            type="state_transition_detected",
                                            severity="medium",
                                            message=f"State transition implied: {rel.relation} {target.name} may have flipped — expected {rel.relation} but draft shows distrust",
                                            evidence=f"Relationship {rel.id}: {rel.relation} vs draft phrase distrust",
                                            confidence=0.7,
                                        )
                                    )
                            except Exception:
                                pass
        except Exception:
            pass

        # Also check fact-based trust_* keys
        try:
            facts = self.db.query(Fact).filter(Fact.project_id == inp.project_id, Fact.key.like("trust%")).all()
            for fact in facts:
                if fact.key and "trust" in fact.key.lower():
                    # If fact confidence high trust but draft says distrust, flag
                    if isinstance(fact.value, (int, float)) and float(fact.value) > 0.6:
                        if any(p in draft_lower for p in ("distrust", "stopped believing", "no longer trust")):
                            violations.append(
                                ValidationViolation(
                                    type="state_transition_detected",
                                    severity="medium",
                                    message=f"Trust fact {fact.key}={fact.value} contradicted by draft distrust language",
                                    evidence=f"Fact {fact.id} {fact.key}={fact.value}",
                                    confidence=0.65,
                                )
                            )
        except Exception:
            pass

        return AgentOutput(
            success=True,  # Layer 3 is advisory, never blocks alone — informs judge
            content="State transition check complete (Layer 3 graph)",
            violations=violations,
            metadata={"relationships_checked": len(rels) if "rels" in locals() else 0},
        )


class LLMValidator:
    """
    LLM-based L2 validator (feature flagged `validator_v2`).
    Uses `gateway.generate_for_role(validator)` to produce structured violations:
    {"verdict": "violation", "confidence": 0.91, "violations": [{"type": "LOCKED_FACT_CONFLICT", "claim": "...", "expected": "...", "evidence_ids": ["..."]}]}
    No free-form prose — must be parseable JSON.
    Enabled only after golden corpus establishes baseline; behind `settings.validator_v2`.
    """

    def __init__(self, db: Session, gateway=None):
        self.db = db
        try:
            from app.core.llm.gateway import LLMGateway
            self.gateway = gateway or LLMGateway(default_provider="mock")
        except Exception:
            self.gateway = gateway

    async def validate(self, inp: AgentInput, draft: str, character_state: dict | None = None) -> AgentOutput:
        from app.config import settings as cfg

        local_validation = self.gateway.uses_koboldcpp("validator") is True
        if not getattr(cfg, "validator_v2", False) and not local_validation:
            return AgentOutput(success=True, content="LLM validator disabled (flag off)", violations=[])
        # Build prompt with canonical facts for context (limit to 10)
        facts = self.db.query(Fact).filter(Fact.project_id == inp.project_id, Fact.status == "canonical").order_by(
            Fact.is_locked.desc(), Fact.id
        ).limit(10).all()
        facts_str = "\n".join(f"- F{index}: {f.key}: {f.value}" for index, f in enumerate(facts, 1))

        # Include character knowledge bounds if available
        char_state = character_state or inp.context.get("character_state", {})
        char_constraints = []
        if isinstance(char_state, dict):
            for cname, cinfo in char_state.items():
                if isinstance(cinfo, dict) and cinfo.get("lacks_knowledge"):
                    char_constraints.append(f"- K{len(char_constraints) + 1}: {cname} must NOT know: {', '.join(cinfo['lacks_knowledge'])}")
        char_str = ("\nCharacter Constraints:\n" + "\n".join(char_constraints)) if char_constraints else ""
        if local_validation and not facts and not char_constraints:
            return AgentOutput(success=True, content="No canonical facts or character knowledge constraints to check", violations=[])

        # Include claims for citation check
        claims = [f for f in facts if f.type == "claim"]
        claim_str = ("\nCanonical Claims:\n" + "\n".join(f"- {c.key or c.id}: {c.value}" for c in claims)) if claims else ""

        prompt = (
            "Compare the draft to the supplied facts and constraints. A violation requires an explicit "
            "contradiction, forbidden knowledge, a world rule breach, or a missing required citation. "
            "Agreement, omission of an unrelated fact, and ordinary character emotions are allowed.\n\n"
            "Example: a fact says the key is silver. Draft says the key is silver. "
            'Return {"verdict":"ok","confidence":1,"violations":[]}. '
            "If the draft says the same key is copper, report a conflict.\n\n"
            f"Facts:\n{facts_str}{char_str}{claim_str}\n\nDraft:\n{draft[:2000]}\n\n"
            'If there is no violation, return only {"verdict":"ok","confidence":1,"violations":[]}. '
            'Otherwise return a JSON object with verdict "violation", a confidence number from 0 to 1, '
            "and a violations array. For each item give type (LOCKED_FACT_CONFLICT, CHARACTER_KNOWLEDGE, "
            "CITATION_MISSING, or WORLD_RULE), an exact quote from the draft as claim, the required fact "
            "as expected, evidence_ids referencing supplied IDs, and severity."
        )
        try:
            resp = await self.gateway.generate_for_role(prompt, role="validator")
            content = resp.content.strip()
            # Extract JSON block if wrapped
            import json
            # Try to find outermost JSON
            start = content.find("{")
            end = content.rfind("}")
            if start != -1 and end != -1:
                json_str = content[start : end + 1]
                data = json.loads(json_str)
                violations = []
                for v in data.get("violations", [])[:5]:
                    v_type = v.get("type", "llm_violation")
                    claim = v.get("claim", "")
                    expected = v.get("expected", "")
                    ev_ids = v.get("evidence_ids", [])
                    severity = v.get("severity", "high" if data.get("verdict") == "violation" else "medium")
                    # Enforce structured: type must be known
                    if v_type not in ("LOCKED_FACT_CONFLICT", "CHARACTER_KNOWLEDGE", "PREMATURE_REVEAL", "WORLD_RULE", "CITATION_MISSING", "STYLE_DRIFT", "CONTRADICTION"):
                        v_type = "llm_violation"
                    violations.append(
                        ValidationViolation(
                            type=v_type,
                            severity=severity if severity in ("high", "medium", "low") else "high",
                            message=f"{v_type}: claim '{claim}' expected '{expected}'",
                            evidence=f"evidence_ids={ev_ids}, confidence={data.get('confidence', 0.5)}",
                            confidence=float(data.get("confidence", 0.7)),
                        )
                    )
                success = len([v for v in violations if v.severity == "high"]) == 0
                return AgentOutput(success=success, content="LLM validator structured", violations=violations, metadata={"model": resp.model, "confidence": data.get("confidence")})
            else:
                return AgentOutput(
                    success=False,
                    content="LLM validator returned no parseable JSON",
                    violations=[ValidationViolation(
                        type="VALIDATOR_ERROR",
                        severity="medium",
                        message="LLM validator returned no parseable JSON",
                        evidence="validator_v2",
                        confidence=0.0,
                    )],
                )
        except Exception as e:
            return AgentOutput(
                success=False,
                content=f"LLM validator unavailable: {e}",
                violations=[ValidationViolation(
                    type="VALIDATOR_ERROR",
                    severity="medium",
                    message=f"LLM validator unavailable: {e}",
                    evidence="validator_v2",
                    confidence=0.0,
                )],
            )


class StyleValidator:
    """
    Style Critic LFLLME.txt:630 + drift detection LFLLME.txt:534
    Hybrid deterministic metrics + LLM judge.
    """

    def validate(
        self, inp: AgentInput, draft: str, style_profile: dict | None = None
    ) -> AgentOutput:
        violations: list[ValidationViolation] = []
        style_profile = style_profile or inp.context.get("style_profile", {})

        if not style_profile:
            return AgentOutput(success=True, content="No style profile to check", violations=[])

        # Deterministic checks: POV, tense, etc.
        expected_pov = style_profile.get("pov", "").lower()
        expected_tense = style_profile.get("tense", "").lower()

        if expected_pov == "third person" and " i " in f" {draft.lower()} " and "first person" not in expected_pov:
            # Very weak heuristic
            pass

        # Sentence length drift
        sentences = [s.strip() for s in draft.split(".") if s.strip()]
        if sentences:
            avg_len = sum(len(s.split()) for s in sentences) / len(sentences)
            canonical_len = style_profile.get("avg_sentence_length")
            if canonical_len and abs(avg_len - canonical_len) > canonical_len * 0.5:
                violations.append(
                    ValidationViolation(
                        type="style_drift",
                        severity="low",
                        message=f"Sentence length drift: {avg_len:.1f} vs canonical {canonical_len}",
                        evidence=f"avg_len={avg_len:.1f}",
                        confidence=0.6,
                    )
                )

        return AgentOutput(
            success=True,  # style drift is low severity, never blocks
            content="Style check complete",
            violations=violations,
            metadata={"avg_sentence_length": avg_len if sentences else 0},
        )
