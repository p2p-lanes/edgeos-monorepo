"""SimpleFI test credentials shaped like real API keys (JWT with a merchant_id)."""

import base64
import json

TEST_SIMPLEFI_MERCHANT_ID = "6a0000000000000000000001"


def simplefi_test_api_key(merchant_id: str | None = TEST_SIMPLEFI_MERCHANT_ID) -> str:
    def segment(value: dict) -> str:
        raw = json.dumps(value, separators=(",", ":")).encode()
        return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()

    claims: dict = {"role": "checkout"}
    if merchant_id is not None:
        claims["merchant_id"] = merchant_id
    return f"{segment({'alg': 'HS256', 'typ': 'JWT'})}.{segment(claims)}.signature"


TEST_SIMPLEFI_API_KEY = simplefi_test_api_key()
