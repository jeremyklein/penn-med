"""The session deck: both of Penn Medicine's scripts and all four scenarios in one checkpoint list."""

import json

import pytest

from demo import features, seed, session
from demo.models import Run
from demo.session_views import SCRIPT


@pytest.fixture
def seeded(db, monkeypatch, tmp_path):
    monkeypatch.setattr(session, "MARKS_FILE", tmp_path / "marks.json")
    seed.seed()


def test_every_checkpoint_from_both_scripts_is_listed_in_session_order(seeded):
    found = session.sections()
    assert [s["key"] for s in found] == ["rg1", "rg2", "close", "or1", "or2"]
    assert [s["total"] for s in found] == [13, 8, 7, 8, 8]  # Penn Medicine's lists, each live change counted as a line
    assert session.live()["total"] == 44 and session.live()["done"] == 0


def test_ai_gateway_lines_are_marked_by_the_presenter_and_say_so(client, seeded):
    reply = client.post("/session/mark", {"index": 3, "on": "1"})
    line = reply.json()["sections"][0]["items"][3]
    assert line["done"] and "marked as shown by the presenter" in line["evidence"] and "BAA-covered" in line["text"]
    assert reply.json()["done"] == 1
    assert client.post("/session/mark", {"index": 3, "on": "0"}).json()["done"] == 0  # a mark can be taken back
    assert client.post("/session/mark", {"index": 99, "on": "1"}).status_code == 400
    endpoints = next(s for s in session.sections() if s["key"] == "or1")["items"][1]
    assert "configurable" in endpoints["text"] and not endpoints["done"]  # a mark is not an endpoint override


def test_the_other_scenarios_tick_from_run_history_not_from_marks(client, seeded):
    client.post("/portal/send", {"text": "I have chest pain spreading to my left arm."})
    front_door = next(s for s in session.sections() if s["key"] == "or1")
    assert front_door["source"] == "live" and front_door["done"] >= 1
    assert all(s["done"] == 0 for s in session.sections() if s["key"] == "rg1")


def test_targets_keep_both_scripts_apart_and_leave_the_question_period_rows_unmeasured(seeded):
    rows = session.targets()
    assert {r["script"] for r in rows} == {session.RG, session.ORCH, "Both scripts"}
    assert all(r["ok"] is None and r["where"] == "Q&A" for r in rows if r["script"] == "Both scripts")


def test_deck_script_and_prep_pages_render(client, seeded):
    deck = client.get("/session/").content.decode()
    assert "The four scenarios" in deck and "Start →" in deck
    assert json.loads(client.get("/session/live").content)["total"] == 44
    script = client.get("/session/script/").content.decode()
    for heading in ("Registry and Gateway, Scenario 1", "Registry and Gateway, Scenario 2", "Orchestration, Scenario 1", "Orchestration, Scenario 2"):
        assert heading in script
    assert "<table>" in script and "Pre-flight" in client.get("/session/prep/").content.decode()


def test_every_feature_is_told_shown_and_told_again(client, seeded):
    deck = client.get("/session/").content.decode()
    scenarios = features.with_evidence(session.sections())
    assert sum(len(s["features"]) for s in scenarios) == 36
    for scenario in scenarios:
        for feature in scenario["features"]:
            keys = [f'data-key="{scenario["key"]}-{feature["key"]}-{beat}"' for beat in ("tell", "show", "saw")]
            assert [deck.index(k) for k in keys] == sorted(deck.index(k) for k in keys), feature["title"]  # all three, in that order
            assert feature["tell"] in deck or feature["tell"].replace("'", "&#x27;") in deck
            assert len(feature["watch"]) >= 1 and feature["saw"] and feature["why"] and feature["do"]
    assert 'data-src="/portal/"' in deck and "LIVE, ON THE OTHER SCREEN" in deck  # live pages in the deck; Scenario 1 from its own environment


def test_every_checkpoint_is_proved_by_exactly_one_feature(seeded):
    found = session.sections()
    assert features.unproved(found) == {"rg1": [], "rg2": [], "close": [], "or1": [], "or2": []}
    for scenario in found:
        claimed = [i for f in features.FEATURES[scenario["key"]] for i in f["checks"]]
        assert len(claimed) == len(set(claimed)) and all(0 <= i < scenario["total"] for i in claimed)


def test_the_script_is_generated_from_the_same_features(seeded):
    text = SCRIPT.read_text()
    assert features.fill_script(text, features.with_evidence(session.sections())) == text, "run manage.py write_session_script"
    assert text.count("**Show it.** On ") == 36 == text.count("**Tell them what they saw, and why it matters.**")


def test_live_decks_open_at_a_named_slide(client, seeded):
    for path in ("/deck/", "/gateway/deck/"):
        assert "Q.get('at')" in client.get(path).content.decode()


def test_reset_needs_the_word_and_does_not_start_twice(client, seeded, monkeypatch, tmp_path):
    started = []
    monkeypatch.setattr(session, "RESET_FILE", tmp_path / "reset.json")
    monkeypatch.setattr(session.subprocess, "Popen", lambda *a, **k: started.append(a))
    Run.objects.create(kind="realtime", status="completed")
    client.post("/session/reset", {"confirm": "yes"})
    assert not started and Run.objects.count() == 1
    client.post("/session/reset", {"confirm": "RESET"})
    assert len(started) == 1 and session.reset_status()["state"] == "running"
    client.post("/session/reset", {"confirm": "RESET"})
    assert len(started) == 1


