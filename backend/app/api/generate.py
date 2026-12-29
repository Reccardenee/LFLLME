import logging
from fastapi import APIRouter, Depends, BackgroundTasks, Header, HTTPException, Query, status, Response, Request
from pydantic import BaseModel
from sqlalchemy.orm import Session
import hashlib
import datetime
import json

logger = logging.getLogger(__name__)
from app.db.deps import get_db
from app.db.session import get_session_factory, get_engine
from app.core.agents.contracts import AgentInput
from app.core.agents.orchestrator import Orchestrator
from app.config import settings
from app.core.llm.gateway import KoboldCppProvider, LLMGateway
from app.core.compiler.service import ContextCompiler
from app.core.document_edits import target_document_id
from app.models.document import Document
from app.models.generation_run import GenerationRun, GenerationRunStep
from app.models.event import Event
from app.models.fact import Fact

router = APIRouter(prefix="/generate", tags=["generate"])


def _make_gateway() -> LLMGateway:
    """Build the configured gateway without silently changing providers.

    Mock is intentionally opt-in for tests/offline development. A real request
    must fail early with a configuration error rather than returning fabricated
    prose when a provider/key is missing.
    """
    provider = settings.llm_default_provider
    if provider == "openrouter" and not settings.openrouter_api_key:
        raise RuntimeError(
            "LLM_DEFAULT_PROVIDER=openrouter but OPENROUTER_API_KEY is missing. "
            "Set the key or explicitly choose LLM_DEFAULT_PROVIDER=ollama/mock."
        )
    if settings.env == "production" and provider == "mock":
        raise RuntimeError("LLM_DEFAULT_PROVIDER=mock is disabled in production.")
    return LLMGateway(
        default_provider=provider,  # type: ignore[arg-type]
        ollama_url=settings.ollama_base_url,
        openrouter_api_key=settings.openrouter_api_key,
        openrouter_base_url=settings.openrouter_base_url,
        ollama_chat_model=settings.ollama_chat_model,
        koboldcpp=KoboldCppProvider(
            settings.koboldcpp_base_url, settings.koboldcpp_model, settings.koboldcpp_context_limit
        ) if settings.koboldcpp_roles else None,
        koboldcpp_roles=tuple(settings.koboldcpp_roles.split(",")) if settings.koboldcpp_roles else (),
    )


class GenerateRequest(BaseModel):
    project_id: str
    task: str
    context: dict = {}
    max_iterations: int = 2


async def execute_generation_worker(
    run_id: str,
    project_id: str,
    task: str,
    context: dict,
    max_iterations: int,
    db: Session | None = None,
):
    """Worker logic for generation runs — domain-isolated from HTTP layer."""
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

        run.status = "writing"
        db.commit()

        gateway = _make_gateway()
        local_writer = gateway.uses_koboldcpp("writer") or gateway.uses_koboldcpp("revision")
        compiler = ContextCompiler(
            max_prompt_tokens=int(settings.koboldcpp_context_limit * 0.55) if local_writer else None
        )
        orchestrator = Orchestrator(db=db, gateway=gateway, compiler=compiler, max_iterations=max_iterations)
        inp = AgentInput(project_id=project_id, task=task, context=context)
        use_agentic = bool(context.get("use_agentic")) if isinstance(context, dict) else False

        result = await orchestrator.generate(inp, use_agentic=use_agentic)

        prompt_hash = hashlib.sha256(result.compiled_prompt.encode()).hexdigest()[:12] if result.compiled_prompt else None
        retrieval_snapshot = result.evidence or []

        run.prompt_hash = prompt_hash
        run.prompt_snapshot = result.compiled_prompt[:50000] if result.compiled_prompt else None
        run.retrieval_snapshot = retrieval_snapshot
        writer = next((log for log in reversed(result.execution_log) if log.get("agent") == "Writer"), {})
        run.model = writer.get("actual_provider") or gateway.default_provider
        run.model_version = writer.get("model")
        run.compiler_version = "compiler-v2-local-budget" if local_writer else "compiler-v2-24k"
        run.validator_version = "validators-v2-3layer"
        run.accepted = result.accepted
        run.iteration_count = result.iterations
        run.token_usage = {
            "prompt_tokens": writer.get("tokens_in") or len(result.compiled_prompt or "") // 4,
            "draft_tokens": writer.get("tokens_out") or len(result.draft or "") // 4,
        }
        run.proposed_events = result.proposed_events or []
        run.facts_used = result.facts_used or []
        run.entities_used = result.entities_used or []
        run.evidence = result.evidence or []
        run.warnings = result.warnings or []
        run.draft = result.draft or None
        run.draft_status = "accepted" if result.accepted else "revision_required"
        if result.proposed_events:
            run.state_status = "proposed"
        else:
            run.state_status = "no_changes"
        run.status = "validated"
        run.completed_at = datetime.datetime.now(datetime.timezone.utc)
        for idx, log in enumerate(result.execution_log or []):
            db.add(GenerationRunStep(
                run_id=run.id,
                step=idx,
                agent=str(log.get("agent", "unknown")),
                input_hash=hashlib.sha256(str(log).encode()).hexdigest()[:8],
                output=log,
                duration_ms=log.get("duration_ms"),
                tokens={key: log[key] for key in ("tokens_in", "tokens_out") if log.get(key) is not None},
                status="ok",
            ))
        db.commit()

        return result
    except Exception as e:
        if run:
            run.status = "failed"
            run.warnings = (run.warnings or []) + [f"Execution failed: {e}"]
            db.commit()
        raise
    finally:
        if close_db and db is not None:
            db.close()


