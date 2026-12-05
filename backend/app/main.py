import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from app.api.v1 import admin_agents, admin_orders, admin_products, auth, public
from app.core.config import settings
from app.db.session import SessionLocal, engine
from app.models import Base
from app.schemas import HealthOut, MetaOut
from seed.seed import seed_database


logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    Base.metadata.create_all(bind=engine)
    with SessionLocal() as db:
        seed_database(db)
    settings.media_dir.mkdir(parents=True, exist_ok=True)
    if settings.admin_password == "change-me-now":
        logger.warning("Using the development admin password. Set ADMIN_PASSWORD before deployment.")
    yield


app = FastAPI(title=settings.app_name, version="0.1.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.mount("/media", StaticFiles(directory=str(settings.media_dir), check_dir=False), name="media")

app.include_router(public.router, prefix="/api/v1")
app.include_router(auth.router, prefix="/api/v1")
app.include_router(admin_products.router, prefix="/api/v1")
app.include_router(admin_orders.router, prefix="/api/v1")
app.include_router(admin_agents.router, prefix="/api/v1")


@app.get("/health", response_model=HealthOut)
def health() -> HealthOut:
    return HealthOut(status="ok", app=settings.app_name, environment=settings.environment)


@app.get("/api/v1/meta", response_model=MetaOut)
def meta() -> MetaOut:
    return MetaOut(
        app=settings.app_name,
        version="0.1.0",
        timezone="Asia/Kolkata",
        orderStatuses=[
            "draft",
            "pending_confirmation",
            "confirmed",
            "in_production",
            "ready",
            "out_for_delivery",
            "delivered",
            "cancelled",
        ],
        paymentStatuses=["pending", "paid", "failed", "refunded"],
    )
