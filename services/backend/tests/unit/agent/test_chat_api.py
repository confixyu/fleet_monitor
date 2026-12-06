"""`POST /v1/chat` and `/health` over ASGI with fakes: sessions, origin, limits, SSE, logs."""

import gzip
import io
import logging
import uuid
from collections.abc import Iterator, Mapping
from datetime import timedelta
from typing import Any

import httpx
import pytest
from starlette.types import ASGIApp

from fleet.agent.application.events import (
    AnswerChunk,
    ChatEvent,
    Done,
    ToolCalled,
    ToolFinished,
)
from fleet.agent.application.use_cases import AnswerFleetQuestion
from fleet.agent.infrastructure.in_memory_question_limiter import InMemoryQuestionLimiter
from fleet.agent.interfaces.http.app import create_app
from fleet.agent.interfaces.http.dependencies import AgentDependencies, HttpConfig
from fleet.shared.clock import SystemClock
from fleet.shared.logging import configure_logging
from fleet.shared.security import SessionIdentity, SessionTokenIssuer, SessionTokenVerifier
from tests.fakes.agent import (
    FakeAgentRuntime,
    FakeFleetQuery,
    SequentialIds,
    UnavailableRuntime,
    stopped,
)
from tests.fakes.clock import T0, FixedClock
from tests.fakes.scripted_chat_model import ScriptedChatModel
from tests.support.sse import parse_events
from tests.support.tokens import generate_key, mint_token, private_pem, public_pem
from tests.unit.agent.test_langgraph_runtime import GOLDEN_CALL, final
from tests.unit.agent.test_langgraph_runtime import Setup as RuntimeSetup

pytestmark = pytest.mark.unit

ORIGIN = "https://dashboard.example"
ISSUER = "fleet-monitor"
AUDIENCE = "fleet-dashboard"
KEY = generate_key()
OTHER_KEY = generate_key()
OPERATOR_ID = uuid.UUID("0193a6c2-1111-7000-8000-000000000001")
QUESTIONS_PER_MINUTE = 10
CHAT = "/v1/chat"
RUN: list[ChatEvent] = [
    ToolCalled("find_stopped_vehicles", {"min_minutes": 20, "zone_type": "critical"}),
    ToolFinished("find_stopped_vehicles", True),
    AnswerChunk("SIM-0001 "),
    AnswerChunk("is stopped."),
    Done(10, 4),
]


def _session_token(key: Any = KEY, ttl: timedelta = timedelta(hours=8)) -> str:
    issuer = SessionTokenIssuer(private_pem(key), ISSUER, AUDIENCE, ttl, SystemClock())
    return issuer.issue(SessionIdentity(OPERATOR_ID, "operator@example.com", "operator"))


def _cookie(token: str | None = None) -> dict[str, str]:
    return {"cookie": f"session={token or _session_token()}"}


def _headers(origin: str | None = ORIGIN, token: str | None = None) -> dict[str, str]:
    headers = _cookie(token)
    if origin is not None:
        headers["origin"] = origin
    return headers


class Setup:
    def __init__(
        self,
        runtime: Any = None,
        components: Mapping[str, str] | None = None,
        max_body_bytes: int = 4096,
        verifier: Any = None,
    ) -> None:
        self.runtime = runtime or FakeAgentRuntime(RUN)
        self.components = components or {"llm": "ok", "fleet_api": "ok"}
        clock = FixedClock(T0)
        self.app: ASGIApp = create_app(
            HttpConfig(max_body_bytes=max_body_bytes, allowed_origin=ORIGIN),
            AgentDependencies(
                answer=AnswerFleetQuestion(
                    self.runtime,
                    InMemoryQuestionLimiter(SystemClock(), QUESTIONS_PER_MINUTE, 60.0),
                    SequentialIds(),
                    clock,
                ),
                session_verifier=verifier
                or SessionTokenVerifier(public_pem(KEY), ISSUER, AUDIENCE),
                components=lambda: self.components,
            ),
        )

    def client(self) -> httpx.AsyncClient:
        transport = httpx.ASGITransport(app=self.app, raise_app_exceptions=False)
        return httpx.AsyncClient(transport=transport, base_url="http://test")


async def _ask(
    setup: Setup, message: str = "How many vehicles are stopped?", **extra: Any
) -> httpx.Response:
    async with setup.client() as http:
        return await http.post(CHAT, json={"message": message, **extra}, headers=_headers())


