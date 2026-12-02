# Automatic AS-unit Annotation Application

**Course:** ICS 603  
**Author:** S Lee

## 1. Project goal

An automatic AS-unit annotation application that helps linguists transcribe English speech, review transcript-linked acoustic evidence, segment transcripts into AS-units, ask transcript-grounded questions, and save reviewed results.

## 2. Intended user and problem

The intended users are linguists and language researchers who analyze spoken language data using AS-units. Researchers need to transcribe speech, review prosodic evidence, and manually segment transcripts; transcript search can also help them find relevant passages. AS-unit suggestions use linguistic structure together with available pause and pitch evidence. A pause alone does not establish an AS-unit boundary.

## 3. Example input

The application accepts an English MP3 up to 120 seconds, transcribes it with faster-whisper `base.en` on CPU using `int8`, and returns transcript text and Whisper word timestamps. Users can edit the transcript. Librosa derives RMS-based silent intervals and pitch direction from 16 kHz mono audio. Optional manually supplied prosodic cues remain available. Audio is transient and is never stored as a record.

## 4. Sample input set

Development and automated tests use synthetic transcripts, synthetic waveforms/cue descriptions, and mocked model responses. Human evaluation references use synthetic cases. The public application is a demonstration intended for synthetic or non-sensitive data only. Transcript IDs select records but are not user authentication or user-specific authorization. Project audio, if used for a live demonstration, must be self-recorded and nonsensitive. Do not use participant recordings, private transcripts, identifying annotations, or private research datasets.

## 5. Expected result and value

The user will receive an automatically generated transcript segmented into AS-units. The user will be able to review the suggested AS-unit boundaries and correct them when necessary. The application will reduce the amount of manual work required to transcribe and segment spoken data. Improvement will be observed if the automatically generated AS-unit boundaries generally correspond to human-annotated reference boundaries and require fewer manual corrections than annotating the transcript from scratch.

## 6. Big-picture sketch

The public demonstration page follows five steps: upload an MP3; edit the Whisper transcript and request AS-unit suggestions; review the numbered suggestions; correct boundaries and save or reopen a result; and ask transcript-grounded questions with source references. Word timestamps, librosa evidence, Unicode boundary positions, and optional manual prosodic notes are available in collapsed details. The correction editor uses `|` as a boundary marker and escapes literal pipes, while retaining exact transcript reconstruction. Linked transcript, prosodic cue, and annotation records are stored in Neon PostgreSQL with pgvector retrieval. Uploaded audio is not stored.

![Original big-picture sketch](assets/big_picture.png)

## 7. Workflow or component sketch

![Original workflow/component sketch](assets/workflow.png)

## 8. Data source and access

Application records contain original and edited transcript text, word timestamps, derived prosodic cues, reviewed annotations, and transcript chunks/embeddings needed for retrieval. These linked records can be reopened by transcript ID after restart. Q&A validates the selected saved transcript and filters every vector query to that transcript ID; it does not search a global corpus. The application has no account layer, so the selected transcript ID is the record-selection handle. Uploaded audio is transient and not stored. Use server-side external LLM and embedding API configuration; do not log prompts, transcripts, acoustic cues, model outputs, credentials, or raw provider errors. Logfire traces must omit content and binary payloads and retain only trace structure, case IDs, and scores. Use synthetic data for tests/evaluation; project recordings must be self-recorded and nonsensitive. Provider-side retention is governed by selected service settings and terms.

## 9. Core features

- **MP3 transcription:** Transcribe English MP3 audio of up to 120 seconds with faster-whisper `base.en`, CPU and `int8`; return transcript text and word timestamps for editing and acoustic alignment.
- **Transcript Q&A:** Embed transcript passages through an external embedding API, retrieve with Neon pgvector, and answer through Pydantic AI with references to retrieved transcript passages.
- **AS-unit annotation:** Combine linguistic rules and available librosa-derived or optional manual prosodic cues to suggest provisional AS-unit boundaries. Users review/correct results; linked transcript, cues, and annotations are saved. Exact transcript content is preserved during segmentation.

