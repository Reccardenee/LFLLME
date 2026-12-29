from fastapi import APIRouter, Depends, HTTPException, BackgroundTasks, Header, Query, UploadFile, File, Request
from fastapi.responses import PlainTextResponse, JSONResponse
from sqlalchemy.orm import Session
from sqlalchemy import func
from app.db.deps import get_db
from app.models.project import Project
from app.models.document import Document
from app.models.entity import Entity
from app.models.fact import Fact
from pydantic import BaseModel
from typing import Optional
import hashlib
import logging

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/projects", tags=["export"])


def build_markdown(project: Project, docs: list[Document], entities: list[Entity], facts: list[Fact]) -> str:
    lines: list[str] = []
    lines.append(f"# {project.name}")
    lines.append(f"Type: {project.type}")
    lines.append("")
    # Build doc tree
    # Simple: sort docs by position and render hierarchy via parent_id
    by_parent: dict[str | None, list[Document]] = {}
    for d in docs:
        by_parent.setdefault(d.parent_id, []).append(d)
    for lst in by_parent.values():
        lst.sort(key=lambda x: x.position)

    def render(parent_id: str | None, depth: int = 0):
        for doc in by_parent.get(parent_id, []):
            prefix = "#" * min(6, depth + 2) if depth < 4 else "-"
            title = doc.title or doc.type.capitalize()
            lines.append(f"{prefix} {title}")
            if doc.content:
                lines.append(doc.content)
                lines.append("")
            render(doc.id, depth + 1)

    render(None, 0)
    lines.append("---")
    lines.append("## Entities")
    for e in entities:
        lines.append(f"- **{e.name}** ({e.type})")
    lines.append("")
    lines.append("## Canon Facts")
    for f in facts:
        if f.status == "canonical":
            lock = " 🔒" if f.is_locked else ""
            lines.append(f"- {f.key or f.type}: {f.value}{lock} (source: {f.source})")
    return "\n".join(lines)


@router.get("/{project_id}/export")
def export_project(project_id: str, request: Request, format: str = "json", db: Session = Depends(get_db)):
    """
    Export project as JSON or Markdown.
    ?format=json|md|markdown
    """
    from app.core.auth.deps import require_project_access
    require_project_access(project_id, request, db)
    proj = db.get(Project, project_id)
    if not proj:
        raise HTTPException(status_code=404, detail="Project not found")

    docs = db.query(Document).filter(Document.project_id == project_id).order_by(Document.position).all()
    ents = db.query(Entity).filter(Entity.project_id == project_id).all()
    facts = db.query(Fact).filter(Fact.project_id == project_id).all()

    fmt = format.lower()
    if fmt in ("md", "markdown"):
        md = build_markdown(proj, docs, ents, facts)
        return PlainTextResponse(content=md, media_type="text/markdown", headers={"Content-Disposition": f'attachment; filename="{proj.name}.md"'})
    elif fmt == "json":
        data = {
            "project": {"id": proj.id, "name": proj.name, "type": proj.type, "settings": proj.settings},
            "documents": [{"id": d.id, "type": d.type, "title": d.title, "content": d.content, "parent_id": d.parent_id, "position": d.position} for d in docs],
            "entities": [{"id": e.id, "name": e.name, "type": e.type, "profile": e.profile} for e in ents],
            "facts": [{"id": f.id, "type": f.type, "key": f.key, "value": f.value, "status": f.status, "is_locked": f.is_locked} for f in facts],
        }
        return JSONResponse(content=data, headers={"Content-Disposition": f'attachment; filename="{proj.name}.json"'})
    else:
        raise HTTPException(status_code=422, detail="format must be json or md")


class ImportPayload(BaseModel):
    documents: list[dict] = []
    entities: list[dict] = []
    facts: list[dict] = []
    overwrite: bool = False


