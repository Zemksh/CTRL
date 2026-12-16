from fastapi import FastAPI
import uvicorn
app = FastAPI()

@app.get("/health")
async def health():
    return {'status':'healthy'}

@app.get("/agents")
async def agents():
    return {'list of all agents':'agents'}

@app.get("/agents/{agent_id}")
async def agents(agent_id: int):
    return {'agent id': agent_id}

@app.post("/runs")
def create_run(data: dict):
    print(data)
    return {"status": "received"}