## 10. LLM role

Use configured external LLM and embedding APIs through Pydantic AI for AS-unit suggestions and transcript Q&A. Structured LLM requests use the OpenAI Responses API through the configured course gateway with reasoning effort set to `none`, preserving function-tool outputs for reasoning models. The embedding adapter calls the same course gateway through its OpenAI-compatible embeddings endpoint; the locally verified `text-embedding-3-small` model returns 1,536-dimensional vectors, matching the current Neon pgvector schema. The course gateway credential is supplied to both integrations through separate environment-variable names, without requiring a separate provider account or key. Store transcript passages and vectors in Neon PostgreSQL with pgvector. Refresh a transcript's chunks whenever their stored content hash does not match the selected edited transcript. Pydantic AI receives only the selected transcript's nearest passages and returns chunk IDs; the server validates cited IDs and maps them to saved transcript IDs, exact character offsets, and excerpts. Credentials and provider settings are read only on the server from Secret Manager in Cloud Run and from the environment during development. Never commit credentials or return them to the browser.

The AS-unit prompt uses Foster et al. (2000): an AS-unit is a single utterance composed of an independent clause or subclausal unit and any related subordinate clauses; independent subclausal units typical of speech are included. Coordinate verb phrases are normally within one AS-unit. The first phrase marked by falling or rising intonation followed by a pause of at least 500 ms is treated as a separate AS-unit, but a pause of 500 ms alone is insufficient. Use syntax and available prosodic evidence together; missing or ambiguous evidence is unknown and is never invented. Preserve transcript content exactly.

Keep the supplied sentence-segmentation principle distinct from the Foster et al. AS-unit definition: falling pitch on the word immediately before a conjunction, followed by a pause of at least 500 ms and a clear content shift in the second clause, can identify separate sentences. Do not automatically turn every sentence boundary into an AS-unit boundary; apply the AS-unit criteria independently. The LLM may judge content shift from transcript text but cannot invent acoustic evidence.

Librosa operational settings for this application (not thresholds established by Foster et al. (2000)): 16 kHz mono; RMS silence detection uses 320-sample (20 ms) frames, 160-sample (10 ms) hops, and a threshold 25 dB below maximum RMS. Merge sounding interruptions shorter than 100 ms and discard silent runs shorter than 100 ms. Pause duration is the detected interval end minus start, never a Whisper timestamp gap. `librosa.pyin` estimates F0 at 10 ms steps over the 300 ms before the associated word end, with a 75–500 Hz range and at least five valid voiced frames overall (at least two in each end 100 ms comparison band). Compare median F0 values in semitones: falling at -2 semitones or less, rising at +2 or more, otherwise flat. If evidence/association is ambiguous or unavailable, label it unknown. Librosa and Praat need not produce identical measurements. A word cue survives transcript editing only when its correspondence remains unique; a pause survives only if it still belongs to the same adjacent word boundary.

**Input:** English MP3, editable transcript, Whisper word timestamps, librosa-derived acoustic cues, optional manually supplied cues, and explicit AS-unit criteria.

**Output:** Structured nonempty text segments that concatenate exactly to the original transcript, preserving whitespace, punctuation, and spelling. The server calculates internal boundary positions from segment lengths. These zero-based, end-exclusive Unicode code-point offsets are for the web interface only; they are not equivalent to the word-level boundary positions used in research evaluation. The final text end is omitted.

Allow at most two model requests for invalid output, no automatic transport retries, and a 30-second total annotation deadline. Configuration, timeout, provider, and invalid-output failures return safe messages without payloads or raw provider details. Automated tests disable real model requests and use local mock responses.

## 11. Data use

The application will use (1) AS-unit annotation criteria and rules and (2) the transcript and prosodic features generated from the uploaded audio.

## 12. Saved records

Save linked original/edited transcript, derived and optional manual prosodic cues, and AS-unit annotations/review corrections in Neon PostgreSQL. Records remain available after restart. Never store original uploaded audio.