@router.post("/{project_id}/import")
def import_project(project_id: str, payload: ImportPayload, request: Request, db: Session = Depends(get_db)):
    """
    Import JSON export into existing project. Creates docs/entities/facts.
    If overwrite=true, clears existing docs/entities/facts first (dangerous).
    """
    from app.core.auth.deps import require_project_access
    require_project_access(project_id, request, db)
    proj = db.get(Project, project_id)
    if not proj:
        raise HTTPException(status_code=404, detail="Project not found")

    if payload.overwrite:
        # Clear existing
        db.query(Document).filter(Document.project_id == project_id).delete()
        db.query(Entity).filter(Entity.project_id == project_id).delete()
        db.query(Fact).filter(Fact.project_id == project_id).delete()
        db.flush()

    created = {"documents": 0, "entities": 0, "facts": 0}
    # ID remapping for documents to preserve parent hierarchy
    id_map: dict[str, str] = {}
    new_docs: list[Document] = []
    old_parents: list[str | None] = []

    for doc in payload.documents:
        old_id = doc.get("id")
        old_parent = doc.get("parent_id")
        new_doc = Document(
            project_id=project_id,
            type=doc.get("type", "paragraph"),
            position=doc.get("position", 0),
            title=doc.get("title"),
            content=doc.get("content"),
            doc_metadata=doc.get("doc_metadata", {}),
            parent_id=None,  # remap after all ids known
        )
        db.add(new_doc)
        db.flush()
        if old_id:
            id_map[old_id] = new_doc.id
        new_docs.append(new_doc)
        old_parents.append(old_parent)
        created["documents"] += 1

    # Remap parent_id where old parent was part of import
    for new_doc, old_parent in zip(new_docs, old_parents):
        if old_parent and old_parent in id_map:
            new_doc.parent_id = id_map[old_parent]
        elif old_parent:
            # Parent not in import — keep original if it exists in DB and belongs to same project
            existing_parent = db.get(Document, old_parent)
            if existing_parent and existing_parent.project_id == project_id:
                new_doc.parent_id = old_parent
    db.flush()

    for ent in payload.entities:
        e = Entity(project_id=project_id, type=ent.get("type", "concept"), name=ent.get("name", "Unnamed"), profile=ent.get("profile", {}))
        db.add(e)
        created["entities"] += 1
    db.flush()

    for fact in payload.facts:
        f = Fact(
            project_id=project_id,
            type=fact.get("type", "fact"),
            key=fact.get("key"),
            value=fact.get("value"),
            status=fact.get("status", "proposed"),
            confidence=fact.get("confidence", 1.0),
            source=fact.get("source", "import"),
            is_locked=fact.get("is_locked", False),
            provenance=fact.get("provenance", {}),
        )
        db.add(f)
        created["facts"] += 1

    db.commit()
    return {"project_id": project_id, "created": created, "overwrite": payload.overwrite}


class ImportBookPayload(BaseModel):
    content: str
    title: str | None = None
    format: str = "txt"  # txt | md | auto
    create_chunks: bool = True
    chapter_title: str | None = None
    create_entities: bool = True
    create_facts: bool = True


