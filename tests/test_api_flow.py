import httpx
from conftest import FakeRedis
from fastapi.testclient import TestClient

from app.main import app


def test_register_key_gateway_and_usage(monkeypatch) -> None:
    async def upstream_post(self, url, **kwargs):
        del self, kwargs
        return httpx.Response(
            200,
            request=httpx.Request("POST", url),
            json={
                "id": "chatcmpl-test",
                "object": "chat.completion",
                "model": "mock-model",
                "choices": [
                    {
                        "index": 0,
                        "message": {"role": "assistant", "content": "works"},
                        "finish_reason": "stop",
                    }
                ],
                "usage": {
                    "prompt_tokens": 3,
                    "completion_tokens": 2,
                    "total_tokens": 5,
                },
            },
        )

    monkeypatch.setattr(httpx.AsyncClient, "post", upstream_post)

    with TestClient(app) as client:
        app.state.redis = FakeRedis()
        register = client.post(
            "/auth/register",
            json={
                "name": "Integration User",
                "email": "integration@example.com",
                "password": "a-secure-password",
            },
        )
        assert register.status_code == 201, register.text

        key_response = client.post("/keys", json={"name": "CI", "environment": "test"})
        assert key_response.status_code == 201, key_response.text
        api_key = key_response.json()["key"]
        assert api_key.startswith("sk_test_")

        completion = client.post(
            "/v1/chat/completions",
            headers={"Authorization": f"Bearer {api_key}"},
            json={
                "model": "bangla-chat",
                "messages": [{"role": "user", "content": "hello"}],
                "max_tokens": 20,
            },
        )
        assert completion.status_code == 200, completion.text
        assert completion.json()["choices"][0]["message"]["content"] == "works"

        usage = client.get("/usage/summary")
        assert usage.status_code == 200, usage.text
        assert usage.json()["requests_today"] == 1
        assert usage.json()["total_tokens_today"] == 5
