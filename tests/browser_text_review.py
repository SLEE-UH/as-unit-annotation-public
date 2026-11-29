"""Run with the environment's Playwright Python; all HTTP responses are local mocks.

python tests/browser_text_review.py
"""

import json
from pathlib import Path

from playwright.sync_api import expect, sync_playwright


def check_text_review():
    html = (Path(__file__).resolve().parents[1] / 'app/page.html').read_text()
    text = '😀 A toy waved. <img src=x onerror=alert(1)> stayed still.'
    segments = ['😀 A toy waved. ', '<img src=x onerror=alert(1)> stayed still.']
    requests = []
    audio_requests = []
    failures = []
    state = {'fail': False}
    saved_record = {}
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path='/usr/bin/chromium',
                                             headless=True, args=['--no-sandbox'])
        page = browser.new_page()
        page.set_default_timeout(3000)
        page.on('pageerror', lambda error: failures.append(str(error)))

        def respond(route):
            path = route.request.url.split('http://synthetic.test', 1)[-1]
            if path == '/':
                route.fulfill(status=200, content_type='text/html', body=html)
            elif path == '/analyze-text':
                requests.append(route.request.post_data_json)
                if state['fail']:
                    route.fulfill(status=502, content_type='application/json',
                                  body=json.dumps({'detail': 'synthetic-secret-provider-detail'}))
                else:
                    route.fulfill(status=200, content_type='application/json', body=json.dumps({
                        'transcript': text, 'segments': segments,
                        'boundary_positions': [15], 'prosody_status': 'not_supplied'}))
            elif path == '/transcribe':
                route.fulfill(status=200, content_type='application/json', body=json.dumps({
                    'transcript': 'Hello there again.',
                    'words': [
                        {'index': 0, 'text': ' Hello', 'start': 0.0, 'end': 0.2},
                        {'index': 1, 'text': ' there', 'start': 0.3, 'end': 0.5},
                        {'index': 2, 'text': ' again.', 'start': 0.8, 'end': 1.0},
                    ],
                    'boundary_cues': [
                        {'left_word_index': 0, 'right_word_index': 1,
                         'pause_duration_ms': 600, 'pitch_direction': 'falling'},
                        {'left_word_index': 1, 'right_word_index': 2,
                         'pause_duration_ms': 650, 'pitch_direction': 'rising'},
                    ]}))
            elif path == '/suggest-as-units':
                audio_requests.append(route.request.post_data_json)
                route.fulfill(status=200, content_type='application/json', body=json.dumps({
                    'transcript': 'Hello there again.',
                    'segments': ['Hello there', ' again.'],
                    'boundary_positions': [11],
                    'prosody_status': 'acoustic_supplied'}))
            elif path == '/transcripts':
                saved_record.update(route.request.post_data_json)
                route.fulfill(status=201, content_type='application/json',
                              body=json.dumps({'id': 'synthetic-transcript-id'}))
            elif path == '/transcripts/synthetic-transcript-id':
                route.fulfill(status=200, content_type='application/json', body=json.dumps({
                    'id': 'synthetic-transcript-id',
                    'original_transcript': saved_record['original_transcript'],
                    'edited_transcript': saved_record['edited_transcript'],
                    'words': saved_record['words'],
                    'boundary_cues': saved_record['boundary_cues'],
                    'reviewed_segments': saved_record['reviewed_segments']}))
            else:
                route.abort()

        page.route('**/*', respond)
        page.goto('http://synthetic.test/')
        expect(page.get_by_text('Synthetic data only.', exact=False)).to_be_visible()
        page.locator('#text-transcript').fill(text)
        page.locator('#text-form button').click()
        expect(page.locator('#text-status')).to_have_text('AI suggestions received. Review before use.')
        assert requests == [{'transcript': text, 'prosodic_cues': None}]
        expect(page.locator('#text-segments')).to_have_text(' | '.join(segments))
        assert page.locator('#text-segments img').count() == 0
        expect(page.locator('#text-prosody')).to_contain_text('not supplied')
        expect(page.locator('#position-note')).to_have_text(
            'UI character positions only; not research word-level boundary positions.')
        expect(page.locator('#boundary-list')).to_contain_text('15')
        expect(page.locator('#boundary-list')).to_contain_text('waved.')
        original = page.locator('#boundary-list').inner_text()
        page.locator('#text-review').fill('A synthetic human correction.')
        expect(page.locator('#review-status')).to_contain_text('Edited locally')
        expect(page.locator('#edit-note')).to_have_text(
            'Original AI boundary positions remain unchanged after edits; they are not recalculated.')
        assert page.locator('#boundary-list').inner_text() == original
        state['fail'] = True
        page.locator('#text-form button').click()
        expect(page.locator('#text-status')).to_contain_text('temporarily unavailable')
        assert 'synthetic-secret-provider-detail' not in page.locator('#text-status').inner_text()
        expect(page.locator('#boundary-list')).to_be_empty()
        expect(page.locator('#text-review')).to_be_disabled()
        expect(page.locator('#text-form button')).to_be_enabled()
        page.locator('#audio').set_input_files({'name': 'synthetic.mp3',
                                              'mimeType': 'audio/mpeg', 'buffer': b'test'})
        page.locator('#analysis-form button').click()
        expect(page.locator('#status')).to_have_text('Transcript and acoustic cues received.')
        expect(page.locator('#audio-transcript')).to_have_value('Hello there again.')
        expect(page.locator('#prosody')).to_contain_text('600 ms')
        page.locator('#suggest-audio-as-units').click()
        expect(page.locator('#as-units')).to_have_text('Hello there |  again.')
        expect(page.locator('#audio-boundary-list')).to_contain_text('11')
        assert audio_requests[0]['original_transcript'] == 'Hello there again.'
        assert audio_requests[0]['boundary_cues'][0]['pause_duration_ms'] == 600
        expect(page.locator('#reviewed-segments')).to_have_value('[\n  "Hello there",\n  " again."\n]')
        page.locator('#reviewed-segments').fill('["Hello there again."]')
        page.locator('#save-transcript').click()
        expect(page.locator('#save-status')).to_have_text('Transcript and reviewed AS-unit annotation saved.')
        assert saved_record['reviewed_segments'] == ['Hello there again.']
        page.locator('#reopen-transcript').click()
        expect(page.locator('#save-status')).to_have_text('Saved transcript and corrected annotation reopened.')
        expect(page.locator('#reviewed-segments')).to_have_value('[\n  "Hello there again."\n]')
        page.locator('#audio-transcript').fill('Hello there right again.')
        expect(page.locator('#prosody')).to_contain_text('unknown (transcript edit changed this word boundary)')
        expect(page.locator('#prosody')).to_contain_text('600 ms')
        page.locator('#audio-transcript').fill('Hello again there.')
        expect(page.locator('#prosody')).to_contain_text('unknown (transcript edit changed this word boundary)')
        expect(page.locator('#prosody')).not_to_contain_text('650 ms')
        assert not failures
        browser.close()
    print('Browser check passed: Unicode, literal HTML, missing cues, local edits, '
          'safe failure, transcript editing, and acoustic cue alignment.')


if __name__ == '__main__':
    check_text_review()
