import json
import re

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from treasury_auctions import api, config, pipeline, store
from treasury_auctions.quality import DataQualityError


@pytest.fixture
def client(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    monkeypatch.delenv("AUCTIONS_API_KEY", raising=False)
    return TestClient(api.app)


@pytest.fixture
def loaded(client, sample):
    """A database whose latest auction was weak and happened today."""
    auctions = sample["auctions"].copy()
    last = auctions.index[-1]
    auctions.loc[last, "auction_date"] = pd.Timestamp.now().normalize()
    auctions.loc[last, "label"] = "weak"
    with store.connect(config.DATA_DIR) as con:
        store.save(con, {"auctions": auctions, "forecast": sample["forecast"]})
    return client


def test_no_data_yet(client):
    assert client.get("/health").json() == {"status": "ok"}
    assert client.get("/alerts").status_code == 404


def test_an_alert_is_sent_once(loaded):
    waiting = loaded.get("/alerts").json()
    assert waiting["count"] >= 1
    alert = waiting["alerts"][-1]
    assert "weak demand" in alert["message"]
    body = {"cusip": alert["cusip"], "auction_date": alert["auction_date"]}
    assert loaded.post("/alerts/sent", json=body).json() == {"sent": True}
    assert loaded.post("/alerts/sent", json=body).json() == {"sent": True}
    assert alert not in loaded.get("/alerts").json()["alerts"]


def test_unknown_alert(loaded):
    body = {"cusip": "NOPE", "auction_date": "2026-01-01"}
    assert loaded.post("/alerts/sent", json=body).status_code == 404


def test_summary(loaded):
    assert "Treasury auctions, week to" in loaded.get("/summary").json()["message"]


def test_api_key(loaded, monkeypatch):
    monkeypatch.setenv("AUCTIONS_API_KEY", "secret")
    assert loaded.get("/summary").status_code == 401
    assert loaded.get("/summary", headers={"X-API-Key": "secret"}).status_code == 200


def test_refresh_reports_bad_data(client, monkeypatch):
    def fail(_):
        raise DataQualityError("no auctions")

    monkeypatch.setattr(pipeline, "refresh", fail)
    response = client.post("/refresh")
    assert response.status_code == 422
    assert "no auctions" in response.json()["detail"]
    assert not api.busy.locked()


def test_full_refresh_is_repeatable(monkeypatch, tmp_path, raw_auctions, sample):
    """Run the whole pipeline twice on the sample, without the network."""
    inputs = (raw_auctions, sample["yields"], sample["upcoming"])
    monkeypatch.setattr(pipeline, "download", lambda: inputs)
    first, second = pipeline.refresh(tmp_path), pipeline.refresh(tmp_path)
    assert first["new_auctions"] == len(raw_auctions)
    assert second["new_auctions"] == 0
    published = store.read_csvs(tmp_path / "published")
    assert set(published) == set(store.TABLES)
    monkeypatch.setattr(pipeline, "download", lambda: (raw_auctions.head(500), *inputs[1:]))
    with pytest.raises(DataQualityError):
        pipeline.refresh(tmp_path)


def test_a_locked_csv_does_not_lose_the_results(monkeypatch, tmp_path, raw_auctions, sample):
    inputs = (raw_auctions, sample["yields"], sample["upcoming"])
    tables = {name: sample[name] for name in store.TABLES}
    monkeypatch.setattr(pipeline, "download", lambda: inputs)
    monkeypatch.setattr(pipeline, "analyse", lambda *_: tables)
    monkeypatch.setattr(store.time, "sleep", lambda _: None)

    def locked(*_):
        raise PermissionError

    monkeypatch.setattr(store.os, "replace", locked)
    assert pipeline.refresh(tmp_path)["dashboard_updated"] is False
    with store.connect(tmp_path) as con:
        assert len(store.load(con, "auctions")) == len(raw_auctions)


def test_n8n_workflow_matches_the_api():
    workflow = json.loads((config.ROOT / "n8n" / "treasury_auctions.json").read_text("utf-8"))
    names = {node["name"] for node in workflow["nodes"]}
    for source, outputs in workflow["connections"].items():
        assert source in names
        assert {link["node"] for branch in outputs["main"] for link in branch} <= names
    called = set()
    for node in workflow["nodes"]:
        found = re.search(r"api_url \}\}(/[\w/]+)", str(node["parameters"].get("url", "")))
        if found:
            called.add((node["parameters"]["method"].lower(), found[1]))
    paths = api.app.openapi()["paths"]
    assert called
    assert all(method in paths[path] for method, path in called)
