from fastapi import APIRouter, FastAPI

app = FastAPI()
router = APIRouter(prefix="/items")
admin = APIRouter()


@app.get("/health")
def health():
    return "ok"


@router.get("/{item_id}")
async def read_item(item_id: int):
    return item_id


@router.post("")
def create_item():
    return {}


@admin.delete("/cache")
def clear_cache():
    return None


@app.api_route("/ping", methods=["GET", "HEAD"])
def ping():
    return "pong"


@app.api_route("/echo")
def echo():
    return ""


@other.get("/unbound")
def unbound():
    return None


@app.websocket("/ws")
async def ws(websocket):
    pass


app.include_router(router, prefix="/api/v1")
app.include_router(admin, prefix="/admin")
