"""
Tests for D Domain modes: Worldbuilding LFLLME.txt:986 + Paper citation LFLLME.txt:962
"""

from app.models.project import Project
from app.models.entity import Entity
from app.models.fact import Fact
from app.core.agents.contracts import AgentInput
from app.core.agents.validators import WorldRuleValidator, CitationValidator


def test_world_rule_teleport_violation(db_session):
    proj = Project(name="World")
    db_session.add(proj)
    db_session.commit()

    # Rule: teleport requires line-of-sight
    rule = Fact(project_id=proj.id, type="rule", key="teleport", value="Teleportation requires line-of-sight.", status="canonical")
    db_session.add(rule)
    db_session.commit()

    v = WorldRuleValidator(db_session)
    # Valid: no teleport
    out_ok = v.validate(AgentInput(project_id=proj.id, task="x", context={}), draft="Marco walked through the market.")
    assert len([x for x in out_ok.violations if x.severity == "high"]) == 0

    # Violation: teleport through mountain
    out_bad = v.validate(AgentInput(project_id=proj.id, task="x", context={}), draft="Marco teleported through a mountain to reach Veyra.")
    high = [x for x in out_bad.violations if x.severity == "high"]
    assert len(high) == 1
    assert high[0].type == "world_rule_violation"
    assert "Teleportation" in high[0].message


def test_world_rule_magic_requires_sacrifice(db_session):
    proj = Project(name="Magic")
    db_session.add(proj)
    db_session.commit()

    rule = Fact(project_id=proj.id, type="rule", key="magic", value="Magic requires physical sacrifice.", status="canonical")
    db_session.add(rule)
    db_session.commit()

    v = WorldRuleValidator(db_session)
    out_ok = v.validate(AgentInput(project_id=proj.id, task="x", context={}), draft="She cast magic and offered her blood as sacrifice.")
    assert len([x for x in out_ok.violations if x.severity == "high"]) == 0

    out_bad = v.validate(AgentInput(project_id=proj.id, task="x", context={}), draft="She cast magic without sacrifice and it worked.")
    high = [x for x in out_bad.violations if x.severity == "high"]
    assert len(high) == 1


def test_world_rule_no_rules_no_violation(db_session):
    proj = Project(name="NoRules")
    db_session.add(proj)
    db_session.commit()
    v = WorldRuleValidator(db_session)
    out = v.validate(AgentInput(project_id=proj.id, task="x", context={}), draft="Anything teleports")
    assert len(out.violations) == 0
    assert out.metadata["rules_checked"] == 0


def test_world_rule_max_numeric(db_session):
    proj = Project(name="MaxRule")
    db_session.add(proj)
    db_session.commit()
    rule = Fact(project_id=proj.id, type="rule", key="max_speed", value=100, status="canonical")
    db_session.add(rule)
    db_session.commit()

    v = WorldRuleValidator(db_session)
    out_ok = v.validate(AgentInput(project_id=proj.id, task="x", context={}), draft="The car max_speed is 90 on this road.")
    # Should not flag 90 < 100
    assert len([x for x in out_ok.violations if x.type == "world_rule_violation"]) == 0

    out_bad = v.validate(AgentInput(project_id=proj.id, task="x", context={}), draft="The car reached max_speed 200 despite limit.")
    viol = [x for x in out_bad.violations if x.type == "world_rule_violation"]
    assert len(viol) == 1
    assert viol[0].severity == "medium"


def test_citation_claim_without_source(db_session):
    proj = Project(name="Citation")
    db_session.add(proj)
    db_session.commit()

    # Canonical claim without provenance source
    claim = Fact(project_id=proj.id, type="claim", key="finding", value="Our results show X improves Y", status="canonical", provenance={})
    db_session.add(claim)
    db_session.commit()

    v = CitationValidator(db_session)
    out = v.validate(AgentInput(project_id=proj.id, task="x", context={}), draft="We did some work.")
    # Should flag the claim in DB, regardless of draft
    assert len([x for x in out.violations if x.type == "citation_missing"]) >= 1
    assert any("has no source" in x.message for x in out.violations)


def test_citation_draft_claim_without_citation(db_session):
    proj = Project(name="CiteDraft")
    db_session.add(proj)
    db_session.commit()

    v = CitationValidator(db_session)
    # Draft with claim indicator but no citation
    out_bad = v.validate(AgentInput(project_id=proj.id, task="x", context={}), draft="Our results show that the method is superior.")
    assert any(v.type == "citation_missing" for v in out_bad.violations)

    # Draft with claim + citation should not flag draft part
    out_ok = v.validate(AgentInput(project_id=proj.id, task="x", context={}), draft="Our results show X is good [Smith et al. 2023].")
    # The DB has no claims, so only draft heuristic; this one has citation, so 0
    assert len([x for x in out_ok.violations if "Claim without citation" in x.message]) == 0


def test_citation_with_source_no_violation(db_session):
    proj = Project(name="CiteOK")
    db_session.add(proj)
    db_session.commit()
    claim = Fact(project_id=proj.id, type="claim", key="k", value="Claim", status="canonical", provenance={"source": "doi:123", "source_document_id": "doc1"})
    db_session.add(claim)
    db_session.commit()

    v = CitationValidator(db_session)
    out = v.validate(AgentInput(project_id=proj.id, task="x", context={}), draft="Normal text without claim indicators.")
    assert len(out.violations) == 0
