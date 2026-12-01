"""Exercise the MP3 review page in a local browser with mocked HTTP responses.

Run with the environment's Playwright Python and Chromium installed.
"""

import json
from pathlib import Path

from playwright.sync_api import expect, sync_playwright  # type: ignore[import-not-found]


def check_audio_review():
    html = (Path(__file__).resolve().parents[1] / "app/page.html").read_text(encoding="utf-8")
    transcript = "Hello | there again."
    segments = ["Hello | there", " again."]
    saved_record = {}
    save_requests = []
    failures = []

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        page = browser.new_page()
        page.set_default_timeout(3000)
        page.on("pageerror", lambda error: failures.append(str(error)))

        def respond(route):
            path = route.request.url.split("http://synthetic.test", 1)[-1]
            if path == "/":
                route.fulfill(status=200, content_type="text/html", body=html)
            elif path == "/transcribe":
                route.fulfill(status=200, content_type="application/json", body=json.dumps({
                    "transcript": transcript,
                    "words": [
                        {"index": 0, "text": " Hello", "start": 0.0, "end": 0.2},
                        {"index": 1, "text": " there", "start": 0.3, "end": 0.5},
                        {"index": 2, "text": " again.", "start": 0.8, "end": 1.0},
                    ],
                    "boundary_cues": [
                        {"left_word_index": 0, "right_word_index": 1,
                         "pause_duration_ms": 600, "pitch_direction": "falling"},
                        {"left_word_index": 1, "right_word_index": 2,
                         "pause_duration_ms": 650, "pitch_direction": "rising"},
                    ],
                }))
            elif path == "/suggest-as-units":
                route.fulfill(status=200, content_type="application/json", body=json.dumps({
                    "transcript": transcript,
                    "segments": segments,
                    "boundary_positions": [13],
                    "prosody_status": "acoustic_supplied",
                }))
            elif path == "/transcripts":
                save_requests.append(route.request.post_data_json)
                saved_record.update(route.request.post_data_json)
                route.fulfill(status=201, content_type="application/json",
                              body=json.dumps({"id": "synthetic-transcript-id"}))
            elif path == "/transcripts/synthetic-transcript-id":
                route.fulfill(status=200, content_type="application/json", body=json.dumps({
                    "id": "synthetic-transcript-id",
                    "original_transcript": saved_record["original_transcript"],
                    "edited_transcript": saved_record["edited_transcript"],
                    "words": saved_record["words"],
                    "boundary_cues": saved_record["boundary_cues"],
                    "reviewed_segments": saved_record["reviewed_segments"],
                }))
            else:
                route.abort()

        page.route("**/*", respond)
        page.goto("http://synthetic.test/")
        expect(page.locator("#upload-section")).to_be_visible()
        expect(page.locator("#text-form")).to_have_count(0)
        expect(page.locator("#audio-words")).to_be_hidden()
        page.locator("#audio").set_input_files({
            "name": "synthetic.mp3", "mimeType": "audio/mpeg", "buffer": b"test"
        })
        page.locator("#analysis-form button").click()
        expect(page.locator("#audio-transcript")).to_have_value(transcript)
        expect(page.locator("#prosody")).to_contain_text("600 ms")
        page.locator("#suggest-audio-as-units").click()
        expect(page.locator("#as-units li").nth(0)).to_have_text("Hello | there")
        expect(page.locator("#as-units li").nth(1)).to_have_text(" again.")
        expect(page.locator("#reviewed-text")).to_have_value(r"Hello \| there| again.")
        expect(page.locator("#audio-boundary-list")).to_contain_text("13")

        # Removing the unescaped separator merges units while escaped literal pipes stay text.
        page.locator("#reviewed-text").fill(r"Hello \| there again.")
        page.locator("#save-transcript").click()
        expect(page.locator("#save-status")).to_contain_text("saved")
        assert saved_record["reviewed_segments"] == [transcript]

        # Invalid text is rejected locally and never replaces the prior saved record.
        page.locator("#reviewed-text").fill(r"Changed \| text.")
        page.locator("#save-transcript").click()
        expect(page.locator("#save-status")).to_contain_text("reconstruct the transcript exactly")
        assert len(save_requests) == 1
        assert saved_record["reviewed_segments"] == [transcript]

        page.locator("#reviewed-text").fill(r"Hello \| there again.")
        page.locator("#reopen-transcript").click()
        expect(page.locator("#reviewed-text")).to_have_value(r"Hello \| there again.")
        assert not failures
        browser.close()


if __name__ == "__main__":
    check_audio_review()
