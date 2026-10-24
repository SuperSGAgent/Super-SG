from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from api.acquisition.routes import router as acquisition_router
from api.config import settings
from api.routes.admin_llm import router as admin_llm_router
from api.routes.capability_conversations import router as capability_router
from api.routes.commutes import router as commute_router
from api.routes.enrichment import router as enrichment_router
from api.routes.governance import router as governance_router
from api.routes.listing_conversation import router as listing_conversation_router
from api.routes.listing_feedback import router as listing_feedback_router
from api.routes.listing_intake import router as listing_intake_router
from api.routes.listing_screening import router as listing_screening_router
from api.routes.listing_search import router as listing_search_router
from api.routes.media import router as media_router
from api.routes.operations import admin_router as admin_operations_router
from api.routes.operations import public_router as operations_router
from api.routes.owner_listing import router as owner_listing_router
from api.routes.recommendations import router as recommendations_router
from api.routes.rental_chat import router as rental_chat_router
from api.routes.renter_memory import router as renter_memory_router
from api.routes.rollouts import router as rollout_router
from api.routes.secondhand import router as secondhand_router
from api.routes.shortlist import router as shortlist_router
from api.routes.speech import router as speech_router
from api.routes.user_auth import router as user_auth_router
from api.routes.user_tasks import router as user_tasks_router
from api.routes.workflows import admin_router as admin_workflow_router
from api.routes.workflows import router as workflow_router


def parse_frontend_origins(value: str) -> list[str]:
    """Parse the configured comma-separated browser origins."""
    return [origin.strip() for origin in value.split(",") if origin.strip()]


app = FastAPI(title="Super SG Agent API", version="0.1.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=parse_frontend_origins(settings.FRONTEND_ORIGIN),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(listing_intake_router)
app.include_router(listing_screening_router)
app.include_router(listing_search_router)
app.include_router(owner_listing_router)
app.include_router(media_router)
app.include_router(rental_chat_router)
app.include_router(recommendations_router)
app.include_router(governance_router)
app.include_router(shortlist_router)
app.include_router(listing_conversation_router)
app.include_router(speech_router)
app.include_router(user_tasks_router)
app.include_router(capability_router)
app.include_router(secondhand_router)
app.include_router(listing_feedback_router)
app.include_router(renter_memory_router)
app.include_router(user_auth_router)
app.include_router(acquisition_router)
app.include_router(admin_llm_router)
app.include_router(rollout_router)
app.include_router(operations_router)
app.include_router(admin_operations_router)
app.include_router(workflow_router)
app.include_router(admin_workflow_router)
app.include_router(enrichment_router)
app.include_router(commute_router)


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
