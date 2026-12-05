"""Data asset catalog over HTTP."""

from __future__ import annotations

from cp_support import TRINO_BODY
from fastapi.testclient import TestClient


def _asset(name: str = "sales.orders", **extra: object) -> dict[str, object]:
    return {"name": name, "kind": "table", **extra}


def test_asset_crud_and_audit(client: TestClient) -> None:
    client.post("/api/v1/connections", json=TRINO_BODY)
    created = client.post(
        "/api/v1/catalog/assets",
        json=_asset(
            connection="trino-main",
            description="All orders",
            owner="sales-team",
            tags=["pii", "gold", "pii"],
        ),
    )
    assert created.status_code == 201
    body = created.json()
    assert body["tags"] == ["gold", "pii"]  # de-duplicated and sorted
    assert body["connection"] == "trino-main"
    assert body["created_by"] == "token:bootstrap"

    assert client.get("/api/v1/catalog/assets/sales.orders").json()["owner"] == "sales-team"
    updated = client.patch(
        "/api/v1/catalog/assets/sales.orders",
        json={"description": "Orders, cleaned", "tags": ["gold"]},
    )
    assert updated.json()["description"] == "Orders, cleaned"
    assert updated.json()["updated_at"] >= body["updated_at"]
    assert client.delete("/api/v1/catalog/assets/sales.orders").status_code == 204
    assert client.get("/api/v1/catalog/assets/sales.orders").status_code == 404
    assert client.delete("/api/v1/catalog/assets/sales.orders").status_code == 404

    actions = [
        e["action"]
        for e in client.get("/api/v1/audit-events", params={"limit": 500}).json()
        if e["action"].startswith("asset.")
    ]
    assert sorted(actions) == ["asset.created", "asset.deleted", "asset.updated"]


def test_validation(client: TestClient) -> None:
    assert client.post("/api/v1/catalog/assets", json=_asset()).status_code == 201
    assert client.post("/api/v1/catalog/assets", json=_asset()).status_code == 409
    for bad in (
        _asset("Bad Name"),
        {"name": "ok.name", "kind": "spreadsheet"},
        _asset("tagged", tags=["Has Space"]),
        _asset("extra", unknown=1),
        _asset("noconn", connection="does-not-exist"),
    ):
        assert client.post("/api/v1/catalog/assets", json=bad).status_code == 422, bad
    assert (
        client.patch(
            "/api/v1/catalog/assets/sales.orders", json={"connection": "does-not-exist"}
        ).status_code
        == 422
    )
    assert client.patch("/api/v1/catalog/assets/missing", json={"owner": "x"}).status_code == 404


def test_search_filters_and_pagination(client: TestClient) -> None:
    client.post("/api/v1/connections", json=TRINO_BODY)
    for i in range(5):
        client.post(
            "/api/v1/catalog/assets",
            json=_asset(f"sales.table{i}", tags=["gold"] if i % 2 == 0 else ["raw"]),
        )
    client.post(
        "/api/v1/catalog/assets",
        json={"name": "events.clicks", "kind": "topic", "connection": "trino-main", "owner": "web"},
    )
    client.post(
        "/api/v1/catalog/assets",
        json=_asset("fin.percent_100", description="100% of 'quoted' _text_"),
    )

    everything = client.get("/api/v1/catalog/assets", params={"limit": 3})
    assert len(everything.json()) == 3
    assert everything.headers["x-total-count"] == "7"
    page2 = client.get("/api/v1/catalog/assets", params={"limit": 3, "offset": 3}).json()
    assert len(page2) == 3

    def names(**params: object) -> list[str]:
        return [a["name"] for a in client.get("/api/v1/catalog/assets", params=params).json()]

    assert names(kind="topic") == ["events.clicks"]
    assert names(connection="trino-main") == ["events.clicks"]
    assert names(tag="gold") == ["sales.table0", "sales.table2", "sales.table4"]
    assert names(q="TABLE1") == ["sales.table1"]  # case-insensitive substring
    assert names(q="100%") == ["fin.percent_100"]  # LIKE wildcards are escaped
    assert names(q="nothing-matches") == []
    paged_tag = client.get(
        "/api/v1/catalog/assets", params={"tag": "gold", "limit": 2, "offset": 2}
    )
    assert paged_tag.headers["x-total-count"] == "3"
    assert len(paged_tag.json()) == 1


def test_connection_with_assets_cannot_be_deleted(client: TestClient) -> None:
    client.post("/api/v1/connections", json=TRINO_BODY)
    client.post("/api/v1/catalog/assets", json=_asset(connection="trino-main"))
    blocked = client.delete("/api/v1/connections/trino-main")
    assert blocked.status_code == 409
    assert blocked.json()["error"]["details"] == {"assets": 1}
    client.patch("/api/v1/catalog/assets/sales.orders", json={"clear_connection": True})
    assert client.delete("/api/v1/connections/trino-main").status_code == 204
