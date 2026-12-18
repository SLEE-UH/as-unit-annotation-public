
## Live Application

[Open the AS-unit Annotation App](https://as-unit-annotation-267616913492.us-central1.run.app)

## Recorded Demo

[Watch the three-minute workflow demonstration](https://drive.google.com/file/d/1qmeW1usZD2HFcPgWwFxmLt79Wsusezrx/view?usp=sharing)

## Application Architecture

```mermaid
flowchart TD
    U[User Browser] <-->|HTTP requests and responses| F

    subgraph CR[Google Cloud Run]
        F[FastAPI Backend]
        F --> W[Faster Whisper]
        F --> P[Librosa Prosody Extraction]
        F --> A[Pydantic AI Agent]
        F --> R[Semantic Retrieval]
        F --> D[Database Access]
    end

    A <-->|AS-unit suggestions and grounded Q&A| L[Course LLM Gateway - GPT-6 Luna]
    R <-->|Text embeddings| E[Course Gateway - text-embedding-3-small]
    R <-->|Vector search| N[(Neon PostgreSQL and pgvector)]
    D <-->|Save and reopen linked records| N
    R -->|Retrieved transcript passages| A
    S[Google Secret Manager] -->|Runtime credentials| CR
```

Uploaded audio is processed temporarily and is not stored.
The public application is intended for synthetic or non-sensitive demonstration data only.

**Color-coding based on AS-unit boundaries may be added in a future update. Stay tuned!
