import hashlib
import logging
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel
from sqlalchemy.orm import Session
from app.db.deps import get_db
from app.models.generation_run import GenerationRun, GenerationRunStep
from app.schemas.generation_run import GenerationRunOut, GenerationRunStepOut
from app.models.fact import Fact
from app.models.entity import Entity
from app.models.event import Event
from app.models.document import Document
from app.models.document_revision import DocumentRevision, content_hash as doc_content_hash
from app.core.auth.deps import require_project_access
from app.core.document_edits import advance_document_head, target_document_id

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/generation_runs", tags=["generation_runs"])

class CommitRequest(BaseModel):
    selected_event_indexes: list[int] | None = None
    apply_draft: bool = True
    allow_flagged: bool = False


@router.get("", response_model=list[GenerationRunOut])
def list_runs(request: Request, project_id: str | None = None, db: Session = Depends(get_db)):
    if project_id:
        require_project_access(project_id, request, db)
    q = db.query(GenerationRun)
    if project_id:
        q = q.filter(GenerationRun.project_id == project_id)
    q = q.order_by(GenerationRun.started_at.desc())
    return q.limit(50).all()


@router.get("/{run_id}", response_model=GenerationRunOut)
def get_run(run_id: str, request: Request, db: Session = Depends(get_db)):
    run = db.get(GenerationRun, run_id)
    if not run:
        raise HTTPException(status_code=404, detail="GenerationRun not found")
    require_project_access(run.project_id, request, db)
    return run


@router.get("/{run_id}/steps", response_model=list[GenerationRunStepOut])
def get_run_steps(run_id: str, request: Request, db: Session = Depends(get_db)):
    run = db.get(GenerationRun, run_id)
    if not run:
        raise HTTPException(status_code=404, detail="GenerationRun not found")
    require_project_access(run.project_id, request, db)
    steps = db.query(GenerationRunStep).filter(GenerationRunStep.run_id == run_id).order_by(GenerationRunStep.step).all()
    return steps


@router.get("/{run_id}/trace", response_model=dict)
def get_run_trace(run_id: str, request: Request, db: Session = Depends(get_db)):
    """Observability trace: role, model, provider, tokens, latency, retrieval candidates, revision count in one record."""
    run = db.get(GenerationRun, run_id)
    if not run:
        raise HTTPException(status_code=404, detail="GenerationRun not found")
    require_project_access(run.project_id, request, db)
    steps = db.query(GenerationRunStep).filter(GenerationRunStep.run_id == run_id).order_by(GenerationRunStep.step).all()
    # Events linked via event_metadata.run_id (JSON) — filter in python for sqlite compat
    all_events = db.query(Event).filter(Event.project_id == run.project_id).all()
    trace_events = [e for e in all_events if (e.event_metadata or {}).get("run_id") == run_id]
    revisions = db.query(DocumentRevision).filter(DocumentRevision.generation_run_id == run_id).all()
    # Try to extract total latency from execution_log (stored via steps output or run.request)
    total_latency = None
    for s in steps:
        if isinstance(s.output, dict) and "total_latency_ms" in s.output:
            total_latency = s.output["total_latency_ms"]
            break
    if total_latency is None:
        # Fallback: check orchestrator log stored in steps (Writer etc) or run
        try:
            if isinstance(run.request, dict) and "execution_log" in run.request:
                for entry in run.request["execution_log"]:
                    if entry.get("total_latency_ms"):
                        total_latency = entry["total_latency_ms"]
                        break
        except Exception:
            pass
    return {
        "run": GenerationRunOut.model_validate(run).model_dump(),
        "steps": [GenerationRunStepOut.model_validate(s).model_dump() for s in steps],
        "events": [{"id": e.id, "type": e.type, "payload": e.payload, "event_metadata": e.event_metadata, "created_at": e.created_at.isoformat() if e.created_at else None} for e in trace_events],
        "revisions": [{"id": r.id, "document_id": r.document_id, "content_hash": r.content_hash, "created_at": r.created_at.isoformat() if r.created_at else None} for r in revisions],
        "revision_count": len(revisions),
        "event_count": len(trace_events),
        "retrieval_candidates": len(run.retrieval_snapshot or []),
        "token_usage": run.token_usage,
        "prompt_hash": run.prompt_hash,
        "model": run.model,
        "model_version": run.model_version,
        "total_latency_ms": total_latency,
    }


