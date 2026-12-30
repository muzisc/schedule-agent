"""知识库文档维护：新增、切块、检索、删除。"""

from fastapi.testclient import TestClient


def test_knowledge_doc_crud(client: TestClient, auth_headers: dict):
    payload = {
        "title": "校车东门上车说明",
        "category": "通勤",
        "content": "去天目湖校区的班车在东门上车，需要刷校园卡，建议提前十分钟到站。",
    }
    created = client.post("/api/knowledge/docs", json=payload, headers=auth_headers)
    assert created.status_code == 200, created.text
    doc = created.json()["data"]
    assert doc["id"] > 0
    assert doc["chunk_count"] >= 1

    listed = client.get("/api/knowledge/docs", headers=auth_headers).json()["data"]
    assert any(item["id"] == doc["id"] for item in listed)

    detail = client.get(f"/api/knowledge/docs/{doc['id']}", headers=auth_headers)
    assert detail.status_code == 200, detail.text
    detail_data = detail.json()["data"]
    assert "东门上车" in detail_data["content"]
    assert detail_data["chunks"]

    found = client.get(
        "/api/knowledge/search",
        params={"q": "天目湖 班车 东门"},
        headers=auth_headers,
    ).json()["data"]
    assert any("校车东门上车说明" in item["source"] for item in found)

    assert (
        client.delete(f"/api/knowledge/docs/{doc['id']}", headers=auth_headers).status_code
        == 200
    )
    assert (
        client.get(f"/api/knowledge/docs/{doc['id']}", headers=auth_headers).status_code
        == 404
    )
    listed = client.get("/api/knowledge/docs", headers=auth_headers).json()["data"]
    assert all(item["id"] != doc["id"] for item in listed)

    found = client.get(
        "/api/knowledge/search",
        params={"q": "天目湖 班车 东门"},
        headers=auth_headers,
    ).json()["data"]
    assert all("校车东门上车说明" not in item["source"] for item in found)


def test_knowledge_doc_validation_and_missing_delete(client: TestClient, auth_headers: dict):
    bad = client.post(
        "/api/knowledge/docs",
        json={"title": "短", "content": "太短"},
        headers=auth_headers,
    )
    assert bad.status_code == 422

    missing = client.delete("/api/knowledge/docs/999999", headers=auth_headers)
    assert missing.status_code == 404
