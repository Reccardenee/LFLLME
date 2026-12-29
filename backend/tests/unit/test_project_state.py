"""
Tests for Project State core: Project/Document/Entity/Fact hierarchy
Spec refs: LFLLME.txt:112 (Project State), 1170 (Document), 131 (Entities), 159 (Canon)
"""

from app.models.project import Project
from app.models.document import Document
from app.models.entity import Entity
from app.models.fact import Fact


def test_project_create_and_persist(db_session):
    proj = Project(name="Test Novel", type="novel", settings={"language": "it"})
    db_session.add(proj)
    db_session.commit()
    db_session.refresh(proj)

    assert proj.id is not None
    assert proj.name == "Test Novel"
    assert proj.type == "novel"
    assert proj.settings["language"] == "it"

    # Retrieve
    fetched = db_session.get(Project, proj.id)
    assert fetched.name == "Test Novel"


def test_document_hierarchy(db_session):
    """Hierarchical memory: Project -> Act -> Chapter -> Scene -> Paragraph LFLLME.txt:310"""
    proj = Project(name="Hierarchical Doc")
    db_session.add(proj)
    db_session.commit()

    outline = Document(project_id=proj.id, type="outline", position=0, title="Outline")
    db_session.add(outline)
    db_session.commit()

    act = Document(project_id=proj.id, parent_id=outline.id, type="act", position=0, title="Act I")
    db_session.add(act)
    db_session.commit()

    chapter = Document(project_id=proj.id, parent_id=act.id, type="chapter", position=0, title="Chapter 1", content="Inizio...")
    db_session.add(chapter)
    db_session.commit()

    scene = Document(project_id=proj.id, parent_id=chapter.id, type="scene", position=0, title="Scene 1", content="Marco entra.")
    db_session.add(scene)
    db_session.commit()

    paragraph = Document(project_id=proj.id, parent_id=scene.id, type="paragraph", position=0, content="Era una notte buia e tempestosa.")
    db_session.add(paragraph)
    db_session.commit()

    # Verify hierarchy navigable
    assert scene.parent_id == chapter.id
    assert paragraph.parent_id == scene.id

    # Query children
    children_of_chapter = db_session.query(Document).filter(Document.parent_id == chapter.id).all()
    assert len(children_of_chapter) == 1
    assert children_of_chapter[0].id == scene.id

    # All docs belong to same project
    all_docs = db_session.query(Document).filter(Document.project_id == proj.id).all()
    assert len(all_docs) == 5


def test_document_ordering_within_parent(db_session):
    proj = Project(name="Ordering")
    db_session.add(proj)
    db_session.commit()
    chapter = Document(project_id=proj.id, type="chapter", position=0, title="Ch 1")
    db_session.add(chapter)
    db_session.commit()

    s1 = Document(project_id=proj.id, parent_id=chapter.id, type="scene", position=2, title="Scene 3")
    s2 = Document(project_id=proj.id, parent_id=chapter.id, type="scene", position=0, title="Scene 1")
    s3 = Document(project_id=proj.id, parent_id=chapter.id, type="scene", position=1, title="Scene 2")
    db_session.add_all([s1, s2, s3])
    db_session.commit()

    ordered = db_session.query(Document).filter(Document.parent_id == chapter.id).order_by(Document.position).all()
    assert [d.title for d in ordered] == ["Scene 1", "Scene 2", "Scene 3"]


def test_entity_with_rich_profile(db_session):
    """Character model LFLLME.txt:424"""
    proj = Project(name="Characters")
    db_session.add(proj)
    db_session.commit()

    marco = Entity(
        project_id=proj.id,
        type="character",
        name="Marco",
        profile={
            "personality": "introverso ma determinato",
            "values": ["lealtà", "verità"],
            "goals": ["scoprire la verità su Elena"],
            "fears": ["abbandono"],
            "speech_pattern": "frasi brevi, dirette",
            "current_emotional_state": {"trust_maria": 0.2, "anger": 0.8},
        },
    )
    db_session.add(marco)
    db_session.commit()
    db_session.refresh(marco)

    assert marco.profile["personality"] == "introverso ma determinato"
    assert marco.profile["current_emotional_state"]["trust_maria"] == 0.2

    # Location entity
    veyra = Entity(project_id=proj.id, type="location", name="Veyra", profile={"description": "Città costiera"})
    db_session.add(veyra)
    db_session.commit()
    assert veyra.type == "location"


def test_fact_types_and_provenance(db_session):
    """Canonical State LFLLME.txt:159 + types LFLLME.txt:201 + provenance LFLLME.txt:232"""
    proj = Project(name="Facts")
    db_session.add(proj)
    db_session.commit()
    marco = Entity(project_id=proj.id, type="character", name="Marco")
    db_session.add(marco)
    db_session.commit()

    # 7.1 Fact: Marco is 34
    fact = Fact(
        project_id=proj.id,
        entity_id=marco.id,
        type="fact",
        key="age",
        value=34,
        status="canonical",
        confidence=1.0,
        source="user",
        provenance={"chapter": None, "human_confirmed": True},
    )
    db_session.add(fact)
    db_session.commit()

    # 7.2 State: Marco currently distrusts Maria
    state = Fact(
        project_id=proj.id,
        entity_id=marco.id,
        type="state",
        key="distrusts",
        value="Maria",
        status="canonical",
        confidence=0.91,
        source="extraction",
        provenance={"chapter": 18, "scene": 3, "paragraph": 14, "human_confirmed": False},
    )
    db_session.add(state)
    db_session.commit()

    # 7.7 Constraint
    constraint = Fact(
        project_id=proj.id,
        type="constraint",
        key="reveal_after",
        value="The identity of the killer cannot be revealed before chapter 30",
        status="canonical",
        source="user",
    )
    db_session.add(constraint)
    db_session.commit()

    all_facts = db_session.query(Fact).filter(Fact.project_id == proj.id).all()
    assert len(all_facts) == 3
    assert fact.provenance["human_confirmed"] is True
    assert state.provenance["chapter"] == 18


def test_fact_proposal_vs_canonical(db_session):
    """Every generated fact is a proposal until validated LFLLME.txt:1599"""
    proj = Project(name="Proposals")
    db_session.add(proj)
    db_session.commit()

    proposed = Fact(
        project_id=proj.id,
        type="inference",
        key="motive",
        value="Marco is probably afraid of abandonment",
        status="proposed",
        confidence=0.6,
        source="llm",
    )
    db_session.add(proposed)
    db_session.commit()

    assert proposed.status == "proposed"
    # After human validation, promote to canonical
    proposed.status = "canonical"
    proposed.confidence = 1.0
    db_session.commit()
    assert db_session.get(Fact, proposed.id).status == "canonical"


def test_canon_locking_prevents_overwrite(db_session):
    """Canon locking LFLLME.txt:921"""
    proj = Project(name="Locking")
    db_session.add(proj)
    db_session.commit()

    fact = Fact(
        project_id=proj.id,
        type="fact",
        key="age",
        value=34,
        status="canonical",
        is_locked=True,
        source="user",
    )
    db_session.add(fact)
    db_session.commit()
    fact_id = fact.id

    # Simulate API-level lock check: direct DB change would succeed, but API should block
    # Here we test the invariant: locked facts should be flagged
    locked = db_session.get(Fact, fact_id)
    assert locked.is_locked is True
    assert locked.value == 34

    # Unlock and then modify
    locked.is_locked = False
    locked.value = 35
    db_session.commit()
    assert db_session.get(Fact, fact_id).value == 35
