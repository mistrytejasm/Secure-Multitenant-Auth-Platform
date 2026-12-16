import base64
import json
import time
import uuid

import jwt
import pytest
from pydantic import TypeAdapter, ValidationError

from app.core.config import settings
from app.core.security import (
    create_access_token,
    create_mfa_challenge_token,
    decode_access_token,
    decode_token,
    hash_password,
    hash_token,
    verify_password,
)
from app.schemas.auth import StrongPassword

UID, TID = uuid.uuid4(), uuid.uuid4()


def test_argon2id_hash_and_verify():
    h = hash_password("Correct-Horse-9-Battery")
    assert h.startswith("$argon2id$")
    assert verify_password("Correct-Horse-9-Battery", h)
    assert not verify_password("wrong", h)
    assert not verify_password("anything", None)


def test_token_hash_is_sha256_hex():
    assert len(hash_token("abc")) == 64 and hash_token("abc") != hash_token("abd")


def test_access_token_roundtrip_has_required_claims():
    claims = decode_access_token(create_access_token(UID, TID, "Admin"))
    assert claims["sub"] == str(UID) and claims["tid"] == str(TID) and claims["type"] == "access"
    assert {"jti", "iat", "exp", "iss", "aud"} <= claims.keys()


def _forge(payload: dict, alg_header: dict) -> str:
    enc = lambda d: base64.urlsafe_b64encode(json.dumps(d).encode()).rstrip(b"=").decode()  # noqa: E731
    return f"{enc(alg_header)}.{enc(payload)}."


def test_alg_none_rejected():
    claims = decode_access_token(create_access_token(UID, TID, "Admin"))
    with pytest.raises(jwt.InvalidTokenError):
        decode_access_token(_forge(claims, {"alg": "none", "typ": "JWT"}))


@pytest.mark.parametrize(
    "override",
    [{"iss": "evil"}, {"aud": "other-api"}, {"exp": int(time.time()) - 10}, {"type": "refresh"}],
)
def test_wrong_claims_rejected(override):
    base = {
        "sub": str(UID),
        "tid": str(TID),
        "role": "Admin",
        "type": "access",
        "jti": "x",
        "iss": settings.JWT_ISSUER,
        "aud": settings.JWT_AUDIENCE,
        "iat": int(time.time()),
        "exp": int(time.time()) + 60,
    }
    token = jwt.encode({**base, **override}, settings.JWT_SECRET_KEY, algorithm="HS256")
    with pytest.raises(jwt.InvalidTokenError):
        decode_access_token(token)


def test_wrong_signing_key_rejected():
    token = jwt.encode({"sub": str(UID)}, "not-the-key", algorithm="HS256")
    with pytest.raises(jwt.InvalidTokenError):
        decode_access_token(token)


def test_mfa_challenge_token_cannot_be_used_as_access_token():
    challenge = create_mfa_challenge_token(UID, TID)
    with pytest.raises(jwt.InvalidTokenError):
        decode_access_token(challenge)
    assert decode_token(challenge, "mfa_challenge")["sub"] == str(UID)


@pytest.mark.parametrize("pw", ["short1!A", "alllowercase", "aaaaaaaaaaaaaaaaaaaa", "abcdefghij12"])
def test_password_policy_rejects_weak(pw):
    with pytest.raises(ValidationError):
        TypeAdapter(StrongPassword).validate_python(pw)


@pytest.mark.parametrize("pw", ["Sup3r-Secure-Passw0rd!", "correct horse battery staple"])
def test_password_policy_accepts_strong(pw):
    assert TypeAdapter(StrongPassword).validate_python(pw) == pw
