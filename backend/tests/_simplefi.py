"""SimpleFI test helpers: API keys shaped like real ones and an in-memory fake.

Every test runs against ``FakeSimpleFI`` (see the autouse ``simplefi`` fixture
in ``conftest.py``): the real ``SimpleFIClient`` sends its HTTP requests to the
fake instead of the network. Seed provider state with ``add_payment_request``,
``add_installment_plan`` and ``set_status``; force errors with ``fail_next``;
inspect traffic with ``requests``. Unknown resources answer 404 at once.
"""

import base64
import itertools
import json
import re
from dataclasses import dataclass, field
from typing import Any

import httpx

TEST_SIMPLEFI_MERCHANT_ID = "6a0000000000000000000001"
TEST_SIMPLEFI_MERCHANT_NAME = "Test Merchant"
# A valid sfwhpk_ key (Ed25519 public key of 32 bytes of 0x01).
TEST_SIMPLEFI_WEBHOOK_PUBLIC_KEY = "sfwhpk_iojj3XQJ8ZX9UtstPLpdcspnCb8dlBIb83SIAbQPb1w"


def simplefi_test_api_key(merchant_id: str | None = TEST_SIMPLEFI_MERCHANT_ID) -> str:
    def segment(value: dict) -> str:
        raw = json.dumps(value, separators=(",", ":")).encode()
        return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()

    claims: dict = {"role": "checkout"}
    if merchant_id is not None:
        claims["merchant_id"] = merchant_id
    return f"{segment({'alg': 'HS256', 'typ': 'JWT'})}.{segment(claims)}.signature"


TEST_SIMPLEFI_API_KEY = simplefi_test_api_key()

# SimpleFI spells the cancelled status differently per resource.
_CANCELLED = {"payment_requests": "canceled", "installment_plans": "cancelled"}
_CANCELLABLE = {"pending"}
_MERCHANT_ROUTE = re.compile(r"^/merchants/me(/notification_webhook_public_key)?$")
_ROUTE = re.compile(r"^/(payment_requests|installment_plans)(?:/([^/]+))?(/cancel)?$")


@dataclass
class _Failure:
    method: str
    path_prefix: str
    status_code: int


