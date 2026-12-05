"""Shared integration fixtures: a real single-node Kafka (KRaft) in a container."""

import contextlib
import socket
import time
import uuid
from collections.abc import Iterator
from dataclasses import dataclass

import psycopg
import pytest
from psycopg import sql
from psycopg.conninfo import make_conninfo
from testcontainers.core.container import DockerContainer

# Same tag as infra/docker-compose.yml (task 7.1); keep them in step.
KAFKA_IMAGE = "apache/kafka:4.3.2"
KAFKA_READY_TIMEOUT_S = 60


@dataclass
class KafkaBroker:
    bootstrap_servers: str
    container: DockerContainer

    def stop(self) -> None:
        self.container.stop()


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port: int = sock.getsockname()[1]
    return port


def _wait_until_ready(container: DockerContainer) -> None:
    deadline = time.monotonic() + KAFKA_READY_TIMEOUT_S
    while time.monotonic() < deadline:
        code, _ = container.exec(
            "/opt/kafka/bin/kafka-broker-api-versions.sh --bootstrap-server localhost:9092"
        )
        if code == 0:
            return
        time.sleep(1)
    raise TimeoutError("Kafka container did not become ready")


@pytest.fixture
def kafka_broker() -> Iterator[KafkaBroker]:
    # The advertised address must be reachable from the host, so the host port is fixed first.
    port = _free_port()
    container = (
        DockerContainer(KAFKA_IMAGE)
        .with_bind_ports(9092, port)
        .with_env("KAFKA_NODE_ID", "1")
        .with_env("KAFKA_PROCESS_ROLES", "broker,controller")
        .with_env("KAFKA_LISTENERS", "PLAINTEXT://:9092,CONTROLLER://:9093")
        .with_env("KAFKA_ADVERTISED_LISTENERS", f"PLAINTEXT://127.0.0.1:{port}")
        .with_env("KAFKA_CONTROLLER_LISTENER_NAMES", "CONTROLLER")
        .with_env(
            "KAFKA_LISTENER_SECURITY_PROTOCOL_MAP", "CONTROLLER:PLAINTEXT,PLAINTEXT:PLAINTEXT"
        )
        .with_env("KAFKA_CONTROLLER_QUORUM_VOTERS", "1@localhost:9093")
        .with_env("KAFKA_INTER_BROKER_LISTENER_NAME", "PLAINTEXT")
        .with_env("KAFKA_OFFSETS_TOPIC_REPLICATION_FACTOR", "1")
        .with_env("KAFKA_AUTO_CREATE_TOPICS_ENABLE", "false")
    )
    container.start()
    try:
        _wait_until_ready(container)
        yield KafkaBroker(f"127.0.0.1:{port}", container)
    finally:
        with contextlib.suppress(Exception):  # the test may have stopped it already
            container.stop()


# ---------------------------------------------------------------------------
# TimescaleDB with PostGIS (task 7.1 pins the tag used by Compose; keep this one in step)
# ---------------------------------------------------------------------------
TIMESCALE_IMAGE = "timescale/timescaledb-ha:pg17.12-ts2.32.2"
TIMESCALE_READY_TIMEOUT_S = 120
POSTGRES_ADMIN_USER = "postgres"
POSTGRES_ADMIN_PASSWORD = "integration-admin"  # noqa: S105 - throwaway container


@dataclass
class TimescaleServer:
    host: str
    port: int
    container: DockerContainer

    def stop(self) -> None:
        self.container.stop()


@dataclass
class TestDatabase:
    """A fresh database on the shared TimescaleDB container, dropped after the test."""

    __test__ = False  # not a test class, despite the name

    server: TimescaleServer
    name: str

    def conninfo(
        self, user: str = POSTGRES_ADMIN_USER, password: str = POSTGRES_ADMIN_PASSWORD
    ) -> str:
        return make_conninfo(
            host=self.server.host,
            port=self.server.port,
            dbname=self.name,
            user=user,
            password=password,
        )

    def sqlalchemy_url(self) -> str:
        return (
            f"postgresql+psycopg://{POSTGRES_ADMIN_USER}:{POSTGRES_ADMIN_PASSWORD}"
            f"@{self.server.host}:{self.server.port}/{self.name}"
        )


def _server_conninfo(server: TimescaleServer, dbname: str = "postgres") -> str:
    return make_conninfo(
        host=server.host,
        port=server.port,
        dbname=dbname,
        user=POSTGRES_ADMIN_USER,
        password=POSTGRES_ADMIN_PASSWORD,
    )


def _wait_for_postgres(server: TimescaleServer) -> None:
    deadline = time.monotonic() + TIMESCALE_READY_TIMEOUT_S
    while time.monotonic() < deadline:
        try:
            with psycopg.connect(_server_conninfo(server), connect_timeout=2) as connection:
                connection.execute("SELECT 1")
            return
        except psycopg.OperationalError:
            time.sleep(1)
    raise TimeoutError("TimescaleDB container did not become ready")


@pytest.fixture(scope="module")
def timescale_server() -> Iterator[TimescaleServer]:
    container = (
        DockerContainer(TIMESCALE_IMAGE)
        .with_exposed_ports(5432)
        .with_env("POSTGRES_PASSWORD", POSTGRES_ADMIN_PASSWORD)
    )
    container.start()
    try:
        server = TimescaleServer(
            container.get_container_host_ip(), int(container.get_exposed_port(5432)), container
        )
        _wait_for_postgres(server)
        yield server
    finally:
        with contextlib.suppress(Exception):
            container.stop()


@pytest.fixture
def database(timescale_server: TimescaleServer) -> Iterator[TestDatabase]:
    name = f"test_{uuid.uuid4().hex[:12]}"
    with psycopg.connect(_server_conninfo(timescale_server), autocommit=True) as admin:
        admin.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
    try:
        yield TestDatabase(timescale_server, name)
    finally:
        with psycopg.connect(_server_conninfo(timescale_server), autocommit=True) as admin:
            admin.execute(sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(name)))
