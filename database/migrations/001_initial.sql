CREATE TABLE IF NOT EXISTS transcripts (
    id UUID PRIMARY KEY,
    original_transcript TEXT NOT NULL,
    edited_transcript TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS word_timestamps (
    transcript_id UUID NOT NULL REFERENCES transcripts(id) ON DELETE CASCADE,
    word_index INTEGER NOT NULL CHECK (word_index >= 0),
    text TEXT NOT NULL,
    start_seconds DOUBLE PRECISION NOT NULL CHECK (start_seconds >= 0),
    end_seconds DOUBLE PRECISION NOT NULL CHECK (end_seconds >= start_seconds),
    PRIMARY KEY (transcript_id, word_index)
);

CREATE TABLE IF NOT EXISTS prosodic_cues (
    transcript_id UUID NOT NULL,
    left_word_index INTEGER NOT NULL,
    right_word_index INTEGER NOT NULL,
    pause_duration_ms INTEGER CHECK (pause_duration_ms >= 0),
    pitch_direction TEXT NOT NULL CHECK (pitch_direction IN ('falling', 'rising', 'flat', 'unknown')),
    PRIMARY KEY (transcript_id, left_word_index, right_word_index),
    FOREIGN KEY (transcript_id, left_word_index)
        REFERENCES word_timestamps(transcript_id, word_index) ON DELETE CASCADE,
    FOREIGN KEY (transcript_id, right_word_index)
        REFERENCES word_timestamps(transcript_id, word_index) ON DELETE CASCADE,
    CHECK (right_word_index = left_word_index + 1)
);

CREATE TABLE IF NOT EXISTS as_unit_annotations (
    id UUID PRIMARY KEY,
    transcript_id UUID NOT NULL UNIQUE REFERENCES transcripts(id) ON DELETE CASCADE,
    segments JSONB NOT NULL,
    reviewed_text TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
