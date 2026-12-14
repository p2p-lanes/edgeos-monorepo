from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict, Field
from starlette.concurrency import run_in_threadpool

from app.core.dependencies.users import CurrentWriter
from app.services.simplefi.account import (
    SimpleFIAccountError,
    lookup_simplefi_account,
    simplefi_account_http_error,
)

router = APIRouter(prefix="/simplefi", tags=["simplefi"])


class SimpleFIAccountLookup(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    api_key: str = Field(min_length=1)


class SimpleFIAccountPublic(BaseModel):
    merchant_id: str
    merchant_name: str
    webhook_public_key: str


@router.post("/account-lookup", response_model=SimpleFIAccountPublic)
async def lookup_account(
    lookup_in: SimpleFIAccountLookup,
    _current_user: CurrentWriter,
) -> SimpleFIAccountPublic:
    """Which SimpleFI merchant an API key belongs to (BO only).

    Lets the backoffice name the account as soon as a key is pasted, before
    it is saved. Saving a popup or sales flow runs the same lookup and stores
    the result. POST so the key never lands in a URL or an access log.
    """
    try:
        account = await run_in_threadpool(lookup_simplefi_account, lookup_in.api_key)
    except SimpleFIAccountError as exc:
        raise simplefi_account_http_error(exc) from None
    return SimpleFIAccountPublic(
        merchant_id=account.merchant_id,
        merchant_name=account.merchant_name,
        webhook_public_key=account.webhook_public_key,
    )
