import uuid

import jwt

from app.core.security import (
    api_key_digest,
    constant_time_key_match,
    create_access_token,
    decode_access_token,
    generate_api_key,
    hash_password,
    verify_password,
)


def test_password_hash_round_trip() -> None:
    digest = hash_password("a secure password")
    assert digest != "a secure password"
    assert verify_password("a secure password", digest)
    assert not verify_password("wrong password", digest)


def test_api_keys_are_prefixed_and_hashed() -> None:
    raw, prefix, digest = generate_api_key("live")
    assert raw.startswith("sk_live_")
    assert prefix == raw[:20]
    assert digest == api_key_digest(raw)
    assert constant_time_key_match(raw, digest)
    assert not constant_time_key_match(raw + "x", digest)
    assert raw not in digest


def test_access_token_round_trip_and_rejects_wrong_type() -> None:
    user_id = uuid.uuid4()
    claims = decode_access_token(create_access_token(user_id))
    assert claims.user_id == user_id
    assert claims.jti
    assert claims.expires_at > claims.issued_at
    wrong = jwt.encode(
        {"sub": str(user_id), "type": "refresh"},
        "test-jwt-secret-that-is-definitely-long-enough",
        algorithm="HS256",
    )
    try:
        decode_access_token(wrong)
    except jwt.InvalidTokenError:
        pass
    else:
        raise AssertionError("refresh token was accepted as an access token")
