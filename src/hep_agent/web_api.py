"""Loopback HTTP interface for the explicitly supported ttbar workbench."""
from __future__ import annotations

import argparse
from contextlib import asynccontextmanager
import os
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field, StrictBool

from .compiler import CalculationInput, compile_run, profile
from .bbbar_recipe import BBbarInput, recipe_profile
from .native_recipe import NativeBBbarInput, native_recipe_profile
from .web_service import Conflict, Workbench
from .intent_service import IntentService
from .experiment_service import Experiments


class CreateRequest(CalculationInput):
    execution_mode: Literal["research", "integration_test"] = "research"


class BBbarCreateRequest(BBbarInput):
    execution_mode: Literal["research", "integration_test"] = "research"


class NativeBBbarCreateRequest(NativeBBbarInput):
    execution_mode: Literal['research', 'integration_test'] = 'research'


class IntentRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    prompt: str = Field(min_length=1, max_length=12000)
    execution_mode: Literal["research", "integration_test"] = "research"


class ReviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    approved: StrictBool
    reviewer: str = Field(min_length=1, max_length=128)
    note: str = Field(default="", max_length=10000)
    interrupt_id: str = Field(min_length=1, max_length=200)


class RetryRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    task_id: str
    timeout_seconds: int | None = Field(default=None, ge=1, le=7200)
    reason: str = Field(default="explicit runtime retry", max_length=2000)


class CancelRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    job_id: str


def app_factory(root: str | Path, *, compiler=compile_run, poll_seconds=.5,
                planner=None, proposal_validator=None, planning_model_status=None) -> FastAPI:
    service = Workbench(root, compiler=compiler, poll_seconds=poll_seconds)
    intents = IntentService(service, planner=planner, validator=proposal_validator, poll_seconds=poll_seconds)
    experiments = Experiments(service.root)

    def model_status():
        if planning_model_status is not None:
            return planning_model_status(service.root)
        from .intent_planner import model_status as status
        return status(service.root)

    @asynccontextmanager
    async def lifespan(app):
        service.start()
        try:
            intents.start()
            yield
        finally:
            intents.close()
            service.close()

    app = FastAPI(title="Loop physics workspace", lifespan=lifespan)
    app.state.workbench = service
    app.state.intents = intents

    @app.middleware("http")
    async def same_origin(request: Request, call_next):
        # No CORS is enabled. Refuse foreign browser origins on all mutations.
        if request.method in {"POST", "PUT", "PATCH", "DELETE"} and request.headers.get("origin"):
            origin = urlsplit(request.headers["origin"])
            if origin.scheme != request.url.scheme or origin.netloc != request.headers.get("host"):
                return JSONResponse(status_code=403, content={"detail": "Mutation requires the same browser origin"})
        response = await call_next(request)
        if request.url.path in {"/", "/index.html"}:
            # Revalidate the entry document so a deploy selects its new assets.
            response.headers["Cache-Control"] = "no-cache"
        return response

    @app.exception_handler(Conflict)
    async def conflict(request, exc):
        return JSONResponse(status_code=409, content={"detail": str(exc)})

    @app.exception_handler(FileNotFoundError)
    async def not_found(request, exc):
        return JSONResponse(status_code=404, content={"detail": str(exc)})

    @app.exception_handler(ValueError)
    async def bad_input(request, exc):
        return JSONResponse(status_code=400, content={"detail": str(exc)})

    @app.get("/api/profile")
    def get_profile():
        data = profile()
        data["schema"] = CreateRequest.model_json_schema()
        data["defaults"]["execution_mode"] = "research"
        data["model_status"] = model_status()
        return data

    @app.get("/api/schema")
    def get_schema():
        return CreateRequest.model_json_schema()

    @app.get("/api/bbbar/profile")
    def get_bbbar_profile():
        return recipe_profile()

    @app.post("/api/bbbar/runs", status_code=201)
    def create_bbbar_run(body: BBbarCreateRequest):
        return service.create(body.model_dump(exclude={"execution_mode"}), execution_mode=body.execution_mode)

    @app.get('/api/native/bbbar/profile')
    def get_native_bbbar_profile():
        return native_recipe_profile()

    @app.post('/api/native/bbbar/runs', status_code=201)
    def create_native_bbbar_run(body: NativeBBbarCreateRequest):
        return service.create(body.model_dump(exclude={'execution_mode'}), execution_mode=body.execution_mode)

    @app.get("/api/experiments")
    def list_experiments():
        return experiments.list()

    @app.get("/api/experiments/{experiment_id}")
    def get_experiment(experiment_id: str):
        return experiments.detail(experiment_id)

    @app.get("/api/experiments/{experiment_id}/artifacts/{artifact_id}")
    def experiment_artifact(experiment_id: str, artifact_id: str):
        return experiments.artifact(experiment_id, artifact_id)

    @app.post("/api/intents", status_code=202)
    def create_intent(body: IntentRequest):
        return intents.create(body.prompt, body.execution_mode)

    @app.get("/api/intents")
    def list_intents():
        return intents.list_intents()

    @app.get("/api/intents/{intent_id}")
    def get_intent(intent_id: str):
        return intents.detail(intent_id)

    @app.post("/api/intents/{intent_id}/retry", status_code=202)
    def retry_intent(intent_id: str):
        return intents.retry(intent_id)

    @app.post("/api/intents/{intent_id}/submit")
    def submit_intent(intent_id: str):
        return intents.submit(intent_id)

    @app.get("/api/runs")
    def list_runs():
        return service.list_runs()

    @app.post("/api/runs", status_code=201)
    def create_run(body: CreateRequest):
        return service.create(body.model_dump(exclude={"execution_mode"}), execution_mode=body.execution_mode)

    @app.get("/api/runs/{run_id}")
    def get_run(run_id: str):
        return service.detail(run_id)

    @app.post("/api/runs/{run_id}/review")
    def review(run_id: str, body: ReviewRequest):
        return service.review(run_id, body.model_dump(exclude={"interrupt_id"}), interrupt_id=body.interrupt_id)

    @app.post("/api/runs/{run_id}/retry")
    def retry(run_id: str, body: RetryRequest):
        return service.retry(run_id, **body.model_dump())

    @app.post("/api/runs/{run_id}/recover")
    def recover(run_id: str):
        return service.recover(run_id)

    @app.post("/api/runs/{run_id}/cancel-job")
    def cancel(run_id: str, body: CancelRequest):
        return service.cancel(run_id, body.job_id)

    @app.get("/api/runs/{run_id}/artifacts/{task_id}/{kind}")
    def artifact(run_id: str, task_id: str, kind: str):
        return service.artifact(run_id, task_id, kind)

    dist = service.workspace.writable("web/dist")
    if dist.is_dir():
        app.mount("/", StaticFiles(directory=dist, html=True), name="workbench-ui")
    else:
        @app.get("/")
        def no_bundle():
            return {"message": "Workbench API is ready; build web/dist to show the UI", "profile": "/api/profile"}
    return app


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", default=os.environ.get("HEP_AGENT_ROOT", "/mnt/WG1/ziyanghuang/agent_build"))
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8766)
    args = parser.parse_args()
    import uvicorn
    uvicorn.run(app_factory(args.root), host=args.host, port=args.port)


if __name__ == "__main__":
    main()