async def execute_import_worker(run_id: str, project_id: str, content: str, title: str | None, fmt: str, create_chunks: bool, create_entities: bool, create_facts: bool, db: Session | None = None):
    """Background worker for source import — parse, index, and report progress via GenerationRun; it never fabricates canon."""
    import hashlib
    import re
    import datetime
    from app.db.session import get_engine, get_session_factory
    from app.core.ingestion import normalize_heading_structure
    from app.models.generation_run import GenerationRun, GenerationRunStep
    from app.models.memory import MemoryChunk
    from app.models.entity import Entity
    from app.models.fact import Fact
    from app.core.llm.gateway import LLMGateway
    from app.config import settings

    close_db = False
    if db is None:
        engine = get_engine()
        SessionLocal = get_session_factory(engine)
        db = SessionLocal()
        close_db = True
    try:
        run = db.get(GenerationRun, run_id)
        if not run:
            return
        run.status = "parsing"
        db.commit()
        # Normalize common chapter headings before creating the hierarchy.
        content = normalize_heading_structure(content, fmt)
        # Create chapter
        next_pos = db.query(func.max(Document.position)).filter(Document.project_id == project_id, Document.parent_id.is_(None)).scalar() or 0
        chapter_title = title or f"Imported {fmt.upper()} — {len(content)} chars"
        chapter = Document(project_id=project_id, type="chapter", position=next_pos + 1, title=chapter_title, content=None)
        db.add(chapter)
        db.flush()
        # Parse paragraphs/scenes (same as before but sequential)
        paragraphs: list[str] = []
        scene_map: list[tuple[str, str]] = []
        scene_docs: dict[str, Document] = {}
        if fmt in ("md", "docx", "pdf", "epub"):
            for line in content.split("\n"):
                stripped = line.strip()
                if stripped.startswith("# "):
                    continue
                elif stripped.startswith("## "):
                    t = stripped[3:].strip()
                    sc = Document(project_id=project_id, parent_id=chapter.id, type="scene", position=len(scene_docs), title=t)
                    db.add(sc)
                    db.flush()
                    scene_docs[t] = sc
            raw_paras = [p.strip() for p in content.split("\n\n") if p.strip()]
            raw_paras = [p for p in raw_paras if not p.strip().startswith("#")]
            paragraphs = raw_paras
            if not scene_docs:
                sc = Document(project_id=project_id, parent_id=chapter.id, type="scene", position=0, title="Scene 1 — Imported")
                db.add(sc)
                db.flush()
                scene_docs["default"] = sc
            # Track current scene for sequential mapping
            current_scene_id = next(iter(scene_docs.values())).id
            # Build title to id map
            title_to_id = {k: v.id for k, v in scene_docs.items()}
            # Walk blocks in order to assign nearest preceding ##
            blocks = [b.strip() for b in re.split(r"\r?\n\s*\r?\n", content) if b.strip()]
            scene_map = []
            for b in blocks:
                stripped = b.strip()
                if stripped.startswith("# "):
                    continue
                if stripped.startswith("## "):
                    t = stripped[3:].strip().split("\n")[0]
                    if t in title_to_id:
                        current_scene_id = title_to_id[t]
                    continue
                if stripped.startswith("#"):
                    continue
                scene_map.append((b, current_scene_id))
            # Fallback if scene_map empty (no blocks)
            if not scene_map:
                scene_map = [(p, current_scene_id) for p in paragraphs]
        else:
            paragraphs = [p.strip() for p in content.split("\n\n") if p.strip()]
            scene = Document(project_id=project_id, parent_id=chapter.id, type="scene", position=0, title="Scene 1 — Imported")
            db.add(scene)
            db.flush()
            scene_map = [(p, scene.id) for p in paragraphs]

        # Setup gateway for embeddings
        gateway = None
        if create_chunks:
            provider = settings.llm_default_provider
            if provider == "mock" and settings.openrouter_api_key:
                provider = "openrouter"
            gateway = LLMGateway(default_provider=provider, ollama_url=settings.ollama_base_url, openrouter_api_key=settings.openrouter_api_key, openrouter_base_url=settings.openrouter_base_url)

        total = len(scene_map)
        run.token_usage = {"embedded": 0, "total": total}
        db.commit()
        db.add(GenerationRunStep(run_id=run.id, step=0, agent="Parser", output={"paragraphs": total, "scenes": len(scene_docs)}, status="ok"))
        db.commit()

        created_docs = 0
        created_chunks = 0
        proposed_events: list[dict] = []

        # Importing a book must not make one embedding request per paragraph.
        # Otranto is 178 paragraphs; batch the requests to stay within provider
        # rate limits and make failures visible instead of silently dropping vectors.
        embeddings: list[list[float] | None] = [None] * len(scene_map)
        if create_chunks and gateway and scene_map:
            try:
                raw_embeddings = await gateway.embed_many(
                    [para for para, _ in scene_map],
                    batch_size=16,
                )
                if len(raw_embeddings) != len(scene_map):
                    raise RuntimeError(
                        f"Embedding provider returned {len(raw_embeddings)} vectors for {len(scene_map)} paragraphs"
                    )
                for idx, candidate in enumerate(raw_embeddings):
                    embeddings[idx] = candidate if len(candidate) not in (0, 8) else None
            except Exception as exc:
                raise RuntimeError(
                    f"Embedding/indexing failed after parsing {len(scene_map)} paragraphs: {exc}. "
                    "Retry the import or disable create_chunks if semantic indexing is not required."
                ) from exc

        for idx, (para, scene_id) in enumerate(scene_map):
            run.status = "embedding"
            db.commit()
            doc = Document(project_id=project_id, parent_id=scene_id, type="paragraph", position=idx, title=None, content=para)
            db.add(doc)
            db.flush()
            created_docs += 1
            # Embeddings were computed in bounded batches above.
            embedding = embeddings[idx] if create_chunks else None
            if create_chunks:
                entities = list({m.group(1) for m in re.finditer(r"\b([A-Z][a-z]{3,})\b", para)})[:5]
                chunk = MemoryChunk(
                    project_id=project_id,
                    document_id=doc.id,
                    chapter_id=chapter.id,
                    scene_id=scene_id,
                    type="episodic" if idx % 3 == 0 else "raw",
                    content=para,
                    embedding=embedding,
                    entities=entities,
                    topics=[para[:20]],
                    chunk_metadata={"imported_from": "import-book", "format": fmt, "run_id": run_id},
                )
                db.add(chunk)
                created_chunks += 1
            # Do not invent canon during ingestion. Imported source text is indexed only;
            # structured entities/facts require an explicit analysis step.
            # Progress
            run.token_usage = {"embedded": idx + 1, "total": total}
            db.flush()
            if (idx + 1) % 5 == 0 or idx + 1 == total:
                db.commit()
                db.add(GenerationRunStep(run_id=run.id, step=1, agent="Embedder", output={"done": idx + 1, "total": total, "percent": int((idx + 1) / total * 100) if total else 0}, status="ok"))
                db.commit()
        # Finalize
        run.proposed_events = proposed_events
        run.facts_used = []
        run.entities_used = []
        run.evidence = []
        run.warnings = []
        run.draft = f"Imported {title or 'book'}: {created_docs} paragraphs, {created_chunks} searchable chunks. No canon was inferred automatically."
        run.state_status = "no_changes"
        run.status = "validated"
        run.completed_at = datetime.datetime.now(datetime.timezone.utc)
        db.commit()
        db.add(GenerationRunStep(run_id=run.id, step=2, agent="Validator", output={"proposed": len(proposed_events)}, status="ok"))
        db.add(GenerationRunStep(run_id=run.id, step=3, agent="Orchestrator", output={"total_latency_ms": 0, "revision_count": 0}, status="ok"))
        db.commit()
        return {"chapter_id": chapter.id, "created_docs": created_docs, "created_chunks": created_chunks}
    except Exception as e:
        try:
            run = db.get(GenerationRun, run_id)
            if run:
                run.status = "failed"
                run.warnings = (run.warnings or []) + [f"Import failed: {e}"]
                db.commit()
        except Exception:
            pass
        raise
    finally:
        if close_db and db is not None:
            db.close()


