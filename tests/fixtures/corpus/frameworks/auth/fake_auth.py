from fastapi import Depends, FastAPI
from fastapi.security import OAuth2PasswordBearer

app = FastAPI()
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="token")


def get_db():
    return None


@app.get("/public")
async def read_public(db=Depends(get_db)):
    return {"ok": True}
