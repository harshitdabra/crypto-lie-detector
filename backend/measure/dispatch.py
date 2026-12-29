"""One entry point that measures a claim, whatever its metric and chain."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from ..config import Settings
from ..net import GetBytes, get_bytes
from . import evm, flows, solana, tron, tvl
from .evm import MeasureError, Transport

NATIVE_DECIMALS = {"tron": 6}  # every other EVM-style chain uses 18


class NotMeasurable(Exception):
    """The claim can't be read automatically (manual metric or no endpoint set)."""


@dataclass
class Readers:
    rpc: Transport = evm._http_transport
    http: GetBytes = get_bytes


def _evm_address(chain: str, address: str) -> str:
    if chain == "tron":
        try:
            return tron.to_hex(address)
        except tron.TronAddressError as exc:
            raise MeasureError("bad address") from exc
    return address


def measure(claim: dict[str, Any], settings: Settings, readers: Readers | None = None) -> float:
    readers = readers or Readers()
    metric = claim["metric"]
    chain = claim["chain"]
    timeout = settings.rpc_timeout_seconds
    if metric == "manual":
        raise NotMeasurable("this claim uses a manual metric; send measured_value with an edit instead")
    if metric == "tvl_usd":
        base = settings.tvl_api_url()
        if base is None:
            raise NotMeasurable("TVL_API_URL is not set")
        return tvl.read_tvl(base, claim["metric_ref"], timeout, readers.http)
    if metric in flows.METRICS:
        base = settings.tvl_api_url()
        if base is None:
            raise NotMeasurable("TVL_API_URL is not set")
        return flows.read_flow(base, metric, claim["metric_ref"], max(timeout, 15.0), readers.http)

    urls = settings.rpc_urls_for(chain)
    if not urls:
        raise NotMeasurable(f"no RPC endpoint is set for chain '{chain}'")
    last: MeasureError | None = None
    for url in urls:  # a second endpoint stands in when the first one fails
        try:
            return _read_onchain(url, metric, chain, claim, timeout, readers)
        except MeasureError as exc:
            last = exc
    raise last if last else MeasureError("RPC request failed")


def _read_onchain(url: str, metric: str, chain: str, claim: dict[str, Any], timeout: float, readers: Readers) -> float:
    token, holder = claim.get("token_address"), claim.get("holder_address")

    if chain == "solana":
        if metric == "spl_total_supply":
            return solana.read_total_supply(url, token, timeout, readers.rpc)
        if metric == "spl_balance":
            return solana.read_balance(url, token, holder, timeout, readers.rpc)
        if metric == "native_balance":
            return solana.read_native_balance(url, holder, timeout, readers.rpc)
        raise NotMeasurable(f"{metric} can't be read on Solana")

    if metric == "erc20_total_supply":
        return evm.read_total_supply(url, _evm_address(chain, token), timeout, readers.rpc)
    if metric == "erc20_cap":
        return evm.read_cap(url, _evm_address(chain, token), timeout, readers.rpc)
    if metric == "erc20_balance":
        return evm.read_balance(url, _evm_address(chain, token), _evm_address(chain, holder), timeout, readers.rpc)
    if metric == "native_balance":
        decimals = NATIVE_DECIMALS.get(chain, 18)
        return evm.read_native_balance(url, _evm_address(chain, holder), decimals, timeout, readers.rpc)
    raise NotMeasurable(f"{metric} can't be read on chain '{chain}'")
