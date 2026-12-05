"""Tests for the deterministic sample-data seeding the app uses before any bank is connected."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from myner.api import app as api


@pytest.fixture
def client(c):
    api.app.dependency_overrides[api.container] = lambda: c
    with TestClient(api.app) as cl:
        yield cl
    api.app.dependency_overrides.clear()


def test_sample_data_seeds_every_screen(c, client):
    r = client.post("/dev/users/alice/sample-data")
    assert r.status_code == 200
    assert r.json()["seeded"] is True and r.json()["mock"] is True

    # Onboarding is bypassed: a (mock) source is connected.
    sources = client.get("/users/alice/sources").json()
    assert [s for s in sources if s["id"] == "src-sample" and s["mock"] is True]

    # Home: a fresh forecast with a payday and a headline.
    glance = client.get("/users/alice/glance").json()
    assert glance["safe_to_spend"] is not None and glance["currency"] == "EUR"
    assert glance["open_proposals"] >= 1

    # Your money: the charts have data.
    insights = client.get("/users/alice/insights").json()
    assert insights["has_data"] is True
    assert len(insights["runway"]["history"]) == 14

    # Needs you: at least one open proposal with receipts behind it.
    proposals = client.get("/users/alice/proposals?status=open").json()
    assert proposals and all(p["kind"] == "action" for p in proposals)
    assert any(p["evidence"] for p in proposals)

    # Watching: one active watcher with a first run.
    watchers = client.get("/users/alice/watchers").json()
    assert [w for w in watchers if w["id"] == "subscription-check" and w["state"] == "active"]
    assert watchers[0]["runs"]

    # First-look story and its subscriptions chart are written.
    story = client.get("/users/alice/stories/latest?kind=first_look").json()
    assert story["cards"]
    dashboards = client.get("/users/alice/dashboards").json()
    assert any(d["name"] == "subscriptions" for d in dashboards)


def test_sample_data_is_idempotent(c, client):
    first = client.post("/dev/users/alice/sample-data").json()
    second = client.post("/dev/users/alice/sample-data").json()
    assert first["source"] == "src-sample" and second["source"] == "already-present"
    assert len(client.get("/users/alice/proposals?status=open").json()) == len(first["proposals"])
    assert len(client.get("/users/alice/watchers").json()) == 1
