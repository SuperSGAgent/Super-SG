from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from starlette.concurrency import run_in_threadpool

from api.security.auth import AuthenticatedPrincipal, authorize_listing_search
from api.services.speech import (
    InvalidAudioError,
    SpeechProviderUnavailableError,
    transcribe_audio,
)

router = APIRouter(prefix="/api/v1", tags=["speech"])


class SpeechTranscriptionResponse(BaseModel):
    text: str
    model: str


@router.post("/speech/transcriptions", response_model=SpeechTranscriptionResponse)
async def create_speech_transcription(
    request: Request,
    _principal: Annotated[AuthenticatedPrincipal, Depends(authorize_listing_search)],
) -> SpeechTranscriptionResponse:
    try:
        transcript = await run_in_threadpool(
            transcribe_audio,
            await request.body(),
            request.headers.get("content-type", ""),
        )
    except InvalidAudioError as exc:
        raise HTTPException(
            status_code=422, detail={"code": "SPEECH.INVALID_AUDIO"}
        ) from exc
    except SpeechProviderUnavailableError as exc:
        raise HTTPException(
            status_code=502, detail={"code": "SPEECH.UPSTREAM_FAILED"}
        ) from exc
    return SpeechTranscriptionResponse(text=transcript.text, model=transcript.model)
