"""Application entrypoint: wires the router and the database."""

from fastapi import FastAPI

from app.db import init_db
from app.routes.orders import router as orders_router

app = FastAPI(title="Orders API", version="1.0.0")
app.include_router(orders_router, prefix="/orders")


@app.on_event("startup")
def startup() -> None:
    init_db()
