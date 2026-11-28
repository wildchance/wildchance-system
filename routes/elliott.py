"""Elliott wave scout (ops token): GET /elliott (all markets) · GET /elliott/{symbol}."""

import asyncio

from fastapi import APIRouter

router = APIRouter(prefix="/elliott", tags=["elliott"])


@router.get("")
async def grid(force: bool = False):
    from services import elliott, signal_lab
    res = await asyncio.gather(*(elliott.for_symbol(s, force) for s in signal_lab.UNIVERSE), return_exceptions=True)
    rows = [r for r in res if isinstance(r, dict)]
    return {"markets": len(rows), "lines": [elliott.line(r) for r in rows], "reads": rows}


@router.get("/{symbol}")
async def one(symbol: str, force: bool = False):
    from services import elliott
    r = await elliott.for_symbol(symbol, force)
    return {**r, "line": elliott.line(r)}
