from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.exceptions import RequestValidationError
import uvicorn
import os

from routes.process import router as process_router
from routes.generic import router as generic_router
from routes.multi import router as multi_router
from routes.extract import router as extract_router
from routes.runtime import router as runtime_router
from routes.health import router as health_router

app = FastAPI(title="Tool Nest Worker")

# CORS: Allow browser-direct uploads from the Next.js frontend.
# The excel/pdf consolidators bypass Vercel's 4.5 MB limit by uploading
# directly from the browser to this worker.
_frontend_url = os.environ.get("FRONTEND_URL", "")
_allowed_origins = [
    "http://localhost:3000",
    "http://localhost:3001",
]
if _frontend_url:
    _allowed_origins.append(_frontend_url)

app.add_middleware(
    CORSMiddleware,
    allow_origins=_allowed_origins,
    allow_methods=["POST", "OPTIONS"],
    allow_headers=["X-Internal-Secret", "X-Client-Version"],
)

@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request: Request, exc: RequestValidationError):
    print(f"[VALIDATION ERROR] {request.url.path}: {exc.errors()}")
    return JSONResponse(
        status_code=422,
        content={"detail": "Invalid request parameters."},
    )

app.include_router(process_router)
app.include_router(generic_router)
app.include_router(multi_router)
app.include_router(extract_router)
app.include_router(runtime_router)
app.include_router(health_router)

if __name__ == "__main__":
    port = int(os.environ.get("PORT", 8080))
    log_config = uvicorn.config.LOGGING_CONFIG
    log_config["handlers"]["default"]["stream"] = "ext://sys.stdout"
    log_config["handlers"]["access"]["stream"] = "ext://sys.stdout"
    uvicorn.run("app:app", host="0.0.0.0", port=port, workers=2, log_config=log_config)
