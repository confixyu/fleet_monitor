"""D5: `fleet_api` logs carry no coordinates, cookies, tokens or passwords."""

import asyncio
import io
import logging
import uuid
from collections.abc import Iterator
from http.cookies import SimpleCookie

import pytest

from fleet.fleet_api.application.live_fleet_feed import LiveFleetFeed
from fleet.fleet_api.interfaces.kafka.feed_consumer import (
    ALERT_KIND,
    STATE_KIND,
    FeedConsumer,
    FeedConsumerConfig,
)
from fleet.shared.clock import SystemClock
from fleet.shared.logging import configure_logging
from fleet.shared.resilience import BackoffPolicy
from tests.fakes.feed_kafka_client import ALERT_TOPIC, STATE_TOPIC, FakeFeedClient
from tests.fakes.fleet_api import OPERATOR_PASSWORD, vehicle_view
from tests.support.feed_messages import state_message
from tests.support.sse import open_stream
from tests.unit.fleet_api.test_api import (
    LOGIN,
    ORIGIN,
    WRONG_PASSWORD,
    ExplodingRead,
    Setup,
    _cookie_header,
    _credentials,
    _session_cookie,
)

pytestmark = pytest.mark.unit


@pytest.fixture
def log_stream() -> Iterator[io.StringIO]:
    stream = io.StringIO()
    configure_logging(service="fleet_api", level="DEBUG", stream=stream)
    yield stream
    logging.getLogger().handlers.clear()


async def test_nothing_sensitive_reaches_the_logs(log_stream: io.StringIO) -> None:
    setup = Setup()
    broken = Setup(reader=ExplodingRead())
    session = _session_cookie()
    token = session["session"]
    secrets = [token, OPERATOR_PASSWORD, WRONG_PASSWORD, "4.6501", "4.6502", "-74.08", "4.6533"]

    async with setup.client() as http, broken.client() as failing:
        login = await http.post(LOGIN, json=_credentials(), headers={"Origin": ORIGIN})
        issued = SimpleCookie(login.headers["set-cookie"])["session"].value
        secrets.append(issued)
        await http.post(
            LOGIN, json=_credentials(password=WRONG_PASSWORD), headers={"Origin": ORIGIN}
        )
        await http.post(LOGIN, json=_credentials(), headers={"Origin": "https://evil.example"})
        await http.get("/v1/vehicles", headers=_cookie_header(session))
        await http.get("/v1/vehicles", headers=_cookie_header({"session": "garbage-" + token}))
        await http.get("/v1/vehicles")
        await failing.get("/v1/vehicles", headers=_cookie_header(session))  # a 500
    stream = await open_stream(setup.app, "/v1/stream", _cookie_header(session))
    await stream.next_events(1)
    setup.feed.vehicle_changed(uuid.uuid4(), vehicle_view(2))
    await stream.close()
    # A message of the contract with coordinates that the consumer has to reject.
    client = FakeFeedClient()
    client.queue(STATE_TOPIC, state_message(1, status="flying"))
    stop = asyncio.Event()
    consumer = FeedConsumer(
        client,
        LiveFleetFeed(SystemClock(), 0.01, 10, 10),
        {STATE_TOPIC: STATE_KIND, ALERT_TOPIC: ALERT_KIND},
        FeedConsumerConfig(10, 10, BackoffPolicy(0.001, 0.002)),
        stop,
    )
    task = asyncio.create_task(consumer.run())
    while client.getmany_calls < 3:  # noqa: ASYNC110 - polls a plain counter
        await asyncio.sleep(0.005)
    stop.set()
    await task

    logged = log_stream.getvalue()
    assert "feed_message_invalid" in logged  # the scenario really logged something
    assert "auth_failed" in logged
    for secret in secrets:
        assert secret not in logged, f"{secret[:12]}... leaked into the logs"
    assert "cookie" not in logged.lower()
