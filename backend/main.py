from contextlib import asynccontextmanager
from fastapi import FastAPI, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException
from . import config, database, groups, festivals, scheduling, ai

@asynccontextmanager
async def lifespan(app):
    database.initialize()
    yield

app = FastAPI(title="SetSync", version="0.1.0", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=["http://localhost:3000", "http://127.0.0.1:3000"], allow_methods=["*"], allow_headers=["*"])
config.ASSETS_PATH.mkdir(parents=True, exist_ok=True)
app.mount("/assets", StaticFiles(directory=config.ASSETS_PATH), name="assets")
for module in (groups, festivals, scheduling, ai):
    app.include_router(module.router)

@app.exception_handler(StarletteHTTPException)
async def http_error(request, exc):
    return JSONResponse(status_code=exc.status_code, content={"code": str(exc.status_code), "message": str(exc.detail)})

@app.exception_handler(RequestValidationError)
async def validation_error(request, exc):
    return JSONResponse(status_code=422, content={"code": "422", "message": str(exc)})

@app.exception_handler(Exception)
async def internal_error(request, exc):
    return JSONResponse(status_code=500, content={"code": "500", "message": "Internal server error"})

@app.get("/api/v1/health")
def health():
    with database.transaction() as db:
        db.execute("SELECT 1")
    return {"status": "ok"}
