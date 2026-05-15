from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.templating import Jinja2Templates

from app.api.routes import router
from app.db.base import Base
from app.db.repositories import seed_demo_accounts
from app.db import session as db_session

@asynccontextmanager
async def lifespan(app: FastAPI):
    Base.metadata.create_all(bind=db_session.engine)
    with db_session.SessionLocal() as db:
        seed_demo_accounts(db)
    yield


app = FastAPI(title="UPI Offline Mesh Demo", lifespan=lifespan)
templates = Jinja2Templates(directory="templates")


@app.get("/")
def dashboard(request: Request):
    return templates.TemplateResponse("dashboard.html", {"request": request})


app.include_router(router)
