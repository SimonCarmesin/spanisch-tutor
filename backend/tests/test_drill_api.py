import httpx
import pytest

from tests.conftest import FakeLLM
from tutor.api.v1.schemas import MAX_DRILL_ANSWER_LENGTH
from tutor.errors import LLMRateLimitError


async def start_round(client: httpx.AsyncClient, **body: object) -> dict[str, object]:
    response = await client.post("/api/v1/drills", json=body)
    assert response.status_code == 201, response.text
    data: dict[str, object] = response.json()
    return data


async def test_requires_token(anon_client: httpx.AsyncClient) -> None:
    response = await anon_client.post("/api/v1/drills", json={})
    assert response.status_code == 401


async def test_start_round_never_sends_solutions(client: httpx.AsyncClient) -> None:
    response = await client.post("/api/v1/drills", json={})

    assert response.status_code == 201
    assert "mercado" not in response.text  # spanische Lösung steht nirgends im Payload
    data = response.json()
    assert data["direction"] == "de_es"
    assert data["items"][0]["solution"] is None
    assert data["items"][0]["hints"] == []


async def test_full_item_flow(client: httpx.AsyncClient, fake_llm: FakeLLM) -> None:
    data = await start_round(client)
    round_id = data["round_id"]
    item = data["items"][0]  # type: ignore[index]
    base = f"/api/v1/drills/{round_id}/items/{item['id']}"

    hint = await client.post(f"{base}/hints")
    assert hint.status_code == 200
    assert hint.json()["level"] == 1

    attempt = await client.post(f"{base}/attempts", json={"answer": "Ayer fui al mercado"})
    assert attempt.status_code == 200
    assert attempt.json() == {
        "verdict": "correct",
        "graded_by": "rule",
        "corrections": [],
        "completed": True,
        "attempts_left": 0,
        "solution": "Ayer fui al mercado.",
    }

    again = await client.post(f"{base}/attempts", json={"answer": "Ayer fui al mercado"})
    assert again.status_code == 409
    assert again.json()["code"] == "drill_item_completed"

    summary = await client.post(f"/api/v1/drills/{round_id}/end")
    assert summary.status_code == 200
    assert summary.json()["score"] == 0.75


@pytest.mark.parametrize(
    "answer", ["", "   ", "x" * (MAX_DRILL_ANSWER_LENGTH + 1)], ids=["leer", "leerraum", "zu lang"]
)
async def test_answer_is_validated(client: httpx.AsyncClient, answer: str) -> None:
    data = await start_round(client)
    item = data["items"][0]  # type: ignore[index]
    response = await client.post(
        f"/api/v1/drills/{data['round_id']}/items/{item['id']}/attempts", json={"answer": answer}
    )
    assert response.status_code == 422


@pytest.mark.parametrize("size", [0, 13])
async def test_round_size_is_bounded(client: httpx.AsyncClient, size: int) -> None:
    response = await client.post("/api/v1/drills", json={"size": size})
    assert response.status_code == 422


async def test_unknown_round_is_404(client: httpx.AsyncClient) -> None:
    response = await client.get("/api/v1/drills/00000000-0000-0000-0000-000000000000")
    assert response.status_code == 404
    assert response.json()["code"] == "drill_round_not_found"


async def test_llm_rate_limit_maps_to_429(client: httpx.AsyncClient, fake_llm: FakeLLM) -> None:
    fake_llm.drill_batch = LLMRateLimitError("ausgelastet")
    response = await client.post("/api/v1/drills", json={})
    assert response.status_code == 429
