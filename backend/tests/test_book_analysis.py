import asyncio
import json

from app.core.book_analysis import (
    _extract_json,
    _extract_or_repair,
    _largest_balanced_object,
    _real_llm,
    analyze_document,
)
from app.core.llm.gateway import LLMResponse
from app.models.book_analysis import BookAnalysis
from app.models.document import Document
from app.models.entity import Entity
from app.models.event import Event, EventType
from app.models.fact import Fact
from app.models.project import Project

OTRANTO_EXCERPT = (
    "Manfred, Prince of Otranto, had one son and one daughter. "
    "Conrad, the son, was deformed and sickly. Matilda, the daughter, "
    "was a most beautiful virgin. Manfred resolved to marry Isabella, "
    "the intended bride of his son, in the great hall of the castle."
)


class FakeAnalysisGateway:
    default_provider = "openrouter"

    def __init__(self):
        self.prompts = []

    async def generate_for_role(self, prompt, role, provider=None, system=None, **kwargs):
        self.prompts.append(prompt)
        data = {
            "summary": "Gothic opening centered on the Prince of Otranto and his family.",
            "entities": [{"name": "Manfred", "type": "character", "description": "Prince of Otranto", "evidence": "Manfred, Prince of Otranto", "confidence": 0.99}],
            "facts": [{"entity_name": "Manfred", "key": "title", "value": "Prince of Otranto", "type": "fact", "evidence": "Manfred, Prince of Otranto", "confidence": 0.99}],
            "relationships": [],
            "events": [],
            "style": {"pov": "third-person omniscient", "tense": "past"},
            "knowledge_boundaries": [],
        }
        return LLMResponse(content=json.dumps(data), model="fixture-analysis-model", provider="openrouter", actual_provider="openrouter", requested_provider="openrouter")


def _seed_project(db_session, source: str = OTRANTO_EXCERPT):
    project = Project(name="Otranto", type="novel", settings={})
    db_session.add(project)
    db_session.flush()
    chapter = Document(project_id=project.id, type="chapter", title="Chapter I", content=None, position=0)
    db_session.add(chapter)
    db_session.flush()
    db_session.add(Document(project_id=project.id, parent_id=chapter.id, type="paragraph", position=0, content=source))
    db_session.add(Document(project_id=project.id, parent_id=chapter.id, type="paragraph", position=1, content=source))
    db_session.commit()
    return project, chapter


def test_extract_json_tolerates_trailing_commas():
    text = '{"summary": "ok", "entities": [{"name": "Manfred",},],}'
    assert _extract_json(text)["entities"][0]["name"] == "Manfred"


def test_single_quoted_output_reaches_repair_and_succeeds():
    calls = {"n": 0}

    class RepairGateway(FakeAnalysisGateway):
        async def generate_for_role(self, prompt, role, provider=None, system=None, **kwargs):
            calls["n"] += 1
            return await super().generate_for_role(prompt, role, provider=provider, system=system, **kwargs)

    # Python-dict style with single quotes: char 1 is `'` — previously leaked
    # a raw JSONDecodeError and bypassed repair entirely.
    bad = "{'summary': 'Gothic opening', 'entities': [{'name': 'Manfred'}]}"
    result = asyncio.run(_extract_or_repair(RepairGateway(), "Analyze this", bad))
    assert result["entities"][0]["name"] == "Manfred"
    assert calls["n"] == 1


def test_extract_json_never_leaks_raw_decode_error():
    for bad in ("{'a': 1}", "Texto antes {\"a\": 1", "[1, 2,", ""):
        try:
            _extract_json(bad)
        except ValueError:
            continue
        except json.JSONDecodeError:
            raise AssertionError(f"raw JSONDecodeError leaked for {bad!r}")


def test_extract_json_handles_prose_wrapped_output():
    text = 'Here is the analysis:\n```json\n{"summary": "ok", "entities": []}\n```\nHope this helps.'
    assert _extract_json(text)["summary"] == "ok"


def test_largest_balanced_object_ignores_braces_in_strings():
    text = 'note {"a": "x { y", "b": 1} trailing {"c": 2}'
    obj = _largest_balanced_object(text)
    assert obj is not None
    assert json.loads(obj) == {"a": "x { y", "b": 1}


def test_extract_or_repair_asks_once_then_parses():
    calls = {"n": 0}

    class RepairGateway(FakeAnalysisGateway):
        async def generate_for_role(self, prompt, role, provider=None, system=None, **kwargs):
            calls["n"] += 1
            assert "Re-emit ONLY the JSON object" in prompt
            return await super().generate_for_role(prompt, role, provider=provider, system=system, **kwargs)

    result = asyncio.run(_extract_or_repair(RepairGateway(), "Analyze this", "not json at all, just prose"))
    assert result["entities"][0]["name"] == "Manfred"
    assert calls["n"] == 1


def test_extract_or_repair_raises_on_persistent_garbage():
    class GarbageGateway(FakeAnalysisGateway):
        async def generate_for_role(self, prompt, role, provider=None, system=None, **kwargs):
            return LLMResponse(content="still not json {{{", model="m",
                               provider="openrouter", actual_provider="openrouter",
                               requested_provider="openrouter")

    import pytest
    with pytest.raises(ValueError):
        asyncio.run(_extract_or_repair(GarbageGateway(), "Analyze this", "garbage ((( "))


