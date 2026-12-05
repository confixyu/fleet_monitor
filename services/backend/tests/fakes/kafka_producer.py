"""In-memory stand-in for the `AIOKafkaProducer` surface used by `KafkaEventPublisher`."""

import asyncio
from typing import Any

from aiokafka.errors import KafkaConnectionError


class FakeProducer:
    """`send` returns acknowledgement futures that the test settles (or never settles)."""

    def __init__(self) -> None:
        self.acknowledgements: list[asyncio.Future[Any]] = []
        self.hang_send_after: int | None = None  # `send` blocks forever after this many calls

    async def send(self, topic: str, **kwargs: Any) -> asyncio.Future[Any]:
        if self.hang_send_after is not None and len(self.acknowledgements) >= self.hang_send_after:
            await asyncio.sleep(3600)
        future: asyncio.Future[Any] = asyncio.get_running_loop().create_future()
        self.acknowledgements.append(future)
        return future

    def fail(self, index: int) -> None:
        self.acknowledgements[index].set_exception(KafkaConnectionError("broker gone"))

    def confirm(self, index: int) -> None:
        self.acknowledgements[index].set_result(object())
