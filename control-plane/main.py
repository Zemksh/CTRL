from fastapi import FastAPI, HTTPException, Response, status
from .database import Base, engine, SessionLocal
from .models import Agent
from .schemas import AgentCreate, AgentResponse, AgentUpdate
from sqlalchemy import select
from sqlalchemy.orm import Session
import uvicorn
from uuid import UUID

Base.metadata.create_all(bind=engine)
app = FastAPI()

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