async def test_a_question_streams_the_events_in_order_as_server_sent_events() -> None:
    response = await _ask(Setup())

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["x-accel-buffering"] == "no"
    events = parse_events(response.content)
    assert [e.event for e in events] == [
        "conversation",
        "tool_call",
        "tool_result",
        "token",
        "token",
        "done",
    ]
    assert uuid.UUID(events[0].data["conversation_id"])
    assert events[1].data == {
        "name": "find_stopped_vehicles",
        "args": {"min_minutes": 20, "zone_type": "critical"},
    }
    assert events[2].data == {"name": "find_stopped_vehicles", "ok": True}
    assert "".join(e.data["text"] for e in events[3:5]) == "SIM-0001 is stopped."
    assert events[5].data == {"usage": {"input_tokens": 10, "output_tokens": 4}}


async def test_the_conversation_id_of_the_caller_is_echoed() -> None:
    given = str(uuid.uuid4())

    response = await _ask(Setup(), conversation_id=given)

    assert parse_events(response.content)[0].data == {"conversation_id": given}


async def test_the_usage_is_null_when_the_provider_does_not_report_it() -> None:
    response = await _ask(Setup(FakeAgentRuntime([AnswerChunk("hi"), Done()])))

    assert parse_events(response.content)[-1].data == {"usage": None}


async def test_an_unavailable_assistant_ends_the_stream_with_an_error_event() -> None:
    response = await _ask(Setup(UnavailableRuntime()))

    assert response.status_code == 200
    events = parse_events(response.content)
    assert [e.event for e in events] == ["conversation", "error"]
    assert events[1].data["code"] == "assistant_unavailable"
    assert events[1].data["message"]


async def test_b1_without_a_cookie_the_answer_is_401() -> None:
    async with Setup().client() as http:
        response = await http.post(CHAT, json={"message": "hi"}, headers={"origin": ORIGIN})

    assert response.status_code == 401
    assert response.headers["content-type"] == "application/problem+json"


@pytest.mark.parametrize(
    "token",
    [
        _session_token(ttl=timedelta(hours=-1)),
        _session_token(key=OTHER_KEY),
        "not-a-jwt",
        mint_token(KEY),  # a valid device token: wrong audience
    ],
    ids=["expired", "other-key", "garbage", "device-token"],
)
async def test_b1_an_invalid_session_cookie_answers_401(token: str) -> None:
    async with Setup().client() as http:
        response = await http.post(CHAT, json={"message": "hi"}, headers=_headers(token=token))

    assert response.status_code == 401


async def test_a_bearer_header_is_not_a_session_for_the_chat() -> None:
    async with Setup().client() as http:
        response = await http.post(
            CHAT,
            json={"message": "hi"},
            headers={"authorization": f"Bearer {_session_token()}", "origin": ORIGIN},
        )

    assert response.status_code == 401


@pytest.mark.parametrize("origin", ["https://evil.example", ORIGIN + ".evil.example", None])
async def test_a_request_from_another_origin_or_without_one_answers_403(origin: str | None) -> None:
    setup = Setup()
    async with setup.client() as http:
        response = await http.post(CHAT, json={"message": "hi"}, headers=_headers(origin))

    assert response.status_code == 403
    assert isinstance(setup.runtime, FakeAgentRuntime)
    assert setup.runtime.questions == []


@pytest.mark.parametrize(
    "body",
    [
        {"message": ""},
        {"message": "   "},
        {"message": "x" * 1001},
        {},
        {"message": "hi", "role": "system"},
        {"message": "hi", "conversation_id": "not-a-uuid"},
        {"message": 42},
    ],
    ids=["empty", "blank", "too-long", "missing", "extra-field", "bad-id", "not-text"],
)
async def test_an_invalid_body_answers_422_without_asking_the_runtime(body: dict[str, Any]) -> None:
    setup = Setup()
    async with setup.client() as http:
        response = await http.post(CHAT, json=body, headers=_headers())

    assert response.status_code == 422
    assert isinstance(setup.runtime, FakeAgentRuntime)
    assert setup.runtime.questions == []


async def test_the_422_never_echoes_the_question() -> None:
    response = await _ask(Setup(), "x" * 1001 + "echo-marker")

    assert response.status_code == 422
    assert "echo-marker" not in response.text


async def test_a_streamed_body_without_a_length_is_cut_at_the_limit_too() -> None:
    async def chunks() -> Any:
        for _ in range(20):
            yield b'{"message": "' + b"x" * 40

    async with Setup(max_body_bytes=100).client() as http:
        response = await http.post(CHAT, content=chunks(), headers=_headers())

    assert response.status_code == 413


async def test_a_compressed_body_is_not_decompressed_and_is_refused_as_invalid() -> None:
    body = gzip.compress(b'{"message": "hello"}')

    async with Setup().client() as http:
        response = await http.post(
            CHAT, content=body, headers={**_headers(), "content-encoding": "gzip"}
        )

    assert response.status_code == 422


async def test_a_message_of_exactly_one_thousand_characters_is_accepted() -> None:
    assert (await _ask(Setup(), "x" * 1000)).status_code == 200


