"""
Tests for Validators: Continuity, Character, Style
Refs: LFLLME.txt:798, 494, 535, 921
"""

from app.models.project import Project
from app.models.entity import Entity
from app.models.fact import Fact
from app.core.agents.contracts import AgentInput
from app.core.agents.validators import ContinuityValidator, CharacterValidator, StyleValidator


def test_continuity_no_violation_when_consistent(db_session):
    proj = Project(name="Cont")
    db_session.add(proj)
    db_session.commit()
    marco = Entity(project_id=proj.id, type="character", name="Marco")
    db_session.add(marco)
    db_session.commit()

    fact = Fact(project_id=proj.id, entity_id=marco.id, type="fact", key="age", value=34, status="canonical", source="user")
    db_session.add(fact)
    db_session.commit()

    v = ContinuityValidator(db_session)
    # Draft correctly mentions 34
    out = v.validate(AgentInput(project_id=proj.id, task="write", context={}), draft="Marco, 34 years old, walked in.")
    high = [x for x in out.violations if x.severity == "high"]
    assert len(high) == 0
    assert out.success is True


def test_continuity_detects_age_contradiction(db_session):
    proj = Project(name="Cont2")
    db_session.add(proj)
    db_session.commit()
    marco = Entity(project_id=proj.id, type="character", name="Marco")
    db_session.add(marco)
    db_session.commit()
    fact = Fact(project_id=proj.id, entity_id=marco.id, type="fact", key="age", value=34, status="canonical")
    db_session.add(fact)
    db_session.commit()

    v = ContinuityValidator(db_session)
    # Draft contradicts: says 27
    out = v.validate(AgentInput(project_id=proj.id, task="write", context={}), draft="Marco is 27 years old and feels young.")
    high = [x for x in out.violations if x.severity == "high"]
    assert len(high) == 1
    assert high[0].type == "canonical_contradiction"
    assert "34" in high[0].evidence
    assert out.success is False


def test_continuity_ignores_proposed_facts(db_session):
    """Only canonical facts should be checked; proposed should not trigger."""
    proj = Project(name="ProposedIgnore")
    db_session.add(proj)
    db_session.commit()
    marco = Entity(project_id=proj.id, type="character", name="Marco")
    db_session.add(marco)
    db_session.commit()

    fact = Fact(project_id=proj.id, entity_id=marco.id, type="fact", key="age", value=34, status="proposed")
    db_session.add(fact)
    db_session.commit()

    v = ContinuityValidator(db_session)
    out = v.validate(AgentInput(project_id=proj.id, task="write", context={}), draft="Marco is 27 years old.")
    high = [x for x in out.violations if x.severity == "high"]
    assert len(high) == 0  # proposed not checked


def test_continuity_no_facts_no_violation(db_session):
    proj = Project(name="NoFacts")
    db_session.add(proj)
    db_session.commit()
    v = ContinuityValidator(db_session)
    out = v.validate(AgentInput(project_id=proj.id, task="write", context={}), draft="Anything goes.")
    assert out.success is True
    assert len(out.violations) == 0
    assert out.metadata["facts_checked"] == 0


def test_character_knowledge_violation(db_session):
    proj = Project(name="CharKnow")
    db_session.add(proj)
    db_session.commit()

    v = CharacterValidator(db_session)
    inp = AgentInput(
        project_id=proj.id,
        task="write",
        context={
            "character_state": {
                "Marco": {"lacks_knowledge": ["Elena's death truth", "the letter contents"]}
            }
        },
    )
    # Draft where Marco knows something he shouldn't
    out = v.validate(inp, draft="Marco knew about Elena's death truth and confronted Maria.")
    high = [x for x in out.violations if x.severity == "high"]
    assert len(high) >= 1
    assert high[0].type == "character_knowledge_violation"
    assert "Marco" in high[0].message


def test_character_no_violation_when_ignorant_not_mentioned(db_session):
    proj = Project(name="CharOK")
    db_session.add(proj)
    db_session.commit()
    v = CharacterValidator(db_session)
    inp = AgentInput(
        project_id=proj.id,
        task="write",
        context={"character_state": {"Marco": {"lacks_knowledge": ["Elena's death truth"]}}},
    )
    out = v.validate(inp, draft="Marco walked silently, unaware of what was to come.")
    assert len([x for x in out.violations if x.severity == "high"]) == 0
    assert out.success is True


def test_style_validator_drift_detection(db_session):
    proj = Project(name="Style")
    db_session.add(proj)
    db_session.commit()
    v = StyleValidator()

    # Canonical avg 10 words per sentence, draft has 30 -> drift low severity
    profile = {"avg_sentence_length": 10, "pov": "third person", "tense": "past"}
    long_sentence = " ".join(["word"] * 30) + "."
    draft = f"{long_sentence} {long_sentence} {long_sentence}"
    out = v.validate(AgentInput(project_id=proj.id, task="write", context={"style_profile": profile}), draft=draft)
    # Style drift is low severity, never blocks
    assert out.success is True
    drift = [x for x in out.violations if x.type == "style_drift"]
    assert len(drift) == 1
    assert drift[0].severity == "low"


def test_style_validator_no_profile_passes(db_session):
    proj = Project(name="StyleNoProfile")
    db_session.add(proj)
    db_session.commit()
    v = StyleValidator()
    out = v.validate(AgentInput(project_id=proj.id, task="write", context={}), draft="Any style is fine.")
    assert out.success is True
    assert len(out.violations) == 0


def test_style_validator_short_sentences_no_drift(db_session):
    proj = Project(name="StyleShort")
    db_session.add(proj)
    db_session.commit()
    v = StyleValidator()
    # Draft avg ~2.3 words/sentence; canonical close to that -> no drift
    profile = {"avg_sentence_length": 2.5}
    draft = "He walked. She followed. It was night."
    out = v.validate(AgentInput(project_id=proj.id, task="write", context={"style_profile": profile}), draft=draft)
    drift = [x for x in out.violations if x.type == "style_drift"]
    assert len(drift) == 0