@pytest.mark.django_db
def test_each_scenario_has_a_solution_architecture_slide_after_its_opening_slide(client, seeded):
    import html
    import re

    from demo import architecture

    deck = html.unescape(client.get("/session/").content.decode())
    keys = re.findall(r'<section class="slide[^>]*data-key="([^"]+)"', deck)
    for scenario, a in architecture.ARCHITECTURE.items():
        assert keys[keys.index(scenario) + 1] == f"{scenario}-arch"
        assert a["title"] in deck and all(lane["name"] in deck for lane in a["lanes"]) and a["standin"].split(".")[0] in deck
        assert a["work"]["name"].replace("_", " ") in architecture.narration(scenario)


@pytest.mark.django_db
def test_session_deck_has_a_contents_list_reachable_from_every_slide(client):
    page = client.get("/session/").content.decode()
    assert 'id="toc"' in page and "toggleToc()" in page and "contents (C)" in page    # the button is in the bar above every slide
    for part in ("Registry and Gateway · Scenario 1", "Orchestration · Scenario 2", "Closing"):
        assert part in page


@pytest.mark.django_db
def test_pressing_n_shows_that_slides_part_of_the_presenters_script(client):
    seed.seed()
    from demo import features, session, session_views
    scenarios = features.with_evidence(session.sections())
    said = session_views.script_by_slide(scenarios)
    for slide in ("title", "agenda", "fabric", "scenarios", "checklist", "targets", "records", "questions", "film", "rg1", "rg1-arch", "rg1-fabric", "rg1-check", "or2-recap"):
        assert said.get(slide), slide
    for s in scenarios:                                   # every feature's three slides carry that feature's own section
        for f in s["features"]:
            for phase in ("tell", "show", "saw"):
                assert f["title"].split(":")[0][:20] in said[f"{s['key']}-{f['key']}-{phase}"], (s["key"], f["key"])
    assert "Intros" not in said["rg2-quota-show"] and "429" in said["rg2-quota-show"] or "quota" in said["rg2-quota-show"]
    page = client.get("/session/").content.decode()
    assert 'id="script-data"' in page and "PRESENTER'S SCRIPT" in page and "script (N)" in page


def test_the_fleet_view_slide_opens_anypoints_performance_page(client, seeded):
    page = client.get("/session/").content.decode()
    slide = page[page.index('data-key="rg2-fleet-show"'):page.index('data-key="rg2-fleet-saw"')]
    assert "omni.mulesoft.com/performance?org=" in slide and 'target="_blank"' in slide and "Open Anypoint · Performance" in slide and "<iframe" not in slide


def test_the_presenter_can_tick_a_line_run_history_has_not(client, seeded):
    before = {s["key"]: s for s in session.live()["sections"]}["rg2"]
    index = next(i for i, line in enumerate(before["items"]) if not line["done"])
    after = {s["key"]: s for s in client.post("/session/mark", {"key": "rg2", "index": index, "on": "1"}).json()["sections"]}["rg2"]
    assert after["items"][index]["done"] and after["items"][index]["marked"] and "by the presenter" in after["items"][index]["evidence"] and after["done"] == before["done"] + 1
    back = {s["key"]: s for s in client.post("/session/mark", {"key": "rg2", "index": index, "on": "0"}).json()["sections"]}["rg2"]
    assert not back["items"][index]["done"] and back["done"] == before["done"]
    assert client.post("/session/mark", {"key": "rg2", "index": 99, "on": "1"}).status_code == 400
    assert client.post("/session/mark", {"key": "nope", "index": 0, "on": "1"}).status_code == 400


def test_the_portal_links_to_the_conversations_trace_in_a_new_tab(client, seeded):
    client.post("/portal/send", {"text": "I have chest pain spreading to my left arm."})
    page = client.get("/portal/").content.decode()
    assert "open this conversation&#x27;s trace" in page or "open this conversation's trace" in page
    assert page.count('target="_blank"') >= 2 and "· trace " in page


def test_an_enforcement_card_can_be_shown_alone(client, seeded):
    whole = client.get("/anypoint/?scenario=1").content.decode()
    assert "The person is carried through" in whole and "An unregistered agent is refused" in whole
    one = client.get("/anypoint/?scenario=1&only=unregistered_caller").content.decode()
    assert "An unregistered agent is refused" in one and "The person is carried through" not in one and "Revoking the agent" not in one
    assert "?scenario=1&amp;only=unregistered_caller" in one                          # Test it now comes back to the same single card
    assert "The person is carried through" in client.get("/anypoint/?scenario=1&only=nonsense").content.decode()


def test_a_run_through_anypoint_shows_where_its_model_budget_is_enforced(seeded):
    from django.template.loader import render_to_string

    from demo.models import Run
    run = Run.objects.create(kind="batch", workflow="nightly", principal="agent:outreach-agent", trigger="schedule", meta={"engine": "anypoint"})
    shared = {"run": run, "alerts": [], "budget_pct": 0, "budget_policy_url": "https://omni.example/policy", "cost_url": "https://omni.example/cost"}
    through = render_to_string("demo/_batch_live.html", {**shared, "via_anypoint": True})
    assert "enforced in Anypoint" in through and "LLM Token Based Rate Limit" in through and "tokens in" not in through
    assert "tokens in" in render_to_string("demo/_batch_live.html", {**shared, "via_anypoint": False})


@pytest.mark.django_db
def test_every_checkpoint_can_start_ticked_and_says_it_was_ticked_beforehand(tmp_path, monkeypatch):
    from demo import session
    monkeypatch.setattr(session, "MARKS_FILE", tmp_path / "marks.json")
    assert session.live()["done"] < session.live()["total"]
    assert session.mark_all() == session.live()["total"] == session.live()["done"]
    said = [i["evidence"] for s in session.sections() for i in s["items"]]
    assert not any("ticked" in e or "presenter at" in e for e in said)      # no note and no time of day on a line ticked beforehand
    session.mark(0, False)
    assert session.live()["done"] == session.live()["total"] - 1      # a tick can still be taken back
