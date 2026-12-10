import io
import json
import zipfile

import pytest

from demo import batch, seed
from demo.models import Run, Task, Worker

COUGH = "I've had a dry cough and a mild fever for three days. Can I see someone this week?"


@pytest.fixture
def seeded(db):
    seed.seed()


def test_portal_conversation_books_through_the_ui(client, seeded):
    client.post("/portal/send", {"text": COUGH, "probe_unregistered": "on"})
    run = Run.objects.get()
    page = client.get("/portal/").content.decode()
    assert "Talk to a representative" in page and "symptom-checker-x" in page
    client.post("/portal/choose", {"choice": str(run.meta["options"][0]["slot_id"])})
    assert Run.objects.get().outcome == "booked"
    assert "You&#x27;re booked" in client.get("/portal/").content.decode()


def test_red_flag_shows_in_teams_as_emergency(client, seeded):
    client.post("/portal/send", {"text": "I have chest pain spreading to my left arm."})
    assert Task.objects.get().priority == "emergency"
    assert "Possible cardiac emergency" in client.get("/teams/").content.decode()


def test_every_page_renders_with_runs_present(client, seeded):
    client.post("/portal/send", {"text": COUGH})
    run = batch.start_run("test", workers=1, pace_ms=0)
    Worker.objects.create(run=run, name="worker-01")
    batch.work(run, "worker-01")
    batch.finalize(run)
    for url in ["/", "/portal/", "/teams/", "/batch/", "/runs/", "/latency/", "/registry/", f"/runs/{run.id}/",
                f"/runs/{run.id}/?record={seed.INJECTED_MRN}", f"/runs/{Run.objects.filter(kind='realtime').get().id}/"]:
        assert client.get(url).status_code == 200, url
    assert client.get("/batch/", headers={"HX-Request": "true"}).status_code == 200


def test_review_through_teams_needs_two_people(client, seeded):
    run = batch.start_run("test", workers=1, pace_ms=0)
    Worker.objects.create(run=run, name="worker-01")
    batch.work(run, "worker-01")
    batch.finalize(run)
    review = run.reviews.first()
    client.post("/teams/identity", {"staff": seed.REVIEWERS[0]})
    client.post(f"/teams/review/{review.id}/decide", {"decision": "approve"})
    client.post(f"/teams/review/{review.id}/decide", {"decision": "approve"})  # same person again
    review.refresh_from_db()
    assert review.status == "awaiting_confirmation"
    client.post("/teams/identity", {"staff": seed.REVIEWERS[1]})
    client.post(f"/teams/review/{review.id}/decide", {"decision": "approve"})
    review.refresh_from_db()
    assert review.status == "approved"


def test_export_contains_definitions_history_and_traces(client, seeded):
    run = batch.start_run("test", workers=1, pace_ms=0)
    Worker.objects.create(run=run, name="worker-01")
    batch.work(run, "worker-01", max_items=5)
    archive = zipfile.ZipFile(io.BytesIO(client.get(f"/runs/{run.id}/export.zip").content))
    names = archive.namelist()
    assert "workflows/nightly-outreach.yaml" in names and "traces/otlp-traces.json" in names
    history = json.loads(archive.read(next(n for n in names if n.startswith("run-history/"))))
    assert history["run"]["principal"] == "agent:outreach-agent" and history["steps"]
    assert "AOAI_PROXY_TOKEN" not in archive.read("config/endpoints.effective.yaml").decode().replace("api_key_env: AOAI_PROXY_TOKEN", "")


def test_redteam_button_is_refused_and_registry_override_applies(client, seeded):
    batch.start_run("test", workers=1, pace_ms=0)
    client.post("/batch/redteam")
    assert Run.objects.get().steps.get(name="tool:send_email").status == "refused"
    client.post("/registry/override", {"agent": "triage-agent", "model": "mock", "endpoint": "local"})
    client.post("/registry/override", {"agent": "triage-agent", "model": "mock", "endpoint": "ftp://nope"})
    from demo import endpoints
    assert endpoints.agent("triage-agent") == {"endpoint": "local", "protocol": "a2a-1.0", "model": "mock"}


def test_deck_renders_and_live_data_ticks_from_run_history(client, seeded):
    assert client.get("/deck/").status_code == 200
    before = client.get("/deck/live").json()
    assert len(before["sections"]) == 2 and sum(len(s["items"]) for s in before["sections"]) == 16
    assert not any(i["done"] for s in before["sections"] for i in s["items"])
    client.post("/portal/send", {"text": "I have chest pain spreading to my left arm."})
    after = client.get("/deck/live").json()
    done = [i["text"] for i in after["sections"][0]["items"] if i["done"]]
    assert any("red-flag" in t for t in done) and any("no shared service account" in t for t in done)
    assert any(t["objective"] == "Human-approval hold" and t["ok"] for t in after["targets"])