@router.post("/{project_id}/import-file")
async def import_file(
    project_id: str,
    request: Request,
    file: UploadFile = File(...),
    background_tasks: BackgroundTasks = None,
    db: Session = Depends(get_db),
    sync: bool = Query(False, description="Run synchronously for small imports/tests"),
):
    """Upload TXT/Markdown/DOCX/PDF/EPUB/HTML/CSV, normalize it, and import as a project chapter."""
    from app.core.ingestion import parse_source
    from app.core.auth.deps import require_project_access, get_current_user_optional, require_workspace_membership
    proj = require_project_access(project_id, request, db)
    user = get_current_user_optional(request, db)
    if proj.workspace_id:
        if not user:
            raise HTTPException(status_code=401, detail="Not authenticated")
        require_workspace_membership(proj.workspace_id, user, db, min_role="editor")
    if not proj:
        raise HTTPException(status_code=404, detail="Project not found")
    raw = await file.read()
    if not raw:
        raise HTTPException(status_code=422, detail="Uploaded file is empty")
    try:
        parsed = parse_source(file.filename or "import.txt", raw, file.content_type)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:
        logger.warning("Failed to parse upload %s: %s", file.filename, exc, exc_info=True)
        raise HTTPException(status_code=422, detail=f"Could not parse {file.filename}: {exc}") from exc

    # Reuse the existing worker so all formats share the same hierarchy/indexing path.
    from app.models.generation_run import GenerationRun
    import datetime
    content_hash = hashlib.sha256(parsed.text.encode()).hexdigest()[:12]
    est_paras = len([p for p in parsed.text.split("\n\n") if p.strip()])
    run = GenerationRun(
        project_id=project_id,
        request={"task": "import_book", "content_hash": content_hash, "title": parsed.title, "format": parsed.format, "total_paragraphs": est_paras, "source_metadata": parsed.metadata},
        input_state_version="import-file", status="queued", draft_status="generated", state_status="no_changes",
        token_usage={"embedded": 0, "total": est_paras},
    )
    db.add(run); db.commit(); db.refresh(run)
    if sync:
        try:
            await execute_import_worker(run.id, project_id, parsed.text, parsed.title, parsed.format, True, True, True, db=db)
        except Exception as exc:
            db.refresh(run)
            raise HTTPException(status_code=502, detail={"run_id": run.id, "status": run.status, "error": str(exc)}) from exc
        db.refresh(run)
        chapter = db.query(Document).filter(Document.project_id == project_id, Document.type == "chapter").order_by(Document.created_at.desc()).first()
        return {"run_id": run.id, "status": run.status, "chapter_id": chapter.id if chapter else None, "created_docs": est_paras, "format": parsed.format, "metadata": parsed.metadata, "sync": True}
    if background_tasks is None:
        raise HTTPException(status_code=500, detail="Background task service unavailable")
    background_tasks.add_task(execute_import_worker, run.id, project_id, parsed.text, parsed.title, parsed.format, True, True, True)
    return {"run_id": run.id, "status": "queued", "total": est_paras, "format": parsed.format, "metadata": parsed.metadata}


