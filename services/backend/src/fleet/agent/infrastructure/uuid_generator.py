"""Production `IdGenerator`."""

import uuid


class UuidGenerator:
    def new_id(self) -> uuid.UUID:
        return uuid.uuid4()
