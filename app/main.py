from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.openapi.utils import get_openapi
from .auth import get_current_user
from .config import get_settings
from .database import Base, engine, SessionLocal
from .seed import seed_defaults
from .models import Executive
from .schemas import ExecutiveOut
from .routers.meetings import router as meetings_router

settings = get_settings()
app = FastAPI(
    title=settings.app_name,
    version="0.1.0",
    description=(
        "A divine council of executive agents — CEO, CFO, CTO, and CSO — "
        "deliberate independently on an agenda, challenge one another, and the "
        "Pantheon Chair synthesizes a recommendation. The Founder alone records "
        "the final decree."
    ),
    contact={
        "name": "THE PANTHEON",
        "url": "https://github.com/the-pantheon",
    },
    license_info={
        "name": "Prototype — internal use only",
    },
    docs_url="/docs",
    redoc_url="/redoc",
    openapi_url="/api/openapi.json",
    openapi_tags=[
        {"name": "health", "description": "Service health checks."},
        {"name": "executives", "description": "Executive roster (CEO, CFO, CTO, CSO)."},
        {"name": "board meetings", "description": "Board meeting lifecycle: create, run deliberation, record decisions."},
    ],
)
app.add_middleware(
    CORSMiddleware, allow_origins=settings.cors_origins, allow_credentials=False,
    allow_methods=["*"], allow_headers=["*"]
)


def custom_openapi():
    if app.openapi_schema:
        return app.openapi_schema
    openapi_schema = get_openapi(
        title=app.title,
        version=app.version,
        description=app.description,
        routes=app.routes,
    )
    openapi_schema["info"]["x-logo"] = {"url": "https://fastapi.tiangolo.com/img/logo-margin/logo-teal.png"}
    app.openapi_schema = openapi_schema
    return app.openapi_schema


app.openapi = custom_openapi

@app.on_event("startup")
def startup():
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    try:
        seed_defaults(db)
    finally:
        db.close()

@app.get("/api/health", tags=["health"])
def health():
    return {"status": "ok", "service": settings.app_name, "environment": settings.app_env}

@app.get(
    "/api/executives",
    response_model=list[ExecutiveOut],
    tags=["executives"],
    dependencies=[Depends(get_current_user)],
)
def executives():
    db = SessionLocal()
    try:
        return db.query(Executive).order_by(Executive.role).all()
    finally:
        db.close()

app.include_router(meetings_router)
