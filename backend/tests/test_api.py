import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from copy import deepcopy
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.main import Settings, create_app
from app.workflows.example import EXAMPLE_ID

WORKFLOWS = "/api/v1/workflows"


@pytest.fixture
def settings(tmp_path):
    return Settings(tmp_path / "test.sqlite3")


@pytest.fixture
def client(settings):
    with TestClient(create_app(settings), base_url="http://localhost") as api:
        yield api


@pytest.fixture
def graph(client):
    return client.get(f"{WORKFLOWS}/{EXAMPLE_ID}").json()["graph"]


def test_health_status_and_openapi(client):
    health = client.get("/api/v1/health")
    assert health.json() == {"status": "ok", "database": "ok"}
    assert health.headers["X-Request-Id"]
    assert health.headers["Cache-Control"] == "no-store"
    status = client.get("/api/v1/status").json()
    assert status["mode"] == "design"
    assert status["execution_enabled"] is False
    assert status["schema_version"] == 1
    schema = client.get("/api/v1/openapi.json").json()
    update_responses = schema["paths"][f"{WORKFLOWS}/{{workflow_id}}"]["put"]["responses"]
    assert update_responses["409"]["content"]["application/json"]["schema"]["$ref"].endswith("/ErrorResponse")
    assert update_responses["422"]["content"]["application/json"]["schema"]["$ref"].endswith("/ErrorResponse")
    assert client.get("/api/v1/docs").status_code == 200


def test_seed_and_pagination(client, graph):
    assert client.post(f"{WORKFLOWS}/validate", json=graph).json() == {"valid": True, "issues": []}
    client.post(WORKFLOWS, json={"name": "Synthetic flow", "graph": graph}).raise_for_status()
    listing = client.get(WORKFLOWS, params={"limit": 1}).json()
    assert listing["items"][0]["name"] == "Synthetic flow"
    assert listing["next_offset"] == 1
    assert "graph" not in listing["items"][0]
    next_page = client.get(WORKFLOWS, params={"limit": 1, "offset": 1}).json()
    assert next_page["items"][0]["id"] == str(EXAMPLE_ID)
    assert next_page["next_offset"] is None


def test_create_update_and_restart(client, settings, graph):
    create = client.post(WORKFLOWS, json={"name": "  First draft  ", "graph": graph})
    assert create.status_code == 201
    data = create.json()
    url = f"{WORKFLOWS}/{data['id']}"
    assert client.get(url).json()["name"] == "First draft"
    assert data["version"] == 1 and not data["is_example"]
    graph["nodes"][1]["description"] = "Revised"
    changed = client.put(url, json={"name": "Ready quote", "version": 1, "graph": graph, "status": "ready"})
    assert changed.status_code == 200
    with TestClient(create_app(settings), base_url="http://localhost") as restarted:
        current = restarted.get(url).json()
    assert current["version"] == 2 and current["status"] == "ready"
    assert current["graph"]["nodes"][1]["description"] == "Revised"
    assert changed.json() == current


def test_concurrent_updates_one_wins(client, graph, settings):
    record = client.post(WORKFLOWS, json={"name": "Original", "graph": graph}).json()
    url = f"{WORKFLOWS}/{record['id']}"

    def update(name):
        return client.put(url, json={"name": name, "graph": graph, "version": 1})

    with ThreadPoolExecutor(max_workers=2) as pool:
        replies = list(pool.map(update, ("Editor 1", "Editor 2")))
    assert sorted(response.status_code for response in replies) == [200, 409]
    loser = next(response.json() for response in replies if response.status_code == 409)
    assert loser["detail"]["code"] == "version_conflict"
    assert loser["detail"]["current_version"] == 2
    with closing(sqlite3.connect(settings.database)) as connection:
        versions = connection.execute(
            "SELECT version FROM workflow_revisions WHERE workflow_id = ? ORDER BY version", (record["id"],)
        )
        assert versions.fetchall() == [(1,), (2,)]
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []


def test_not_found_and_malformed_request(client, graph):
    assert client.get(f"{WORKFLOWS}/{uuid4()}").json()["detail"]["code"] == "not_found"
    assert client.put(f"{WORKFLOWS}/{uuid4()}", json={"name": "Test", "graph": graph, "version": 1}).status_code == 404
    assert client.get(f"{WORKFLOWS}/invalid-id").status_code == 422
    response = client.post(WORKFLOWS, content=b"{broken", headers={"Content-Type": "application/json"})
    assert response.status_code == 422
    assert response.json()["detail"]["code"] == "invalid_input"
    assert "broken" not in response.text


