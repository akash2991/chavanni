"""How old the data behind each figure is: the day each statement or export runs up to."""

from __future__ import annotations

from fastapi import APIRouter, Query, Request
from pydantic import BaseModel, Field

from chavanni.core.clock import today_ist
from chavanni.core.data_age import DataAge, build_data_age, data_age_stamp
from chavanni.core.settings import effective_staleness_days
from chavanni.web.auth import require_full_session
from chavanni.web.presenters import _scope_pan
from chavanni.web.routes.common import DbDep, get_config, get_ledger_cache
from chavanni.web.routes.portfolio import _scope_holdings

router = APIRouter()


class DataSourceDto(BaseModel):
    owner_id: str | None = Field(description="`pan_id`, a HUF's own key, or null without an owner.")
    owner: str
    name: str
    up_to: str | None = Field(description="Last day the file covers. Null when it isn't known.")
    basis: str | None = Field(
        description="Where `up_to` comes from: `stated` in the file, `file_name`, `checked` against "
        "the broker's funds statement, `given` by you, or `typed`: when an entry was made by hand."
    )
    days: int | None = Field(description="Days since `up_to`.")
    limit_days: int = Field(description="Older than this is old: the limit in Settings.")
    old: bool
    added_on: str | None = Field(description="Day it was imported. It says nothing about its age.")
    file_id: str | None = Field(description="What `/api/source-files` opens the original by.")
    file_name: str | None


class DataAgeDto(BaseModel):
    """As old as the oldest source it rests on."""

    up_to: str | None
    days: int | None
    old: bool
    not_known: int = Field(description="How many of its sources have no known day.")
    sources: list[int] = Field(description="Their places in the list of sources, oldest first.")


class DataAgeResponse(BaseModel):
    as_of: str
    sources: list[DataSourceDto] = Field(description="Those without a day first, then oldest first.")
    holdings: dict[str, DataAgeDto] = Field(description="By instrument ID.")
    groups: dict[str, DataAgeDto] = Field(description="By group `id` on Holdings, and by `fund_type:<id>` for a fund type.")
    asset_types: dict[str, DataAgeDto] = Field(description="By label in `allocation_rows`.")
    investment_types: dict[str, DataAgeDto] = Field(description="By label in `investment_rows`.")
    assets: dict[str, DataAgeDto] = Field(description="By label in `asset_rows`.")
    people: dict[str, DataAgeDto] = Field(description="By `pan_id`. Holdings only; bank accounts have their own dates.")
    bank_accounts: dict[str, DataAgeDto] = Field(description="By bank account ID.")


@router.get("/api/data-age", response_model=DataAgeResponse, tags=["portfolio"])
def get_data_age(
    request: Request,
    conn: DbDep,
    pan_id: str | None = Query(default=None),
    bucket: str = Query(default="all"),
) -> DataAgeResponse:
    """The day each file runs up to, and the oldest one behind each holding, type and person."""
    cache, cfg, today = get_ledger_cache(request), get_config(request), today_ist()
    require_full_session(request, conn, cfg)
    pan = _scope_pan(conn, pan_id)
    ledger = cache.get(today)
    limits = effective_staleness_days(conn, cfg)

    def build() -> DataAge:
        return build_data_age(
            conn, ledger, cache.replay(ledger), _scope_holdings(cache, ledger, pan, bucket),
            limits, pan=pan, bucket=bucket, everyone=True,
        )

    def key() -> tuple[object, ...]:
        return ("data-age", pan, bucket, data_age_stamp(conn), tuple(sorted(limits.items())))

    age = cache.derived(ledger, key(), build, key_check=key)
    return DataAgeResponse.model_validate(age.payload(today))
