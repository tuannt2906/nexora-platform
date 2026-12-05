"""Probe registered connections through their engine adapters."""

from __future__ import annotations

from nexora_control_plane.db import ConnectionRow
from nexora_control_plane.schemas import ConnectionHealth
from nexora_core.engines import AdapterRegistry, HealthReport, HealthState


async def probe_connection(registry: AdapterRegistry, row: ConnectionRow) -> ConnectionHealth:
    """Health of one connection. Never raises: problems become a health result."""
    spec = row.to_spec()
    try:
        adapter = registry.create(spec)
    except Exception as exc:
        report = HealthReport(state=HealthState.UNKNOWN, detail=f"adapter unavailable: {exc}")
        return ConnectionHealth(name=row.name, kind=spec.kind, maturity="planned", health=report)
    try:
        report = await adapter.health()
    finally:
        await adapter.aclose()
    return ConnectionHealth(
        name=row.name, kind=spec.kind, maturity=adapter.descriptor.maturity.value, health=report
    )
