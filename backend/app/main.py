import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from sqlalchemy import update

from .db import SessionLocal, engine
from .migrate import run_migrations
from .models import Item
from .routers import albums, colnect, export, items

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")


@asynccontextmanager
async def lifespan(app: FastAPI):
    run_migrations(engine)
    # Anything stuck mid-identification from a previous run (container restart) gets reset.
    with SessionLocal() as db:
        db.execute(update(Item).where(Item.status == "identifying")
                   .values(status="failed", error="Interrupted by restart; re-run identify"))
        db.commit()
    yield


app = FastAPI(title="StampyCat", lifespan=lifespan)
app.include_router(items.router)
app.include_router(albums.router)
app.include_router(export.router)
app.include_router(colnect.router)


@app.get("/api/health")
def health():
    return {"ok": True}
