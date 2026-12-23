from typing import Annotated
from fastapi import APIRouter, Depends, FastAPI, Security
from fastapi.security import APIKeyHeader, OAuth2PasswordBearer

app = FastAPI()
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="token")
api_key_header = APIKeyHeader(name="X-API-Key")


def get_current_user(token: str = Depends(oauth2_scheme)):
    return token


@app.get("/me")
async def read_me(token: Annotated[str, Depends(oauth2_scheme)]):
    return {"token": token}


@app.get("/orders")
async def read_orders(user=Depends(get_current_user)):
    return {"user": user}


@app.post("/reports", dependencies=[Depends(api_key_header)])
async def create_report():
    return {"ok": True}


@app.get("/scoped")
async def read_scoped(token: str = Security(oauth2_scheme, scopes=["read"])):
    return {"token": token}


@app.get("/public")
async def read_public():
    return {"ok": True}


admin_router = APIRouter(prefix="/admin", dependencies=[Depends(oauth2_scheme)])


@admin_router.get("/users")
async def list_users():
    return []
