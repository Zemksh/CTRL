from fastapi import FastAPI, HTTPException, Request, Response, status
from .database import Base, engine, SessionLocal
from .models import Agent, CaptureSession
from .schemas import (
    AgentCreate,
    AgentResponse,
    AgentUpdate,
    CaptureSessionCreate,
    CaptureSessionResponse,
    CaptureConsentIn,
    CaptureSessionStopIn
)
from .normalizer import normalize_and_ingest
from sqlalchemy import select
from sqlalchemy.orm import Session
import uvicorn
from uuid import UUID
from datetime import datetime, timedelta, timezone

Base.metadata.create_all(bind=engine)
app = FastAPI()


def utc_now_naive() -> datetime:
    """Return UTC without tzinfo for compatibility with SQLite DateTime."""
    return datetime.now(timezone.utc).replace(tzinfo=None)

@app.get("/health")
async def health():
    return {'status':'healthy'}



@app.post("/agents/", response_model=AgentResponse)
async def add(data:AgentCreate):
    with SessionLocal() as db:
        agent = Agent(
            name=data.name,
            description=data.description,
            framework=data.framework
        )

        db.add(agent)
        db.commit()
        db.refresh(agent)
        return agent



@app.get("/agents", response_model = list[AgentResponse])
def agents():
    with SessionLocal() as db:
        query = select(Agent)
        agents = db.scalars(query).all()
    return agents

    

def get_agent_or_404(db: Session, agent_id: UUID) -> Agent:
    agent = db.get(Agent, agent_id)
    if agent is None:
        raise HTTPException(status_code=404, detail="Agent not found")
    return agent


@app.get("/agents/{agent_id}", response_model=AgentResponse)
def get_agent(agent_id: UUID):
    with SessionLocal() as db:
        return get_agent_or_404(db, agent_id)


@app.patch("/agents/{agent_id}", response_model=AgentResponse)
def update_agent(agent_id: UUID, data: AgentUpdate):
    with SessionLocal() as db:
        agent = get_agent_or_404(db, agent_id)
        for field, value in data.items():
            setattr(agent, field, value)
        db.commit()
        db.refresh(agent)
        return agent


@app.delete("/agents/{agent_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_agent(agent_id: UUID) -> Response:
    with SessionLocal() as db:
        agent = get_agent_or_404(db, agent_id)
        db.delete(agent)
        db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@app.post("/runs")
def create_run(data: dict):
    print(data)
    return {"status": "received"}


@app.post(
    "/telemetry/capture-sessions",
    response_model=CaptureSessionResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_capture_session(data: CaptureSessionCreate):
    now = utc_now_naive()
    expires_at = now + timedelta(seconds=data.expires_in_seconds)

    with SessionLocal() as db:
        existing = db.scalar(
            select(CaptureSession).where(
                CaptureSession.root_thread_id == data.root_thread_id,
                CaptureSession.status.in_(["pending", "active"]),
                CaptureSession.expires_at > now,
            )
        )
        if existing is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="A pending or active capture session already exists for this root thread",
            )

        session = CaptureSession(
            root_thread_id=data.root_thread_id,
            status="pending",
            consent_status="pending",
            created_at=now,
            expires_at=expires_at,
        )
        db.add(session)
        db.commit()
        db.refresh(session)
        return session

@app.post(
    "/telemetry/capture-sessions/{session_id}/consent",
    response_model=CaptureSessionResponse,
)
def set_capture_consent(session_id: UUID, data: CaptureConsentIn):
    now = utc_now_naive()

    with SessionLocal() as db:
        session = db.scalar(
            select(CaptureSession).where(CaptureSession.session_id == session_id)
        )
        if session is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Capture session not found",
            )

        if session.status in ["stopped", "expired", "failed"]:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Capture session is already {session.status}",
            )

        if session.expires_at <= now:
            session.status = "expired"
            session.stopped_at = now
            db.commit()
            raise HTTPException(
                status_code=status.HTTP_410_GONE,
                detail="Capture session has expired",
            )

        session.consent_status = data.consent_status
        if data.consent_status == "declined":
            session.status = "stopped"
            session.stopped_at = now

        db.commit()
        db.refresh(session)
        return session

@app.post("/telemetry/capture-sessions/{session_id}/start",response_model=CaptureSessionResponse)
def start_session(session_id: UUID):
    now = utc_now_naive()
    with SessionLocal() as db:
        session = db.scalar(
                    select(CaptureSession).where(CaptureSession.session_id == session_id)
                )
        if not session:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Session doesnt exist"
            )
        if session.consent_status != "approved":
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Capture session consent has not been approved",
            )
        if session.expires_at <= now:
            session.status = "expired"
            session.stopped_at = now
            db.commit()
            raise HTTPException(
            status_code=410,
            detail="Capture session has expired",
        )
        if session.status != "pending":
            raise HTTPException(
            status_code=409,
            detail=f"Capture session is already {session.status}",
        )
        session.status = 'active'
        session.started_at = now
        db.commit()
        db.refresh(session)
        return session

@app.post("/telemetry/capture-sessions/{session_id}/stop",response_model=CaptureSessionResponse)
def stop_session(session_id:UUID,data:CaptureSessionStopIn):
    now = utc_now_naive()
    with SessionLocal() as db:
        session = db.scalar(select(CaptureSession).where(CaptureSession.session_id == session_id))
        if not session:
            raise HTTPException(status.HTTP_404_NOT_FOUND,detail="Session not found")
        if session.expires_at <= now:
            session.status = "expired"
            session.stopped_at = now
            db.commit()
            raise HTTPException(
            status_code=410,
            detail="Capture session has already expired",
        )
        if session.status == 'pending' or session.status == 'active':
            session.status = 'stopped'
            session.stopped_at = now
            session.stop_reason = data.reason
        db.commit()
        db.refresh(session)
        return session

@app.post("/v1/logs")
async def receive_otlp_logs(request: Request):
    payload = await request.json()
    with SessionLocal() as db:
        return normalize_and_ingest(db, "log", payload)


@app.post("/v1/traces")
async def receive_otlp_traces(request: Request):
    payload = await request.json()
    with SessionLocal() as db:
        return normalize_and_ingest(db, "trace", payload)


@app.post("/v1/metrics")
async def receive_otlp_metrics(request: Request):
    payload = await request.json()
    with SessionLocal() as db:
        return normalize_and_ingest(db, "metric", payload)
