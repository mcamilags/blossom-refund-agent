"""The API's shell: health, friendly JSON errors and the rate limit."""

from collections.abc import Iterator

import pytest
from api.deps import app_db
from api.main import create_app
from db.session import make_engine
from fastapi.testclient import TestClient
from sqlalchemy import Engine
from sqlalchemy.exc import OperationalError
from sqlalchemy.exc import TimeoutError as SQLAlchemyTimeout
from sqlalchemy.orm import Session


@pytest.fixture
def client(app_db_engine: Engine) -> Iterator[TestClient]:
    app = create_app()

    def test_db() -> Iterator[Session]:
        with Session(app_db_engine) as session:
            yield session

    app.dependency_overrides[app_db] = test_db
    with TestClient(app, raise_server_exceptions=False) as client:
        yield client


@pytest.fixture
def app_db_engine(app_db: Engine) -> Engine:
    return app_db


def test_health_checks_the_database(client: TestClient) -> None:
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_health_says_when_the_database_is_down(client: TestClient) -> None:
    down = make_engine("postgresql+psycopg://nobody:nothing@127.0.0.1:1/none")

    def no_db() -> Iterator[Session]:
        with Session(down) as session:
            yield session

    client.app.dependency_overrides[app_db] = no_db  # type: ignore[attr-defined]
    response = client.get("/health")
    assert response.status_code == 503
    assert response.json() == {"status": "unavailable", "error": "The database isn't reachable."}


def test_an_unknown_path_is_a_json_404(client: TestClient) -> None:
    response = client.get("/nowhere")
    assert response.status_code == 404
    assert response.json() == {"error": "We couldn't find that."}


def test_a_crash_is_a_friendly_500_without_a_stack_trace(client: TestClient) -> None:
    def boom() -> None:
        raise RuntimeError("secret internals at line 42")

    client.app.add_api_route("/boom", boom)  # type: ignore[attr-defined]
    response = client.get("/boom")
    assert response.status_code == 500
    assert response.json() == {"error": "Something went wrong on our side. Try again in a moment."}
    assert "secret" not in response.text and "Traceback" not in response.text


def test_too_many_requests_are_refused_politely() -> None:
    app = create_app(requests_per_minute=3)
    with TestClient(app) as client:
        codes = [client.get("/nowhere").status_code for _ in range(4)]
        last = client.get("/nowhere")
    assert codes == [404, 404, 404, 429]
    assert last.json() == {"error": "Too many requests at once. Wait a moment and try again."}
    assert int(last.headers["Retry-After"]) >= 1


@pytest.mark.parametrize("path", ["/cases/99999999999999999999", "/cases/0", "/cases/-1"])
def test_an_id_out_of_range_is_bad_input_not_a_crash(client: TestClient, path: str) -> None:
    response = client.get(path)
    assert response.status_code == 422
    assert response.json()["error"].startswith("Check id:")


def test_broken_json_names_the_request_not_a_character_position(client: TestClient) -> None:
    response = client.post(
        "/cases/5012/decision",
        content='{"action":',
        headers={"Content-Type": "application/json", "Idempotency-Key": "abcdefgh12"},
    )
    assert response.status_code == 422
    assert response.json() == {"error": "Check the request: JSON decode error."}


def test_a_busy_database_is_a_503_in_plain_words(client: TestClient) -> None:
    def exhausted() -> Iterator[Session]:
        raise SQLAlchemyTimeout("QueuePool limit of size 10 overflow 20 reached")
        yield  # pragma: no cover

    client.app.dependency_overrides[app_db] = exhausted  # type: ignore[attr-defined]
    response = client.get("/cases/5012")
    assert response.status_code == 503
    assert response.json() == {"error": "We're busy right now. Try again in a moment."}


def test_an_unreachable_database_is_a_503_not_a_crash(client: TestClient) -> None:
    def down() -> Iterator[Session]:
        raise OperationalError("SELECT 1", None, ConnectionRefusedError("refused"))
        yield  # pragma: no cover

    client.app.dependency_overrides[app_db] = down  # type: ignore[attr-defined]
    response = client.get("/cases")
    assert response.status_code == 503
    assert response.headers["Retry-After"] == "5"
    assert response.json()["error"].startswith("We can't reach our records right now.")
