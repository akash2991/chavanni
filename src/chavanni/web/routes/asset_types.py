"""What a custom asset is: read it, or change it on a holding that is already saved."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from chavanni.core.db.connect import write_tx
from chavanni.core.ledger.asset_types import asset_type_of, change_asset_type, manager_of
from chavanni.web.auth import require_full_session
from chavanni.web.routes.common import DbDep, get_config, get_ledger_cache
from chavanni.web.schemas import SqliteId

router = APIRouter()


class AssetTypeRequest(BaseModel):
    asset_type: str | None = Field(
        default=None, description="'property', 'esop', 'pms' or 'cash'. None for a plain custom asset."
    )
    manager: str | None = Field(default=None, description="Who runs a PMS account.")


class AssetTypeDto(BaseModel):
    asset_type: str | None
    manager: str | None = Field(description="Who runs a PMS account. None when not entered.")


@router.get(
    "/api/instruments/{instrument_id}/asset-type", response_model=AssetTypeDto, tags=["portfolio"]
)
def get_asset_type(instrument_id: SqliteId, request: Request, conn: DbDep) -> AssetTypeDto:
    require_full_session(request, conn, get_config(request))
    inst = get_ledger_cache(request).get().instruments.get(instrument_id)
    if inst is None:
        raise HTTPException(status_code=404, detail="This asset isn't in your records.")
    return AssetTypeDto(
        asset_type=asset_type_of(inst.kind, inst.metadata), manager=manager_of(inst.kind, inst.metadata)
    )


@router.patch(
    "/api/instruments/{instrument_id}/asset-type", response_model=AssetTypeDto, tags=["portfolio"]
)
def patch_asset_type(
    instrument_id: SqliteId, body: AssetTypeRequest, request: Request, conn: DbDep
) -> AssetTypeDto:
    require_full_session(request, conn, get_config(request))
    try:
        with write_tx(conn):
            change_asset_type(conn, instrument_id, body.asset_type, body.manager)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return get_asset_type(instrument_id, request, conn)
