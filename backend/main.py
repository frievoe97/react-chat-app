from fastapi import FastAPI, Request, WebSocket
from fastapi.responses import JSONResponse
from sqlalchemy.exc import OperationalError, TimeoutError as PoolTimeoutError
from routers import user, group, message
from realtime import socket_handler, allowed_origin
from push import router as push_router

app = FastAPI(title="Messages API", version="1.0", docs_url="/api/docs", openapi_url="/api/openapi.json", redoc_url=None)

# Requests use same-origin cookies. Browser-origin mutations and sockets are checked.
@app.middleware("http")
async def guard(request: Request, call_next):
    if request.method not in {"GET", "HEAD", "OPTIONS"}:
        origin = request.headers.get("origin")
        if origin is not None and not allowed_origin(origin):
            return JSONResponse({"detail":"Origin not allowed."}, status_code=403)
        if request.headers.get("sec-fetch-site") == "cross-site":
            return JSONResponse({"detail":"Cross-site request denied."}, status_code=403)
        try:
            length = int(request.headers.get("content-length", "0"))
        except ValueError:
            return JSONResponse({"detail":"Invalid request size."}, status_code=400)
        if length > 14*1024*1024:
            return JSONResponse({"detail":"Request too large."}, status_code=413)
    response = await call_next(request)
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response

@app.exception_handler(OperationalError)
@app.exception_handler(PoolTimeoutError)
async def database_unavailable(request: Request, error):
    # Transaction cleanup happens in the function-scoped session dependency.
    # Do not expose SQL, credentials or message contents in an error response.
    return JSONResponse({"detail":"Database temporarily busy. Please retry."}, status_code=503, headers={"Retry-After":"1"})

@app.get("/api/health")
def health():
    from sqlalchemy import text
    from database import SessionLocal
    with SessionLocal() as db:
        db.execute(text("SELECT 1"))
    return {"status":"ok"}

app.include_router(user.router, prefix="/api")
app.include_router(group.router, prefix="/api")
app.include_router(message.router, prefix="/api")
app.include_router(push_router, prefix="/api")

@app.websocket("/ws")
async def socket(ws: WebSocket):
    await socket_handler(ws)