@dataclass
class FakeSimpleFI:
    """In-memory SimpleFI API: payment requests and installment plans."""

    payment_requests: dict[str, dict[str, Any]] = field(default_factory=dict)
    installment_plans: dict[str, dict[str, Any]] = field(default_factory=dict)
    # merchant_id -> {"name": ..., "public_key": ...}; an API key belongs to
    # the merchant named by its merchant_id claim.
    merchants: dict[str, dict[str, Any]] = field(
        default_factory=lambda: {
            TEST_SIMPLEFI_MERCHANT_ID: {
                "name": TEST_SIMPLEFI_MERCHANT_NAME,
                "public_key": TEST_SIMPLEFI_WEBHOOK_PUBLIC_KEY,
            }
        }
    )
    requests: list[httpx.Request] = field(default_factory=list)
    _failures: list[_Failure] = field(default_factory=list)
    _ids: itertools.count = field(default_factory=lambda: itertools.count(1))

    # -- seeding ---------------------------------------------------------

    def add_payment_request(
        self, resource_id: str | None = None, *, status: str = "pending", **fields: Any
    ) -> str:
        record_id = resource_id or f"fake-pr-{next(self._ids)}"
        self.payment_requests[record_id] = {
            "id": record_id,
            "status": status,
            "merchant_id": TEST_SIMPLEFI_MERCHANT_ID,
            "checkout_v2_url": f"https://simplefi.test/checkout/{record_id}",
            **fields,
        }
        return record_id

    def add_installment_plan(
        self, resource_id: str | None = None, *, status: str = "pending", **fields: Any
    ) -> str:
        record_id = resource_id or f"fake-plan-{next(self._ids)}"
        self.installment_plans[record_id] = {
            "id": record_id,
            "status": status,
            "merchant_id": TEST_SIMPLEFI_MERCHANT_ID,
            "checkout_url": f"https://simplefi.test/plans/{record_id}",
            **fields,
        }
        return record_id

    def set_status(self, resource_id: str, status: str, **fields: Any) -> None:
        record = self.payment_requests.get(resource_id) or self.installment_plans.get(
            resource_id
        )
        if record is None:
            raise KeyError(f"FakeSimpleFI has no resource {resource_id!r}")
        record.update(status=status, **fields)

    def fail_next(
        self, method: str = "", path_prefix: str = "/", status_code: int = 500
    ) -> None:
        """Answer the next matching request with ``status_code``, once."""
        self._failures.append(_Failure(method.upper(), path_prefix, status_code))

    def calls(self, method: str, path_prefix: str = "/") -> list[httpx.Request]:
        return [
            request
            for request in self.requests
            if request.method == method.upper()
            and request.url.path.startswith(path_prefix)
        ]

    # -- transport -------------------------------------------------------

    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self.handle)

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        path = request.url.path

        for failure in self._failures:
            if (not failure.method or failure.method == request.method) and (
                path.startswith(failure.path_prefix)
            ):
                self._failures.remove(failure)
                return httpx.Response(failure.status_code, json={"error": "fake"})

        merchant_route = _MERCHANT_ROUTE.match(path)
        if merchant_route is not None:
            return self._merchant(request, public_key=bool(merchant_route.group(1)))

        match = _ROUTE.match(path)
        if match is None:
            return httpx.Response(404, json={"error": "not found"})
        kind, record_id, cancel = match.groups()
        store = getattr(self, kind)

        if record_id is None:
            if request.method != "POST":
                return httpx.Response(405)
            return self._create(kind, json.loads(request.content or b"{}"))

        record = store.get(record_id)
        if record is None:
            return httpx.Response(404, json={"error": "not found"})
        if cancel:
            if request.method != "PUT":
                return httpx.Response(405)
            if record["status"] not in _CANCELLABLE:
                return httpx.Response(400, json={"error": "not cancellable"})
            record["status"] = _CANCELLED[kind]
            return httpx.Response(200, json=record)
        if request.method != "GET":
            return httpx.Response(405)
        return httpx.Response(200, json=record)

    def _merchant(self, request: httpx.Request, *, public_key: bool) -> httpx.Response:
        if request.method != "GET":
            return httpx.Response(405)
        api_key = request.headers.get("Authorization", "").removeprefix("Bearer ")
        merchant_id = _merchant_claim(api_key)
        merchant = self.merchants.get(merchant_id) if merchant_id else None
        if merchant is None:
            return httpx.Response(401, json={"detail": "Invalid credentials"})
        if public_key:
            return httpx.Response(
                200,
                json={
                    "merchant_id": merchant_id,
                    "public_key": merchant["public_key"],
                    "created_at": "2026-12-01T00:00:00Z",
                },
            )
        return httpx.Response(
            200,
            json={"id": merchant_id, "name": merchant["name"], "slug": "test"},
        )

    def _create(self, kind: str, body: dict[str, Any]) -> httpx.Response:
        if kind == "payment_requests":
            record_id = self.add_payment_request(
                amount=body.get("amount"),
                currency=body.get("currency"),
                reference=body.get("reference"),
            )
            return httpx.Response(200, json=self.payment_requests[record_id])
        record_id = self.add_installment_plan(
            total_amount=body.get("total_amount"),
            currency=body.get("currency"),
            max_installments=body.get("max_installments"),
            reference=body.get("reference"),
            paid_installments_count=0,
        )
        return httpx.Response(200, json=self.installment_plans[record_id])


def _merchant_claim(api_key: str) -> str | None:
    parts = api_key.split(".")
    if len(parts) != 3:
        return None
    try:
        claims = json.loads(
            base64.urlsafe_b64decode(parts[1] + "=" * (-len(parts[1]) % 4))
        )
    except ValueError:
        return None
    return claims.get("merchant_id") if isinstance(claims, dict) else None