@router.post("/{run_id}/commit", response_model=GenerationRunOut)
def commit_run(run_id: str, request: Request, body: CommitRequest | None = None, db: Session = Depends(get_db), force: bool = Query(False, description="Force apply stale generation (advanced)")):
    """
    All-or-nothing commit for a GenerationRun's proposed_events (Phase B — P0).
    Validates entire batch against authoritative before state, then commits 0 or N Events atomically.
    Ignores LLM-provided before — recomputes authoritative_before server-side.
    Checks stale generation via input_state_version vs current state (409 STALE_GENERATION).
    """
    run = db.get(GenerationRun, run_id)
    if not run:
        raise HTTPException(status_code=404, detail="GenerationRun not found")
    require_project_access(run.project_id, request, db)
    if run.state_status in ("committed", "rejected", "committing"):
        raise HTTPException(status_code=409, detail=f"Run already {run.state_status}")
    if run.status != "validated":
        raise HTTPException(status_code=409, detail="Only completed generation runs can be committed")
    if run.draft_status == "revision_required" and not (body and body.allow_flagged):
        raise HTTPException(
            status_code=409,
            detail={"code": "REVISION_REQUIRED", "message": "Review the flagged draft before applying it."},
        )

    try:
        return _commit_pending_run(db, run, body, force)
    except Exception:
        db.rollback()
        raise


