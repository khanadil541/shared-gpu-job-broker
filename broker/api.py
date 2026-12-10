"""HTTP boundary for the SQLite-backed simulator."""

from contextlib import asynccontextmanager
import os
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, FastAPI, HTTPException, Query, Request, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, field_validator

from .engine import MAX_EVENT_BATCHES, Broker
from .metrics import costs


class Submission(BaseModel):
    team: str = Field(min_length=1, max_length=80)
    client_key: str = Field(min_length=1, max_length=128)
    gpus: Literal[1, 2, 4, 8]
    estimated_seconds: int = Field(strict=True, gt=0, le=31_536_000)
    priority: Literal["low", "normal", "high"] = "normal"

    @field_validator("gpus", mode="before")
    @classmethod
    def require_integer_gpu_count(cls, value):
        if type(value) is not int:
            raise ValueError("GPU count must be an integer")
        return value

    @field_validator("team", "client_key", mode="before")
    @classmethod
    def strip(cls, value):
        return value.strip() if isinstance(value, str) else value


class ClockAdvance(BaseModel):
    mode: Literal["step", "advance", "drain"] = "step"
    seconds: int = Field(default=60, strict=True, gt=0, le=31_536_000)


def job_view(job, now):
    result = dict(job)
    waiting_until = result["started"]
    if waiting_until is None:
        waiting_until = result["ended"]
    if waiting_until is None:
        waiting_until = now
    result["wait_seconds"] = max(0, waiting_until - result["submitted"])
    return result


def get_broker(request: Request) -> Broker:
    return request.app.state.broker


router = APIRouter(prefix="/api")


@router.get("/state")
def snapshot(request: Request):
    with get_broker(request).transaction() as sim:
        now = sim.now
        nodes = sim.inventory()
        jobs = [job_view(j, now) for j in sim.list_jobs()]
        capacity = sum(n["capacity"] for n in nodes if n["status"] == "ready")
        occupied = sum(n["occupied"] for n in nodes)
        return {
            "now": now,
            "next_event": sim.next_event_time(),
            "queued": sum(j["status"] == "queued" for j in jobs),
            "running": sum(j["status"] == "running" for j in jobs),
            "utilization": occupied / capacity if capacity else 0,
            "jobs": jobs,
            "nodes": nodes,
            "cost": costs(sim, 0, now + 1),
        }


@router.post("/jobs", status_code=201)
def submit(body: Submission, request: Request, response: Response):
    with get_broker(request).transaction() as sim:
        try:
            job_id, created = sim.submit(
                body.team, body.client_key, body.gpus, body.estimated_seconds, body.priority
            )
        except ValueError as error:
            raise HTTPException(409, str(error)) from error
        if created:
            sim.schedule()
        else:
            response.status_code = 200
        return job_view(sim.job(job_id), sim.now)


@router.get("/jobs")
def jobs(request: Request, status: str | None = None):
    with get_broker(request).transaction() as sim:
        rows = sim.list_jobs(status)
        now = sim.now
        return [job_view(job, now) for job in rows]


@router.get("/jobs/{job_id}")
def get_job(job_id: int, request: Request):
    with get_broker(request).transaction() as sim:
        job = sim.job(job_id)
        if job is None:
            raise HTTPException(404, "Job not found")
        return job_view(job, sim.now)


@router.post("/jobs/{job_id}/cancel")
def cancel(job_id: int, request: Request):
    with get_broker(request).transaction() as sim:
        if not sim.cancel(job_id):
            raise HTTPException(404, "Job not found")
        return job_view(sim.job(job_id), sim.now)


@router.get("/nodes")
def nodes(request: Request, include_history: bool = False):
    with get_broker(request).transaction() as sim:
        return sim.inventory(active_only=not include_history)


@router.get("/costs")
def cost_report(
    request: Request,
    start: int = Query(0, ge=0),
    end: int | None = Query(None, ge=0),
):
    with get_broker(request).transaction() as sim:
        latest_end = sim.now + 1
        if end is None:
            end = latest_end
        if not start < end <= latest_end:
            raise HTTPException(422, "Expected 0 <= start < end <= current simulated second + 1")
        return costs(sim, start, end)


@router.post("/clock")
def clock(body: ClockAdvance, request: Request):
    with get_broker(request).transaction() as sim:
        until = None
        batches = MAX_EVENT_BATCHES
        if body.mode == "advance":
            until = sim.now + body.seconds
        elif body.mode == "step":
            batches = 1

        now = sim.advance(until, batches=batches)
        return {"now": now, "next_event": sim.next_event_time()}


def create_app(
    path: str | Path | None = None,
    *,
    seed: int | None = None,
    idle: int | None = None,
) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        database_path = path
        if database_path is None:
            database_path = os.getenv("BROKER_DB", "broker.sqlite")

        broker_seed = seed
        if broker_seed is None:
            broker_seed = int(os.getenv("BROKER_SEED", "42"))

        idle_seconds = idle
        if idle_seconds is None:
            idle_seconds = int(os.getenv("BROKER_IDLE_SECONDS", "300"))

        app.state.broker = Broker(database_path, seed=broker_seed, idle=idle_seconds)
        yield

    app = FastAPI(title="Shared GPU Job Broker", lifespan=lifespan)
    app.include_router(router)

    dist = Path(__file__).resolve().parents[1] / "frontend" / "dist"
    if dist.is_dir():
        app.mount("/", StaticFiles(directory=dist, html=True), name="dashboard")
    return app


app = create_app()