@pytest.mark.parametrize("mutation", ["unknown_type", "unknown_config", "bad_id", "out_of_range"])
def test_reject_invalid_node_payload(client, graph, mutation):
    node = graph["nodes"][0]
    if mutation == "unknown_type":
        node["type"] = "script"
    elif mutation == "unknown_config":
        node["config"]["command"] = "synthetic"
    elif mutation == "bad_id":
        node["id"] = "space allowed?"
    else:
        node["position"]["y"] = 200_000
    response = client.post(WORKFLOWS, json={"name": "Invalid", "graph": graph})
    assert response.status_code == 422 and response.json()["detail"]["code"] == "invalid_input"


def test_ready_save_requires_valid_graph_but_draft_is_saved(client, graph):
    graph["edges"] = [edge for edge in graph["edges"] if edge["source_handle"] != "yes"]
    response = client.post(WORKFLOWS, json={"name": "Invalid ready", "status": "ready", "graph": graph})
    assert response.status_code == 422
    assert "invalid_branches" in {item["code"] for item in response.json()["detail"]["validation"]["issues"]}
    draft = client.post(WORKFLOWS, json={"name": "Draft", "graph": graph}).json()
    result = client.get(f"{WORKFLOWS}/{draft['id']}").json()
    assert not result["validation"]["valid"]
    assert result["status"] == "draft"
    rejected = client.put(f"{WORKFLOWS}/{draft['id']}", json={
        "name": "Draft", "version": 1, "status": "ready", "graph": graph,
    })
    assert rejected.status_code == 422
    assert client.get(f"{WORKFLOWS}/{draft['id']}").json()["version"] == 1


@pytest.mark.parametrize("mutation,code", [
    ("missing_start", "missing_start"),
    ("duplicate_start", "multiple_starts"),
    ("missing_end", "missing_end"),
    ("bad_reference", "missing_reference"),
    ("duplicate_edge", "duplicate_connection"),
    ("isolation", "isolated_node"),
    ("isolation", "unreachable_node"),
    ("cycle", "cycle"),
    ("bad_branch", "invalid_branches"),
    ("bad_handle", "incompatible_connection"),
    ("duplicate_node_id", "duplicate_node_id"),
    ("duplicate_edge_id", "duplicate_edge_id"),
    ("shared_id", "shared_id"),
    ("no_approval_role", "missing_approval_role"),
    ("no_rule", "missing_rule"),
])
def test_graph_validation(client, graph, mutation, code):
    nodes, edges = graph["nodes"], graph["edges"]
    if mutation == "missing_start":
        nodes.pop(0)
    elif mutation == "missing_end":
        nodes.pop()
    elif mutation in {"duplicate_start", "duplicate_node_id"}:
        node = deepcopy(nodes[0])
        if mutation == "duplicate_start":
            node["id"] = "extra-start"
        nodes.append(node)
    elif mutation == "bad_reference":
        edges[0]["source"] = "unknown"
    elif mutation in {"duplicate_edge", "duplicate_edge_id"}:
        edge = deepcopy(edges[0])
        if mutation == "duplicate_edge":
            edge["id"] = "extra-edge"
        edges.append(edge)
    elif mutation == "isolation":
        nodes.append({"id": "loner", "name": "Isolated", "type": "task", "position": {"x": 0, "y": 0}})
    elif mutation == "cycle":
        edges[-1]["target"] = "budget"
    elif mutation == "bad_branch":
        edges[3]["source_handle"] = "no"
    elif mutation == "bad_handle":
        edges[0]["source_handle"] = "yes"
    elif mutation == "shared_id":
        edges[0]["id"] = nodes[0]["id"]
    elif mutation == "no_approval_role":
        nodes[4]["config"]["role"] = " "
    elif mutation == "no_rule":
        nodes[3]["config"]["rule"] = " "
    result = client.post(f"{WORKFLOWS}/validate", json=graph).json()
    assert not result["valid"]
    assert code in {issue["code"] for issue in result["issues"]}


def test_reject_missing_references_in_drafts(client, graph):
    graph["edges"][0]["target"] = "missing"
    response = client.post(WORKFLOWS, json={"name": "Bad reference", "graph": graph})
    assert response.status_code == 422 and response.json()["detail"]["code"] == "invalid_graph"


def test_host_origin_and_content_type(client, graph):
    assert client.get("/api/v1/health", headers={"Host": "invalid.example"}).status_code == 400
    assert client.post(f"{WORKFLOWS}/validate", json=graph, headers={"Origin": "http://invalid.example"}).status_code == 403
    assert client.post(f"{WORKFLOWS}/validate", content=b"{}").status_code == 415
    assert client.post(f"{WORKFLOWS}/validate", json=graph, headers={"Origin": "http://localhost"}).status_code == 200