@router.post("")
async def generate(
    payload: GenerateRequest,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
    background_tasks: BackgroundTasks = None,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    sync: bool = Query(default=True),
):
    from app.core.auth.deps import require_project_access
    require_project_access(payload.project_id, request, db)

    # Idempotency 24h per project (P0-C)
    request_hash = hashlib.sha256(
        json.dumps(
            {"task": payload.task, "context": payload.context, "max_iterations": payload.max_iterations},
            sort_keys=True,
        ).encode()
    ).hexdigest()[:12]

    if idempotency_key:
        cutoff = datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(hours=24)
        existing = (
            db.query(GenerationRun)
            .filter(
                GenerationRun.project_id == payload.project_id,
                GenerationRun.idempotency_key == idempotency_key,
                GenerationRun.idempotency_created_at != None,
                GenerationRun.idempotency_created_at >= cutoff,
            )
            .order_by(GenerationRun.started_at.desc())
            .first()
        )
        if existing:
            existing_hash = existing.request.get("hash") if isinstance(existing.request, dict) else None
            if existing_hash and existing_hash != request_hash:
                raise HTTPException(
                    status_code=409,
                    detail=f"Idempotency-Key {idempotency_key} already used with different request",
                )
            if existing_hash == request_hash or not existing_hash:
                return {
                    "draft": existing.draft,
                    "scene_plan": {},
                    "accepted": existing.accepted,
                    "iterations": existing.iteration_count,
                    "validations": [],
                    "execution_log": [],
                    "compiled_prompt_preview": (existing.prompt_snapshot or "")[:500] if existing.prompt_snapshot else "",
                    "proposed_events": existing.proposed_events or [],
                    "facts_used": existing.facts_used or [],
                    "entities_used": existing.entities_used or [],
                    "evidence": existing.evidence or [],
                    "warnings": existing.warnings or [],
                    "run_id": existing.id,
                    "state_status": existing.state_status,
                    "draft_status": existing.draft_status,
                    "input_state_version": existing.input_state_version,
                    "prompt_hash": existing.prompt_hash,
                }

    # Create GenerationRun with snapshot metadata
    try:
        event_count = db.query(Event).filter(Event.project_id == payload.project_id).count()
        facts = db.query(Fact).filter(Fact.project_id == payload.project_id).all()
        state_str = "|".join(sorted(f"{f.key}:{str(f.value)[:40]}" for f in facts))
        state_hash = hashlib.sha256(state_str.encode()).hexdigest()[:12] if state_str else "empty"
        input_state_version = f"e{event_count}-f{len(facts)}-{state_hash}"
    except Exception:
        event_count = 0
        state_hash = "unknown"
        input_state_version = "unknown"

    document_id = target_document_id({"context": payload.context})
    document_snapshot = {}
    if document_id:
        document = db.get(Document, document_id)
        if not document or document.project_id != payload.project_id:
            raise HTTPException(status_code=404, detail="Target document not found in project")
        document_snapshot["document_head_revision_id"] = document.head_revision_id

    run = GenerationRun(
        project_id=payload.project_id,
        request={
            "task": payload.task,
            "context": payload.context,
            "max_iterations": payload.max_iterations,
            "hash": request_hash,
            **document_snapshot,
        },
        input_state_version=input_state_version,
        state_hash=state_hash,
        status="queued",
        draft_status="generated",
        state_status="no_changes",
        idempotency_key=idempotency_key,
        idempotency_created_at=datetime.datetime.now(datetime.timezone.utc) if idempotency_key else None,
    )
    db.add(run)
    db.commit()
    db.refresh(run)

    # Async vs Sync path
    if not sync:
        if background_tasks:
            background_tasks.add_task(
                execute_generation_worker,
                run.id,
                payload.project_id,
                payload.task,
                payload.context,
                payload.max_iterations,
            )
        response.status_code = status.HTTP_202_ACCEPTED
        return {
            "run_id": run.id,
            "status": "queued",
            "draft_status": "generated",
            "state_status": "no_changes",
            "input_state_version": run.input_state_version,
            "prompt_hash": None,
        }

    # Sync path (default)
    try:
        result = await execute_generation_worker(
            run.id,
            payload.project_id,
            payload.task,
            payload.context,
            payload.max_iterations,
            db=db,
        )
    except RuntimeError as exc:
        db.refresh(run)
        raise HTTPException(status_code=503, detail={"run_id": run.id, "status": run.status, "error": str(exc)}) from exc
    except Exception as exc:
        db.refresh(run)
        raise HTTPException(status_code=502, detail={"run_id": run.id, "status": run.status, "error": str(exc)}) from exc
    db.refresh(run)

    return {
        "draft": result.draft,
        "scene_plan": result.scene_plan,
        "accepted": result.accepted,
        "iterations": result.iterations,
        "validations": [
            {
                "success": v.success,
                "violations": [viol.__dict__ for viol in v.violations],
                "content": v.content,
                "metadata": getattr(v, "metadata", {}),
            }
            for v in result.validations
        ],
        "execution_log": result.execution_log,
        "compiled_prompt_preview": result.compiled_prompt[:500],
        "proposed_events": result.proposed_events,
        "facts_used": result.facts_used,
        "entities_used": result.entities_used,
        "evidence": result.evidence,
        "warnings": result.warnings,
        "run_id": run.id,
        "state_status": run.state_status,
        "draft_status": run.draft_status,
        "input_state_version": run.input_state_version,
        "prompt_hash": run.prompt_hash,
    }