@router.post("/{project_id}/import-book")
async def import_book(
    project_id: str,
    payload: ImportBookPayload,
    request: Request,
    db: Session = Depends(get_db),
    background_tasks: BackgroundTasks = None,
    sync: bool = Query(False, description="If true, run synchronously (default async for books)"),
    idempotency_key: str | None = Header(None, alias="Idempotency-Key"),
):
    """
    Import source content as chapter/scene/paragraph hierarchy + MemoryChunks with real embeddings.
    Agnostic to format: txt splits on \\n\\n, md parses #/## headings.
    Tests most of program: Document → Memory → Retrieval → Generation.
    Async by default (202 + run_id) with progress via GenerationRun polling (bar/cerchietto). Use ?sync=true for immediate (tests).
    Source content is indexed without fabricating entities or facts.
    """
    from app.core.auth.deps import require_project_access, get_current_user_optional, require_workspace_membership
    proj = require_project_access(project_id, request, db)
    user = get_current_user_optional(request, db)
    if proj.workspace_id:
        if not user:
            raise HTTPException(status_code=401, detail="Not authenticated")
        require_workspace_membership(proj.workspace_id, user, db, min_role="editor")
    if not payload.content or not payload.content.strip():
        raise HTTPException(status_code=422, detail="content is required")

    # Idempotency for import-book (content hash) — 24h per project like generate
    content_hash = hashlib.sha256(payload.content.encode()).hexdigest()[:12]
    if idempotency_key:
        from app.models.generation_run import GenerationRun
        import datetime

        cutoff = datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(hours=24)
        existing = (
            db.query(GenerationRun)
            .filter(
                GenerationRun.project_id == project_id,
                GenerationRun.idempotency_key == idempotency_key,
                GenerationRun.idempotency_created_at >= cutoff,
            )
            .first()
        )
        if existing:
            # Return cached run
            return {"run_id": existing.id, "status": existing.status, "chapter_id": None, "cached": True}

    # Create GenerationRun for progress tracking (reuse generation_runs table)
    from app.models.generation_run import GenerationRun
    import datetime

    fmt = payload.format.lower()
    if fmt == "auto":
        fmt = "md" if payload.content.lstrip().startswith("#") else "txt"
    # Estimate paragraphs for progress
    est_paras = len([p for p in payload.content.split("\n\n") if p.strip() and not p.strip().startswith("#")])
    run = GenerationRun(
        project_id=project_id,
        request={
            "task": "import_book",
            "content_hash": content_hash,
            "title": payload.title,
            "format": fmt,
            "total_paragraphs": est_paras,
            "create_chunks": payload.create_chunks,
            "create_entities": payload.create_entities,
            "create_facts": payload.create_facts,
        },
        input_state_version="import-book",
        status="queued",
        draft_status="generated",
        state_status="no_changes",
        idempotency_key=idempotency_key,
        idempotency_created_at=datetime.datetime.now(datetime.timezone.utc) if idempotency_key else None,
        token_usage={"embedded": 0, "total": est_paras},
    )
    db.add(run)
    db.commit()
    db.refresh(run)

    if sync:
        # Synchronous for tests / small imports
        try:
            await execute_import_worker(run.id, project_id, payload.content, payload.title, fmt, payload.create_chunks, payload.create_entities, payload.create_facts, db=db)
        except Exception as exc:
            db.refresh(run)
            raise HTTPException(status_code=502, detail={"run_id": run.id, "status": run.status, "error": str(exc)}) from exc
        db.refresh(run)
        # Fetch chapter_id from run if available
        chapter_id = None
        try:
            # Find chapter created by this run (latest chapter for project)
            chapter_id = db.query(Document.id).filter(Document.project_id == project_id, Document.type == "chapter").order_by(Document.created_at.desc()).first()
            if chapter_id:
                chapter_id = chapter_id[0]
        except Exception:
            pass
        return {"run_id": run.id, "status": run.status, "chapter_id": chapter_id, "created_docs": est_paras, "sync": True}
    else:
        # Async: enqueue via BackgroundTasks
        if background_tasks is not None:
            background_tasks.add_task(execute_import_worker, run.id, project_id, payload.content, payload.title, fmt, payload.create_chunks, payload.create_entities, payload.create_facts)
        else:
            # Fallback if no background_tasks (should not happen)
            await execute_import_worker(run.id, project_id, payload.content, payload.title, fmt, payload.create_chunks, payload.create_entities, payload.create_facts, db=db)
        return {"run_id": run.id, "status": "queued", "chapter_id": None, "total": est_paras}
