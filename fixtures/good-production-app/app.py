from fastapi import FastAPI
from slowapi import Limiter
from gateway.llm import ModelGateway

limiter = Limiter(key_func=lambda r: r.headers.get("x-tenant-id"))
app = FastAPI()

@app.get("/healthz")
async def healthz():
    return {"ok": True}

@app.post("/run")
@limiter.limit("30/minute")
async def run(job):
    task_id = enqueue(job, max_retries=3, dead_letter="jobs:dead")
    return {"task_id": task_id}