def test_real_llm_falls_back_without_strict_json_on_400():
    seen = {}

    class StrictRejectingGateway(FakeAnalysisGateway):
        async def generate_for_role(self, prompt, role, provider=None, system=None, **kwargs):
            if "response_format" in kwargs:
                seen["strict_tried"] = True
                raise RuntimeError("Client error '400 Bad Request': response_format unsupported by model")
            seen["fallback"] = True
            return await super().generate_for_role(prompt, role, provider=provider, system=system, **kwargs)

    resp = asyncio.run(_real_llm(StrictRejectingGateway(), "Analyze this"))
    assert seen.get("strict_tried") and seen.get("fallback")
    assert "Manfred" in resp.content


def test_book_analysis_reads_selected_document_descendants(db_session):
    project, chapter = _seed_project(db_session)
    analysis = BookAnalysis(project_id=project.id, document_id=chapter.id, status="queued")
    db_session.add(analysis)
    db_session.commit()

    gateway = FakeAnalysisGateway()
    result = asyncio.run(analyze_document(db=db_session, gateway=gateway, analysis=analysis, document=chapter))
    joined = "\n".join(gateway.prompts)

    assert "Manfred, Prince of Otranto" in joined
    assert result.proposals["entities"][0]["name"] == "Manfred"
    assert result.proposals["facts"][0]["evidence"] == "Manfred, Prince of Otranto"


def test_book_analysis_respects_max_chunks(db_session):
    project, chapter = _seed_project(db_session, source="x" * 23000)
    analysis = BookAnalysis(project_id=project.id, document_id=chapter.id, status="queued")
    db_session.add(analysis)
    db_session.commit()
    try:
        asyncio.run(analyze_document(db=db_session, gateway=FakeAnalysisGateway(), analysis=analysis, document=chapter, max_chunks=1))
    except ValueError as exc:
        assert "max_chunks=1" in str(exc)
    else:
        raise AssertionError("expected ValueError for oversized source")


def _ready_analysis(db_session, project_id, document_id, proposals):
    analysis = BookAnalysis(
        project_id=project_id, document_id=document_id, status="ready_for_review",
        summary="review me", proposals=proposals, model="fixture", provider="openrouter",
    )
    db_session.add(analysis)
    db_session.commit()
    db_session.refresh(analysis)
    return analysis


def test_approve_happy_path_uses_valid_event_types(client, db_session):
    project, chapter = _seed_project(db_session)
    proposals = {
        "entities": [{"name": "Manfred", "type": "character", "description": "Prince", "evidence": "Manfred, Prince of Otranto", "confidence": 0.9}],
        "facts": [{"entity_name": "Manfred", "key": "title", "value": "Prince of Otranto", "type": "fact", "evidence": "Manfred, Prince of Otranto", "confidence": 0.9}],
        "relationships": [],
        "events": [{"label": "Betrothal planned", "timestamp": "chapter_1", "participants": ["Manfred"], "description": "Manfred plans a wedding", "evidence": "Manfred resolved to marry", "confidence": 0.7}],
        "style": {}, "knowledge_boundaries": [],
    }
    analysis = _ready_analysis(db_session, project.id, chapter.id, proposals)
    resp = client.post(
        f"/projects/{project.id}/book-analysis/{analysis.id}/approve",
        json={"entity_indexes": [0], "fact_indexes": [0], "relationship_indexes": [], "event_indexes": [0]},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["created"] == {"entities": 1, "facts": 1, "relationships": 0, "events": 1, "style": 0}
    fact = db_session.query(Fact).filter(Fact.project_id == project.id, Fact.key == "title").one()
    assert fact.status == "proposed"
    types = {e.type for e in db_session.query(Event).filter(Event.project_id == project.id).all()}
    assert "timeline.event_created" not in types
    assert types <= EventType.ALL


def test_approve_rejects_out_of_range_indexes(client, db_session):
    project, chapter = _seed_project(db_session)
    analysis = _ready_analysis(db_session, project.id, chapter.id, {"entities": [], "facts": [], "relationships": [], "events": []})
    resp = client.post(
        f"/projects/{project.id}/book-analysis/{analysis.id}/approve",
        json={"entity_indexes": [3], "fact_indexes": [], "relationship_indexes": [], "event_indexes": []},
    )
    assert resp.status_code == 422


def test_approve_rejects_locked_fact(client, db_session):
    project, chapter = _seed_project(db_session)
    ent = Entity(project_id=project.id, type="character", name="Manfred", profile={})
    db_session.add(ent)
    db_session.flush()
    db_session.add(Fact(project_id=project.id, entity_id=ent.id, type="fact", key="title",
                        value="Prince of Otranto", status="canonical", source="user", is_locked=True, provenance={}))
    db_session.commit()
    proposals = {
        "entities": [], "relationships": [], "events": [], "style": {}, "knowledge_boundaries": [],
        "facts": [{"entity_name": "Manfred", "key": "title", "value": "Usurper", "type": "fact", "evidence": "Manfred", "confidence": 0.5}],
    }
    analysis = _ready_analysis(db_session, project.id, chapter.id, proposals)
    resp = client.post(
        f"/projects/{project.id}/book-analysis/{analysis.id}/approve",
        json={"entity_indexes": [], "fact_indexes": [0], "relationship_indexes": [], "event_indexes": []},
    )
    assert resp.status_code == 422
    assert "Locked fact" in resp.text
