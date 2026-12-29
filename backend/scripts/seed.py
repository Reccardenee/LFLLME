"""
Seed script for LFLLME — creates a demo novel project with canon, characters, docs, memories.
Run: python scripts/seed.py
"""

import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from app.db.session import get_engine, get_session_factory, Base
import app.models
from app.models.project import Project
from app.models.document import Document
from app.models.entity import Entity
from app.models.fact import Fact
from app.models.memory import MemoryChunk
from app.models.style import StyleProfile
from app.models.relationship import Relationship

def seed():
    engine = get_engine()
    Base.metadata.create_all(bind=engine)
    Session = get_session_factory(engine)
    db = Session()

    # Check if already seeded
    existing = db.query(Project).filter(Project.name == "Demo Novel").first()
    if existing:
        # Ensure relationships exist
        rel_count = db.query(Relationship).filter(Relationship.project_id == existing.id).count()
        if rel_count == 0:
            ents = {e.name: e.id for e in db.query(Entity).filter(Entity.project_id == existing.id).all()}
            if "Marco" in ents and "Maria" in ents and "Veyra" in ents:
                db.add_all([
                    Relationship(project_id=existing.id, source_entity_id=ents["Marco"], target_entity_id=ents["Maria"], relation="distrusts", valid_from="chapter_13"),
                    Relationship(project_id=existing.id, source_entity_id=ents["Maria"], target_entity_id=ents["Marco"], relation="mother_of", valid_from="chapter_1"),
                    Relationship(project_id=existing.id, source_entity_id=ents["Marco"], target_entity_id=ents["Veyra"], relation="lives_in", valid_from="chapter_1"),
                ])
                if "Elena" in ents:
                    db.add(Relationship(project_id=existing.id, source_entity_id=ents["Marco"], target_entity_id=ents["Elena"], relation="investigating", valid_from="chapter_1"))
                db.commit()
                print(f"Added missing relationships to existing project: {existing.id}")
        print(f"Demo project already exists: {existing.id}")
        db.close()
        return existing.id

    proj = Project(name="Demo Novel", type="novel", settings={"language": "it", "seeded": True})
    db.add(proj)
    db.commit()
    db.refresh(proj)
    print(f"Project: {proj.id}")

    # Documents hierarchy
    ch1 = Document(project_id=proj.id, type="chapter", position=0, title="Chapter 1 — The Letter", content="Marco entered the kitchen. The letter waited.")
    db.add(ch1)
    db.commit()
    sc1 = Document(project_id=proj.id, parent_id=ch1.id, type="scene", position=0, title="Scene 1 — Kitchen", content="Marco found the letter. He distrusted Maria.")
    sc2 = Document(project_id=proj.id, parent_id=ch1.id, type="scene", position=1, title="Scene 2 — Confrontation", content="Maria entered. Marco confronted her about Elena.")
    db.add_all([sc1, sc2])
    db.commit()

    # Entities
    marco = Entity(project_id=proj.id, type="character", name="Marco", profile={"personality": "introverso ma determinato", "goals": ["scoprire verità su Elena"], "current_emotional_state": {"trust_maria": 0.2}})
    maria = Entity(project_id=proj.id, type="character", name="Maria", profile={"role": "madre", "motive": "unknown"})
    elena = Entity(project_id=proj.id, type="character", name="Elena", profile={"status": "deceased", "day": 42})
    veyra = Entity(project_id=proj.id, type="location", name="Veyra", profile={"description": "Città costiera"})
    db.add_all([marco, maria, elena, veyra])
    db.commit()

    # Canonical facts
    facts = [
        Fact(project_id=proj.id, entity_id=marco.id, type="fact", key="age", value=34, status="canonical", source="user", is_locked=True),
        Fact(project_id=proj.id, entity_id=marco.id, type="state", key="distrusts", value="Maria", status="canonical", confidence=0.91, source="extraction", provenance={"chapter": 18, "scene": 3, "human_confirmed": False}),
        Fact(project_id=proj.id, type="rule", key="magic", value="Magic requires sacrifice", status="canonical"),
        Fact(project_id=proj.id, type="constraint", key="reveal_after", value="The identity of the killer cannot be revealed before chapter 30", status="canonical"),
        Fact(project_id=proj.id, type="fact", key="elena_death", value="day_42", status="canonical", provenance={"document_id": sc1.id}),
    ]
    db.add_all(facts)
    db.commit()

    # Relationships
    rels = [
        Relationship(project_id=proj.id, source_entity_id=marco.id, target_entity_id=maria.id, relation="distrusts", valid_from="chapter_13"),
        Relationship(project_id=proj.id, source_entity_id=maria.id, target_entity_id=marco.id, relation="mother_of", valid_from="chapter_1"),
        Relationship(project_id=proj.id, source_entity_id=marco.id, target_entity_id=veyra.id, relation="lives_in", valid_from="chapter_1"),
        Relationship(project_id=proj.id, source_entity_id=marco.id, target_entity_id=elena.id, relation="investigating", valid_from="chapter_1"),
    ]
    db.add_all(rels)
    db.commit()

    # Style
    style = StyleProfile(project_id=proj.id, profile={"pov": "close third", "tense": "past", "avg_sentence_length": 14.0}, examples=["He walked slowly. The letter waited."], metrics={"lexical_diversity": 0.72})
    db.add(style)
    db.commit()

    # Memories
    chunks = [
        MemoryChunk(project_id=proj.id, document_id=sc1.id, chapter_id=ch1.id, scene_id=sc1.id, type="episodic", content="Marco discovered the letter in the kitchen", entities=["Marco"], topics=["discovery"]),
        MemoryChunk(project_id=proj.id, document_id=sc2.id, chapter_id=ch1.id, scene_id=sc2.id, type="raw", content="Maria lives in Veyra and distrusts Marco", entities=["Maria", "Marco"]),
        MemoryChunk(project_id=proj.id, type="semantic", content="Marco distrusts Maria since chapter 13", entities=["Marco", "Maria"]),
    ]
    db.add_all(chunks)
    db.commit()

    print(f"Seeded project {proj.id} with {len(facts)} facts, {len(chunks)} memories")
    db.close()
    return proj.id

if __name__ == "__main__":
    seed()
