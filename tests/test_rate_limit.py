from app.services.rate_limit import estimate_request_tokens


def test_estimate_includes_input_and_output_budget() -> None:
    payload = {
        "messages": [{"role": "user", "content": "a" * 40}],
        "max_tokens": 90,
    }
    assert estimate_request_tokens(payload) == 100


def test_estimate_accepts_multimodal_text_parts() -> None:
    payload = {
        "messages": [
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": "a" * 20},
                    {"type": "image_url", "image_url": {"url": "data:..."}},
                ],
            }
        ],
        "max_completion_tokens": 10,
    }
    assert estimate_request_tokens(payload) == 15