async def test_the_eleventh_question_in_a_minute_answers_429_and_invalid_ones_do_not_count() -> (
    None
):
    setup = Setup()
    async with setup.client() as http:
        for _ in range(3):
            await http.post(CHAT, json={"message": ""}, headers=_headers())
        answers = [
            (await http.post(CHAT, json={"message": "hi"}, headers=_headers())).status_code
            for _ in range(QUESTIONS_PER_MINUTE + 1)
        ]
        last = await http.post(CHAT, json={"message": "hi"}, headers=_headers())

    assert answers == [200] * QUESTIONS_PER_MINUTE + [429]
    assert last.status_code == 429
    assert last.headers["retry-after"] == "60"
    assert last.headers["content-type"] == "application/problem+json"


async def test_the_limit_is_per_operator() -> None:
    setup = Setup()
    other = SessionTokenIssuer(
        private_pem(KEY), ISSUER, AUDIENCE, timedelta(hours=1), SystemClock()
    ).issue(SessionIdentity(uuid.uuid4(), "other@example.com", "operator"))
    async with setup.client() as http:
        for _ in range(QUESTIONS_PER_MINUTE):
            await http.post(CHAT, json={"message": "hi"}, headers=_headers())
        refused = await http.post(CHAT, json={"message": "hi"}, headers=_headers())
        allowed = await http.post(CHAT, json={"message": "hi"}, headers=_headers(token=other))

    assert (refused.status_code, allowed.status_code) == (429, 200)


async def test_a_body_over_the_limit_answers_413() -> None:
    setup = Setup(max_body_bytes=100)
    async with setup.client() as http:
        response = await http.post(CHAT, json={"message": "x" * 500}, headers=_headers())

    assert response.status_code == 413


async def test_b5_an_unexpected_failure_answers_a_generic_500_with_the_request_id() -> None:
    class Exploding:
        def verify(self, token: str) -> Any:
            raise RuntimeError("secret internal detail at /srv/app/db.py")

    setup = Setup(verifier=Exploding())
    async with setup.client() as http:
        response = await http.post(
            CHAT, json={"message": "hi"}, headers={**_headers(), "x-request-id": "rid-1"}
        )

    assert response.status_code == 500
    assert "secret" not in response.text
    assert "/srv" not in response.text
    assert response.json()["request_id"] == "rid-1"


async def test_the_responses_carry_the_security_headers() -> None:
    response = await _ask(Setup())

    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["referrer-policy"] == "no-referrer"
    assert "x-request-id" in response.headers


async def test_health_needs_no_session_and_is_ok_when_every_component_is() -> None:
    async with Setup().client() as http:
        response = await http.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "components": {"llm": "ok", "fleet_api": "ok"}}


async def test_health_is_degraded_but_alive_when_a_component_is_not_ok() -> None:
    setup = Setup(components={"llm": "not_configured", "fleet_api": "ok"})
    async with setup.client() as http:
        response = await http.get("/health")

    assert response.status_code == 200
    assert response.json()["status"] == "degraded"
    assert response.json()["components"]["llm"] == "not_configured"


# --- A4: the logs carry no question, no tool result and no token -------------------------------


@pytest.fixture
def log_stream() -> Iterator[io.StringIO]:
    stream = io.StringIO()
    configure_logging(service="agent", level="DEBUG", stream=stream)
    yield stream
    logging.getLogger().handlers.clear()


async def test_a4_nothing_of_the_question_the_results_or_the_session_reaches_the_logs(
    log_stream: io.StringIO,
) -> None:
    question = "tell me about the secret-question-marker please"
    leaked_plate = "LEAK-PLATE-9"
    token = _session_token()
    fleet = FakeFleetQuery(stopped_vehicles=[stopped(1)])
    fleet.stopped_vehicles[0] = fleet.stopped_vehicles[0].__class__(leaked_plate, 33, None)
    model = ScriptedChatModel(script=[GOLDEN_CALL, final("answer-marker-text")])
    runtime = RuntimeSetup(model, fleet).runtime
    setup = Setup(runtime)

    async with setup.client() as http:
        ok = await http.post(CHAT, json={"message": question}, headers=_headers(token=token))
        await http.post(CHAT, json={"message": question}, headers=_headers("https://evil.example"))
        await http.post(
            CHAT, json={"message": question}, headers=_headers(token="garbage-" + token)
        )
        await http.post(CHAT, json={"message": "x" * 2000}, headers=_headers(token=token))
        await http.post(CHAT, json={"message": question})

    assert "answer-marker-text" in ok.text  # the client does get it
    logs = log_stream.getvalue()
    assert "find_stopped_vehicles" in logs  # tool names are fine
    for forbidden in (
        "secret-question-marker",
        leaked_plate,
        "answer-marker-text",
        token,
        "x" * 50,
    ):
        assert forbidden not in logs
