"""KnightQuest API and web app.

Run with:  uvicorn app.main:app --reload
Then open  http://127.0.0.1:8000        the web app
           http://127.0.0.1:8000/docs   interactive API docs
"""
import mimetypes
import time
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles

from .config import BASE_DIR, DEV_MODE
from .routers import admin, auth_routes, dev, map_editor, maps, navigation, schedule
from .seed import init_db

FRONTEND_DIR = BASE_DIR / "frontend"

# Windows sometimes maps .js to text/plain in the registry, which stops browsers
# from running the web app's scripts. Pin the types we serve.
mimetypes.add_type("text/javascript", ".js")
mimetypes.add_type("text/css", ".css")
mimetypes.add_type("image/svg+xml", ".svg")

# The web app only ever loads its own files, so tell the browser to refuse
# anything else (injected scripts, other sites framing the page). See slide 11.
FRONTEND_CSP = (
    "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
    "connect-src 'self'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'"
)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    yield


app = FastAPI(
    title="KnightQuest API",
    version="0.3.0-beta",
    description="Indoor navigation backend for KnightQuest (class project beta).",
    lifespan=lifespan,
)

# Beta: allow any front end during development. Lock this down to the app's real origin later.
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])


@app.middleware("http")
async def security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    # This computer's clock, which the Pi sign keeps its codes in step with. Behind a public
    # link, Cloudflare replaces the Date header with its own time, which can differ from ours.
    response.headers["X-KQ-Time"] = f"{time.time():.3f}"
    if request.url.path.startswith("/app"):
        response.headers["Content-Security-Policy"] = FRONTEND_CSP
        response.headers["Referrer-Policy"] = "no-referrer"
    return response


app.include_router(auth_routes.router)
app.include_router(maps.router)
app.include_router(navigation.router)
app.include_router(schedule.router)
app.include_router(admin.router)
app.include_router(map_editor.router)
if DEV_MODE:
    app.include_router(dev.router)


@app.get("/health", tags=["Health"])
def health():
    return {"status": "ok"}


@app.get("/", include_in_schema=False)
def web_app():
    return RedirectResponse("/app/")


app.mount("/app", StaticFiles(directory=FRONTEND_DIR, html=True), name="web-app")
