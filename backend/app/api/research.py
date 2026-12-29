from fastapi import APIRouter, Depends, Request, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session
from app.db.deps import get_db
from app.core.agents.research import ResearchAgent
from app.api.generate import _make_gateway

router = APIRouter(prefix="/research", tags=["research"])


class ResearchRequest(BaseModel):
    project_id: str
    query: str
    top_k: int = 3


@router.post("")
async def research(payload: ResearchRequest, request: Request, db: Session = Depends(get_db)):
    from app.core.auth.deps import require_project_access
    require_project_access(payload.project_id, request, db)
    try:
        agent = ResearchAgent(db=db, gateway=_make_gateway())
        result = await agent.research(project_id=payload.project_id, query=payload.query, top_k=payload.top_k)
    except HTTPException:
        raise
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return {
        "query": result.query,
        "findings": result.findings,
        "facts_created": result.facts_created,
        "count": len(result.findings),
    }


@router.get("")
def list_research_facts(project_id: str, request: Request, db: Session = Depends(get_db)):
    from app.core.auth.deps import require_project_access
    require_project_access(project_id, request, db)
    from app.models.fact import Fact
    facts = db.query(Fact).filter(Fact.project_id == project_id, Fact.source == "research_agent").all()
    return [{"id": f.id, "key": f.key, "value": f.value, "status": f.status, "provenance": f.provenance} for f in facts]
