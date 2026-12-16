# Architecture

This document explains how Grounded Wiki is structured and why the pieces exist.

## Design goal

Answer questions from an offline Wikipedia ZIM archive with:

- **zero hallucinated answer text**,
- **verifiable citations** to article/section,
- **local/offline operation**,
- **acceptable performance** on large archives.

## High-level system

```mermaid
flowchart TB
    subgraph Client[Browser UI]
      UI[React chat UI]
      Reader[Article reader page]
    end

    subgraph Server[Python backend - FastAPI]
      API[API routes]
      Ask[Answerer]
      Ret[Retriever]
      Ext[Extractor + sentence/table/formula units]
      Cache[(SQLite cache\narchive UUID keyed)]
      Read[Reader HTML rewriter]
      Log[JSON access log middleware]
      Doc[Doctor / CLI / config]
    end

    subgraph Data[Local data]
      ZIM[(Wikipedia .zim archive)]
      WebDist[web/dist static assets]
    end

    UI -->|POST /api/ask| API
    UI -->|GET /api/health,/api/search| API
    Reader -->|GET /article/...| API
    API --> Ask
    Ask --> Ret
    Ret --> Cache
    Ret --> ZIM
    Cache --> Ext
    ZIM --> Ext
    Ask -->|verbatim units + citations| API
    API --> Read
    Read --> ZIM
    API --> WebDist
    API --> Log
    Doc --> ZIM
    Doc --> Cache
```

## Ask request flow (grounded answer path)

```mermaid
sequenceDiagram
    autonumber
    participant U as User
    participant UI as Web UI
    participant A as FastAPI /api/ask
    participant R as Retriever
    participant Z as ZIM (libzim/Xapian)
    participant C as SQLite cache
    participant E as Extractor
    participant V as Answer verifier

    U->>UI: Ask question
    UI->>A: POST /api/ask {query}
    A->>R: retrieve(query)
    R->>Z: search titles/fulltext
    Z-->>R: candidate article paths/ranks
    loop candidate articles
        R->>C: get parsed article by (archive_uuid,path)
        alt cache miss
            R->>Z: read article HTML
            Z-->>R: HTML bytes
            R->>E: parse -> sections/units/media
            E-->>R: Article units
            R->>C: store parsed article
        else cache hit
            C-->>R: Article units
        end
    end
    R->>R: score units (coverage, title focus, section intent, media/formula intent)
    R-->>A: selected units or refusal
    alt accepted
        A->>V: re-read cited units and verify verbatim invariant
        V-->>A: ok
        A-->>UI: 200 {units:[verbatim...], citations...}
    else refused
        A-->>UI: 200 {refused:true, reason, nearby...}
    end
    UI-->>U: render quotes + citation links
```

## Why this is the right shape

### 1) Invariant first, generation never

The core invariant is:

> a displayed answer unit must be verbatim source text from a cited local article/section.

That rules out a normal RAG "generate summary" design. The system selects and verifies text; it does not compose it.

### 2) ZIM as immutable corpus

A Wikipedia ZIM already contains article HTML, assets, metadata, and indexes in a compressed random-access format. Using it directly avoids:

- a huge ETL/import pipeline,
- duplicate storage for raw corpus,
- drift between "search corpus" and "reader corpus".

### 3) SQLite as disposable cache

The cache stores parsed article structures for speed. It is keyed by ZIM UUID, so a new archive version cannot reuse stale parses. Corrupt cache is treated as a miss and can be rebuilt.

### 4) Explainable retrieval

Ranking uses lexical signals and explicit boosts:

- token/concept coverage,
- exact title / title focus,
- section-intent match (symptoms/causes/treatment/dose/etc.),
- lead/heading/context signals,
- media/formula intent when question asks for image/formula.

This keeps refusal behavior and ranking tunable and auditable.

### 5) Safe reader

Archive HTML is not trusted as active app UI. The reader:

- rewrites links/assets to local endpoints,
- removes scripts/event handlers/unsafe active content,
- applies CSP,
- highlights the cited unit,
- keeps the user on the same local snapshot.

## Runtime components

```mermaid
flowchart LR
    subgraph CLI[CLI / ops]
      Main[__main__.py]
      Cfg[config.py]
      Doctor[doctor.py]
    end

    subgraph Core[Core library]
      ZS[zim.py\nZimService]
      EX[extract.py]
      CA[cache.py]
      RE[retrieve.py]
      AN[answer.py]
      RV[reader_view.py]
      LG[logconfig.py]
    end

    subgraph HTTP[HTTP]
      API[api.py\nFastAPI]
      UVI[uvicorn]
    end

    Main --> Cfg
    Main --> Doctor
    Main --> ZS
    Main --> CA
    Main --> API
    API --> AN
    API --> RV
    API --> LG
    AN --> RE
    RE --> ZS
    RE --> CA
    RE --> EX
    RV --> ZS
    RV --> CA
    RV --> EX
    UVI --> API
```

## Data model (answer contract)

```mermaid
classDiagram
    class AskResponse {
      +string query
      +bool refused
      +string reason
      +Snapshot snapshot
      +AnswerUnit[] units
      +Nearby[] nearby
    }
    class Snapshot {
      +string archive
      +string title
      +string date
      +string uuid
    }
    class AnswerUnit {
      +string unit_type
      +string text
      +Citation citation
      +Image[] images
      +Formula[] formulas
      +Table? table
    }
    class Citation {
      +string article
      +string section
      +string path
      +string anchor
      +string url
      +string source_url
      +string snapshot_uuid
      +string snapshot_date
    }
    AskResponse --> Snapshot
    AskResponse --> AnswerUnit
    AnswerUnit --> Citation
```

## Caching and invalidation

```mermaid
flowchart TD
    Q[Open archive] --> ID[Read archive UUID]
    ID --> DB[(SQLite cache)]
    DB -->|same UUID| HIT[Use parsed units]
    DB -->|missing/corrupt/old UUID| MISS[Rebuild / miss]
    MISS --> PARSE[Parse article HTML]
    PARSE --> STORE[Store by UUID + path]
    STORE --> HIT
```

## Deployment modes

```mermaid
flowchart TB
    subgraph Local[Local/source]
      Py[uv run grounded-wiki]
      Z1[(local .zim)]
      C1[(local cache)]
      Py --> Z1
      Py --> C1
    end

    subgraph Docker[Docker CPU-only]
      Img[grounded-wiki image]
      Z2[(mounted /data archive)]
      C2[(mounted cache volume)]
      Img --> Z2
      Img --> C2
    end

    subgraph Systemd[Linux service]
      Svc[systemd unit]
      Env[/etc/grounded-wiki.env]
      Z3[(archive path)]
      C3[(cache dir)]
      Svc --> Env
      Svc --> Z3
      Svc --> C3
    end
```

## Performance model

```mermaid
flowchart LR
    Q[Query] --> S[Search index]
    S --> CAND[Candidate articles]
    CAND --> P[Parse/cache lookup]
    P --> SCORE[Score units]
    SCORE --> V[Verify + render]
    S -. dominates on full 21M-article archive .-> LAT[Latency]
    P -. warm cache reduces .-> LAT
    SCORE -. cheap .-> LAT
    V -. cheap .-> LAT
```

## Known limits

- Sequential mixed-query p95 on the full 119 GB English Wikipedia is search-bound (accepted for v0.1; documented).
- The medicine-oriented golden set is the calibrated release gate; full-archive golden run is a drift check.
- Image license metadata may be unavailable in ZIM; UI shows unknown when absent.
- The API is local-first and should not be exposed publicly without auth/proxy controls.
