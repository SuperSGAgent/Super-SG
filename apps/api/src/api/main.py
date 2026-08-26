from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from api.config import settings
from api.routes.listing_conversation import router as listing_conversation_router
from api.routes.matching_conversation import router as matching_conversation_router
from api.routes.listing_intake import router as listing_intake_router
from api.routes.listing_screening import router as listing_screening_router
from api.routes.listing_search import router as listing_search_router
from api.routes.shortlist import router as shortlist_router

app = FastAPI(title="Super SG Agent API", version="0.1.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=[settings.FRONTEND_ORIGIN],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(listing_intake_router)
app.include_router(listing_screening_router)
app.include_router(listing_search_router)
app.include_router(shortlist_router)
app.include_router(listing_conversation_router)
app.include_router(matching_conversation_router)


@app.exception_handler(RequestValidationError)
async def bounded_validation_error(
    _request: Request, error: RequestValidationError
) -> JSONResponse:
    errors = [
        {
            "location": list(item["loc"]),
            "type": item["type"],
            "message": item["msg"],
        }
        for item in error.errors()
    ]
    return JSONResponse(
        status_code=422,
        content={"error": {"code": "REQUEST.INVALID", "details": errors}},
    )


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "service": "super-api"}


def run() -> None:
    import uvicorn

    uvicorn.run("api.main:app", host="127.0.0.1", port=8000, reload=True)
