from fastapi import APIRouter, Depends, Request
from fastapi.responses import StreamingResponse
from pydantic import ValidationError

from fleet.agent.domain import ChatMessage, InvalidChatMessage, QuestionLimitReached
from fleet.agent.interfaces.http.dependencies import Deps, Operator, require_allowed_origin
from fleet.agent.interfaces.http.errors import ProblemError
from fleet.agent.interfaces.http.problems import INVALID_REQUEST, TOO_MANY_REQUESTS
from fleet.agent.interfaces.http.schemas import ChatIn
from fleet.agent.interfaces.http.sse import serve

router = APIRouter(dependencies=[Depends(require_allowed_origin)])

SSE_HEADERS = {"Cache-Control": "no-store", "X-Accel-Buffering": "no"}


@router.post("/v1/chat")
async def chat(request: Request, operator: Operator, deps: Deps) -> StreamingResponse:
    # The body is read here, not by FastAPI, so the size limit answers 413 rather than 400.
    try:
        body = ChatIn.model_validate_json(await request.body())
        question = ChatMessage(body.message)
    except (ValidationError, InvalidChatMessage):
        raise ProblemError(INVALID_REQUEST) from None
    try:
        events = await deps.answer.execute(question, operator, body.conversation_id)
    except QuestionLimitReached as limit:
        raise ProblemError(TOO_MANY_REQUESTS, {"Retry-After": str(limit.retry_after_s)}) from None
    return StreamingResponse(serve(events), media_type="text/event-stream", headers=SSE_HEADERS)