## 13. Searchable text

Chunk and embed the selected saved transcript using an external embedding API. Retrieve relevant passages with pgvector using a transcript-scoped predicate, and answer through Pydantic AI using only those passages. Answers cite source transcript ID, chunk ID, character offsets, and exact excerpts. If there are no passages or the model reports insufficient evidence, return a clear abstention without citations. Stale chunks are replaced atomically only after embeddings have been returned successfully. Reopening a saved transcript also reopens its corrected AS-unit annotation.

## 14. Human review

Display transcript-linked acoustic cues and numbered provisional AI AS-unit suggestions for human review. Transcript edits retain only cues whose word correspondence remains valid; affected cues become unknown, and pause cues remain valid only for the same adjacent word boundary. Users correct AS-unit boundaries in a plain-text field using `|` markers; a backslash escapes a literal pipe. Before saving, the interface converts the markers to structured segments and requires exact reconstruction of the transcript, including whitespace and punctuation. Invalid corrections are not submitted for persistence. Word timestamps, acoustic evidence, original AI Unicode boundary positions, and optional manual prosodic notes remain available in collapsed details. UI character positions remain presentation offsets, not research word-level boundary measures.

## 15. Failure case

Missing or ambiguous evidence is marked unknown. A pause at or above 500 ms without supporting linguistic structure does not create an AS-unit boundary. An MP3 longer than 120 seconds is rejected before Whisper/librosa processing and no records are saved.

## 16. Acceptance criteria

1. Given a valid English MP3 of up to 120 seconds, the application produces an editable transcript, word timestamps, librosa-derived prosodic cues, and reviewable AS-unit suggestions that preserve the analyzed transcript content. Automated coverage: `tests/test_transcription_api.py::test_transcribe_returns_editable_text_words_and_acoustic_cues`, `tests/test_prosody.py::test_extracted_pause_is_linked_to_its_adjacent_word_pair`, and `tests/test_as_unit_review_api.py::test_audio_annotation_api_passes_acoustic_evidence_and_returns_unicode_offsets`.
2. Given a saved transcript, the application retrieves relevant passages using pgvector, provides a source-grounded answer, and allows the user to reopen the transcript and corrected AS-unit annotation after an application restart. Automated coverage: `tests/test_retrieval.py::test_search_is_scoped_to_selected_transcript_and_builds_verifiable_source`, `tests/test_as_unit_review_api.py::test_human_corrected_segments_save_and_reopen`, and `tests/test_database.py::test_save_and_reload_api_uses_persistent_repository_contract`.
3. Given an MP3 longer than 120 seconds, the application rejects it before Whisper and prosodic analysis, displays a clear error, and creates no saved records. Automated coverage: `tests/test_transcription_api.py::test_transcribe_rejects_oversized_audio_before_prosody`.

## 17. Evaluation requirements

- Maintain at least 15 versioned synthetic Pydantic Evals cases, separate from the three annotated prompt examples.
- Compare zero-shot AS-unit rules with identical rules plus three examples. Keep model, acoustic inputs, and all other settings identical between conditions.
- Include deterministic exact-reconstruction/boundary checks, an LLM-judge rubric, and comparison with human judgments.
- Use Logfire for tracing and evaluation inspection. Traces contain only structure, case IDs, and scores; disable content/binary capture and raw HTTP body capture.
- Automated tests mock external services and never make real model requests. Live evaluations require explicit authorization.

## 18. Outside version one

Training or fine-tuning a model specifically for AS-unit annotation will not be included. The application will use a pretrained LLM through a prompt-based approach. Large-scale evaluation using speech data from multiple speakers will also be outside the scope of the version 1.

## 19. Open questions

How should reviewed annotations be converted to the word-level boundary representation needed for larger research evaluations? UI character offsets do not answer that evaluation question.

## 20. Next investigation

After this project increment, investigate a separately specified word-level research evaluation representation. A live demonstration requires securely configured model access and explicit authorization; automated verification must remain mocked.