def _commit_pending_run(db: Session, run: GenerationRun, body: CommitRequest | None, force: bool):
    run_id = run.id
    # Atomic compare-and-swap to prevent double-commit race conditions
    rows_claimed = db.query(GenerationRun).filter(
        GenerationRun.id == run_id,
        GenerationRun.status == "validated",
        GenerationRun.state_status.notin_(["committed", "rejected", "committing"]),
    ).update({"state_status": "committing"}, synchronize_session=False)
    if rows_claimed == 0:
        raise HTTPException(status_code=409, detail=f"Run already {run.state_status or 'committing'}")
    db.flush()
    # Stale generation check: compare input_state_version to current state (Phase B — optimistic concurrency)
    if not force and run.input_state_version and run.input_state_version not in ("unknown", "e0", "e1", "e2", "e3", "e4") and "-" in run.input_state_version:
        event_count = db.query(Event).filter(Event.project_id == run.project_id).count()
        facts = db.query(Fact).filter(Fact.project_id == run.project_id).all()
        state_str = "|".join(sorted(f"{f.key}:{str(f.value)[:40]}" for f in facts))
        state_hash = hashlib.sha256(state_str.encode()).hexdigest()[:12] if state_str else "empty"
        current_version = f"e{event_count}-f{len(facts)}-{state_hash}"
        if run.input_state_version != current_version:
            raise HTTPException(
                status_code=409,
                detail={
                    "code": "STALE_GENERATION",
                    "message": "This draft was generated from an earlier version of your project. Review differences, regenerate, or force apply.",
                    "retryable": False,
                    "details": {"run_version": run.input_state_version, "current_version": current_version},
                },
            )

    proposal_request = run.request or {}
    doc_id = target_document_id(proposal_request)
    doc = None
    if doc_id and run.draft and (body is None or body.apply_draft):
        doc = db.get(Document, doc_id)
        if not doc or doc.project_id != run.project_id:
            raise HTTPException(status_code=404, detail="Target document not found in project")
        if (
            not force
            and "document_head_revision_id" in proposal_request
            and doc.head_revision_id != proposal_request["document_head_revision_id"]
        ):
            raise HTTPException(
                status_code=409,
                detail={"code": "STALE_DOCUMENT", "message": "The scene changed since this draft was generated."},
            )

    # Omitted selection means all events. An empty selection means prose only.
    errors: list[str] = []
    to_commit: list[dict] = []
    proposed_events = run.proposed_events or []
    selected = body.selected_event_indexes if body and body.selected_event_indexes is not None else list(range(len(proposed_events)))
    if any(i < 0 or i >= len(proposed_events) for i in selected):
        raise HTTPException(status_code=422, detail="selected_event_indexes contains an invalid index")
    if len(set(selected)) != len(selected):
        raise HTTPException(status_code=422, detail="selected_event_indexes contains duplicates")
    if body and not body.apply_draft and not selected:
        raise HTTPException(status_code=422, detail="Select at least one canon change to apply")
    proposed_events = [proposed_events[i] for i in selected]

    for ev in proposed_events:
        ev_type = ev.get("event_type") or ev.get("type") or "trust_changed"
        entity_ref = ev.get("entity_id") or ev.get("entity") or ev.get("entity_name")
        after = ev.get("after")
        if after is None:
            errors.append(f"Missing 'after' for {ev}")
            continue

        # Resolve entity_id and entity_name
        entity_id = None
        entity_name = None
        if entity_ref:
            # Try as id first
            ent = db.get(Entity, entity_ref)
            if ent:
                entity_id = ent.id
                entity_name = ent.name
            else:
                # Try by name
                ent2 = db.query(Entity).filter(Entity.project_id == run.project_id, Entity.name == entity_ref).first()
                if ent2:
                    entity_id = ent2.id
                    entity_name = ent2.name
                else:
                    # Keep as name for effect key, treat entity_ref as name
                    entity_id = entity_ref
                    entity_name = str(entity_ref)

        # Recompute authoritative_before
        # Look up existing fact by key if possible
        before = None
        lookup_key = None
        if "trust" in ev_type.lower():
            # Try trust_Maria style — use entity_name not raw uuid
            lookup_name = entity_name or entity_ref
            if lookup_name:
                # strip trust_ prefix if already present
                if str(lookup_name).startswith("trust_"):
                    lookup_key = str(lookup_name)
                else:
                    lookup_key = f"trust_{lookup_name}"
        elif ev.get("key"):
            lookup_key = ev["key"]

        if lookup_key:
            fact = db.query(Fact).filter(Fact.project_id == run.project_id, Fact.key == lookup_key).first()
            if fact:
                before = fact.value
                if fact.is_locked:
                    errors.append(f"Locked fact {lookup_key} cannot be changed")
                    continue
                # Also check premature reveal if fact is locked unknown? Already handled via is_locked

        # If no fact found, before remains None — that's okay (new state)
        # Validate after not violating numeric constraints etc. (simplified)
        # We will use WorldRule etc. — for now, just ensure after is not violating locked max_*
        # Already checked is_locked above

        to_commit.append({
            "event_type": ev_type.lower(),
            "entity_id": entity_id,
            "entity_ref": entity_ref,
            "entity_name": entity_name,
            "after": after,
            "before": before,
            "reason": ev.get("reason", ""),
            "evidence": ev.get("evidence", []),
            "original": ev,
        })

    if errors:
        run.state_status = "rejected"
        run.status = "rejected"
        # Store errors as warnings for UI
        run.warnings = (run.warnings or []) + [f"Commit rejected: {e}" for e in errors]
        db.commit()
        db.refresh(run)
        raise HTTPException(status_code=422, detail={"errors": errors, "run_id": run_id})

    # Atomically commit all events in one transaction — outer transaction owns commit
    try:
        for item in to_commit:
            # Create Event with effect key derived from entity/after
            # Effect key: e.g., trust_Maria or entity name (use resolved name, not raw uuid)
            eff_key = None
            effective_name = item.get("entity_name") or item.get("entity_ref")
            if "trust" in item["event_type"]:
                eff_key = f"trust_{effective_name}" if effective_name else "trust"
            elif item["original"].get("key"):
                eff_key = item["original"]["key"]
            else:
                eff_key = str(effective_name or item["event_type"])

            # Typed envelope (P0-A): payload.after only, server-derived before in metadata
            payload = {"after": item["after"], "reason": item["reason"], "evidence": item["evidence"]}
            # Derive aggregate_type/id for typed envelope
            if "trust" in item["event_type"]:
                aggregate_type = "relationship"
                aggregate_id = f"{effective_name}" if effective_name else item["entity_id"]
            elif "document" in item["event_type"]:
                aggregate_type = "document"
                aggregate_id = item["entity_id"] or eff_key
            elif "entity" in item["event_type"]:
                aggregate_type = "entity"
                aggregate_id = item["entity_id"] or eff_key
            else:
                # fact.* or style
                parts = item["event_type"].split(".")
                aggregate_type = parts[0] if len(parts) > 1 else "fact"
                aggregate_id = item["entity_id"] or eff_key

            # effects kept for compat (2 releases)
            effects = {eff_key: {"before": item["before"], "after": item["after"]}} if item["before"] is not None else {eff_key: item["after"]}

            ev = Event(
                project_id=run.project_id,
                type=item["event_type"],
                aggregate_type=aggregate_type,
                aggregate_id=str(aggregate_id) if aggregate_id else None,
                payload=payload,
                effects=effects,
                participants=[item["entity_id"]] if item["entity_id"] else [],
                event_metadata={
                    "run_id": run.id,
                    "reason": item["reason"],
                    "evidence": item["evidence"],
                    "authoritative_before": item["before"],
                },
            )
            db.add(ev)
            db.flush()
            # Project to facts immediately but without committing — outer transaction owns commit
            from app.core.transition import StateTransitionService

            StateTransitionService(db).apply_event(ev, commit=False)

        # DocumentRevision boundary — draft → revision on explicit commit (never silent overwrite)
        # Failure here must abort the entire transaction — no silent pass
        if doc and run.draft:
            rev = DocumentRevision(
                document_id=doc.id,
                project_id=run.project_id,
                parent_revision_id=doc.head_revision_id,
                content=run.draft,
                content_hash=doc_content_hash(run.draft),
                author="llm",
                generation_run_id=run.id,
                revision_metadata={"commit_run_id": run.id, "proposed_events": proposed_events},
            )
            if not advance_document_head(db, doc, rev):
                raise HTTPException(
                    status_code=409,
                    detail={"code": "STALE_DOCUMENT", "message": "The scene was edited while applying the draft."},
                )
            db.add(Event(
                project_id=run.project_id,
                type="document.edited",
                aggregate_type="document",
                aggregate_id=doc.id,
                payload={"revision_id": rev.id, "content_hash": rev.content_hash},
                effects={"document_content": {"after": run.draft[:200]}},
                participants=[],
                source_document_id=doc.id,
                event_metadata={"run_id": run.id, "revision_id": rev.id},
            ))

        # After all events + revision, mark committed and atomically commit
        run.state_status = "committed"
        run.status = "committed"
        db.commit()
        db.refresh(run)
        return run
    except HTTPException:
        raise
    except Exception as e:
        logger.warning("GenerationRun commit failed run_id=%s: %s", run_id, e, exc_info=True)
        db.rollback()
        run = db.get(GenerationRun, run_id)
        if run is not None:
            run.state_status = "rejected"
            run.status = "failed"
            run.warnings = (run.warnings or []) + [f"Commit failed: {e}"]
            db.commit()
            db.refresh(run)
        raise HTTPException(status_code=500, detail=f"Commit failed: {e}")
