"""The narrated walk-through video: narration file, and fitting recorded clips to the voiceover."""

import json

import pytest

from demo import video


def test_narration_file_loads_with_unique_ids_and_a_placeholder_for_the_unbuilt_scenario():
    segments = video.load_narration()
    ids = [s["id"] for s in segments]
    assert len(ids) == len(set(ids))
    assert "placeholder" in ids
    parts = {s["part"] for s in segments}
    assert {"Orchestration, Scenario 1", "Orchestration, Scenario 2", "AI Registry and Gateway, Scenario 1",
            "AI Registry and Gateway, Scenario 2"} <= parts


def test_narration_rejects_a_repeated_id_and_an_empty_line(tmp_path):
    twice = tmp_path / "twice.json"
    twice.write_text(json.dumps([{"id": "a", "text": "one"}, {"id": "a", "text": "two"}]))
    with pytest.raises(ValueError, match="twice"):
        video.load_narration(twice)
    empty = tmp_path / "empty.json"
    empty.write_text(json.dumps([{"id": "a", "text": "  "}]))
    with pytest.raises(ValueError):
        video.load_narration(empty)


def test_a_segment_says_its_variant_only_when_the_recording_was_made_that_way():
    segment = {"id": "s2-revoke", "text": "revoked in Anypoint", "variants": {"local-revoke": "revoked in the stand-in"}}
    assert video.text_for(segment) == "revoked in Anypoint"
    assert video.text_for(segment, ["local-revoke"]) == "revoked in the stand-in"
    assert video.text_for({"id": "x", "text": "same"}, ["local-revoke"]) == "same"


def test_the_voice_gets_pronounceable_text_and_the_captions_keep_the_written_form():
    said = video.spoken("The FHIR API answers 401, then 429 under its SLA tier.")
    assert said == "The fire API answers four oh one, then four twenty-nine under its S L A tier."
    assert video.spoken("14010 and SLAs") == "14010 and SLAs"


def test_audio_file_name_changes_with_the_words():
    assert video.audio_name("g-15", "one") == video.audio_name("g-15", "one")
    assert video.audio_name("g-15", "one") != video.audio_name("g-15", "two")
    assert video.audio_name("g-15", "one").startswith("g-15-") and video.audio_name("g-15", "one").endswith(".mp3")


def test_a_long_clip_is_played_faster_to_end_with_the_voice():
    fitted = video.fit(clip_s=60, voice_s=9.05)
    assert fitted["duration"] == 10.0
    assert fitted["speed"] == 6.0 and fitted["hold_s"] == 0.0


def test_a_short_clip_holds_its_last_frame_until_the_voice_ends():
    fitted = video.fit(clip_s=2, voice_s=9.05)
    assert fitted == {"duration": 10.0, "speed": 1.0, "hold_s": 8.0}
    with pytest.raises(ValueError):
        video.fit(clip_s=0, voice_s=5)


def test_plan_follows_narration_order_skips_unrecorded_segments_and_runs_end_to_end():
    segments = [{"id": "a", "part": "One", "text": "one two three four five"}, {"id": "b", "part": "One", "text": "skipped"},
                {"id": "c", "part": "Two", "text": "written", "variants": {"local-revoke": "said instead"}}]
    marks = {"variants": ["local-revoke"], "marks": [{"id": "c", "t0": 50, "t1": 52}, {"id": "a", "t0": 10, "t1": 40}]}
    planned = video.plan(segments, marks, {"c": 4.05})
    assert [p["id"] for p in planned] == ["a", "c"]
    assert planned[0]["voice_s"] == 2.0                      # no voice file yet: estimated from the words
    assert planned[0]["starts_at"] == 0 and planned[1]["starts_at"] == planned[0]["duration"]
    assert planned[1]["text"] == "said instead" and planned[1]["hold_s"] == 3.0
    assert video.chapters(planned) == [(0.0, "One"), (planned[0]["duration"], "Two")]


def test_captions_are_timed_to_the_voice():
    planned = [{"id": "a", "text": "First line.", "starts_at": 0.0, "voice_s": 2.0},
               {"id": "b", "text": "Second line.", "starts_at": 3661.5, "voice_s": 1.25}]
    assert video.captions(planned) == ("1\n00:00:00,350 --> 00:00:02,350\nFirst line.\n\n"
                                       "2\n01:01:01,850 --> 01:01:03,100\nSecond line.\n")


@pytest.mark.django_db
def test_session_film_has_one_line_for_every_slide_of_the_session_deck(client):
    import re

    from demo import seed

    seed.seed()
    deck = client.get("/session/").content.decode()
    slides = [key for key in re.findall(r'<section class="slide[^>]*data-key="([^"]+)"', deck) if key not in ("film", "rg1-fabric")]     # rg1-fabric was added after the film was recorded
    lines = video.session_narration()
    assert [line["id"] for line in lines] == slides  # same slides, same order
    assert all(line["text"].strip() and line["part"] for line in lines)


def test_session_film_tells_shows_and_tells_each_feature_in_its_own_words():
    from demo.features import FEATURES

    lines = {line["id"]: line["text"] for line in video.session_narration()}
    for scenario, features in FEATURES.items():
        for f in features:
            name = f"{scenario}-{f['key']}"
            assert lines[f"{name}-tell"] == f["tell"] and lines[f"{name}-saw"] == f"{f['saw']} {f['why']}"
            assert lines[f"{name}-show"].startswith("Watch for " if f.get("src") else "In the session this opens in Anypoint" if f.get("open") else "In the session this is shown live from")
    assert video.session_spoken("PHI over A2A, p95 20 ms, FHIR 401") == "P H I over A to A, P ninety-five 20 milliseconds, fire four oh one"
