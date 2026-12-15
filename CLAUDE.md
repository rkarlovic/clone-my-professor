# CLAUDE.md — Clone My Professor (CMP)

## What CMP is
A platform where a teacher builds an AI "clone" that helps their students learn, 24/7, using **only the teacher's approved materials** and following the teacher's pedagogical instructions. Students reach it from their learning platform (Moodle/Merlin first, later Teams and Google Classroom) or from CMP's own web app. Primary language of content and users: **Croatian**.

Current phase: **prototype → pilot** (1–2 subjects, 50–150 students, one semester). Text only. Voice and avatar come later.

## Non-negotiable rules (apply to every change)
1. The clone answers **only from approved sources** of the active knowledge base version. Every answer carries **citations** (document + page/slide).
2. If retrieval is insufficient (below relevance threshold, no citable source, or question about grades/deadlines/exams), the clone says it doesn't know and **forwards the question to the teacher's queue**.
3. **Subjects never mix.** Retrieval is filtered by the active `kb_version_id` on the server side and enforced by Postgres row-level security. Never rely on prompt instructions for separation.
4. The clone **does not hand out full solutions** to exercises/homework; chunks tagged `content_type = solution` are excluded from retrieval by default.
5. Nothing enters a live knowledge base without **teacher approval**. New or changed material always becomes a draft version.
6. The UI always discloses that the student is talking to an AI (EU AI Act transparency).
7. CMP must **not grade students, decide access, or formally steer progression** (keeps it outside the AI Act high-risk category). Flag any feature that drifts toward this.
8. **CMP is model-agnostic.** All model calls go through the LiteLLM layer, and which model serves which role is set in `config/models.yaml`, never in code. Never import a provider SDK in the core, and never depend on a feature only one provider has (see "Model layer").
9. Personal data stays in the EU; no provider may train on our data; store only what is needed (LTI claims minimised, no audio recordings, transcripts only).
10. Any change to retrieval, prompts, persona handling or the model config must pass the **internal benchmark** (golden question sets, see "Evaluation strategy") before merge.

## Architecture
One shared pipeline; per-teacher-and-subject data and configuration.

```
LMS (Moodle/Merlin, Teams, Classroom, …) ─► connector ─► CMP core
                                                          ├─ ingestion: Docling → chunking → embeddings → pgvector
                                                          ├─ retrieval: dense → rerank → parent sections
                                                          ├─ prompt assembly: platform rules > teacher persona > student adaptation
                                                          ├─ model layer: LiteLLM → open models (vLLM / Ollama); commercial optional via config
                                                          ├─ teacher question queue + analytics
                                                          ├─ background jobs: Procrastinate (Postgres queue)
                                                          └─ Langfuse tracing (kb_version + persona version + model id on every trace)
```

### Instruction layers (prompt assembly order, higher wins)
1. **Platform rules** – fixed, not editable by teachers (rules 1–6 above).
2. **Teacher persona** – structured fields (ti/Vi, answer length, help level for exercises, examples/analogies, language/terminology, out-of-scope topics, escalation rules) + one free-text field. Versioned; teacher previews before activation; activation reruns that subject's **local check set** (auto-generated + collected questions, see "Evaluation strategy") and is blocked if grounding/abstention drops below threshold. Teachers never have to write test questions.
3. **Student adaptation** – later phase, minimal.

## Model layer (LLM-agnostic, open models first)
- Every model is addressed by **role**, not by name. Roles: `answer`, `fast` (classification, query rewriting, out-of-scope check), `check` (live answer check before the student sees an answer), `context` (chunk context at indexing), `vision` (image/diagram captions), `judge` (evaluation). Embeddings and reranker are configured the same way.
- `config/models.yaml` maps each role to a LiteLLM model string + parameters. Switching a model = editing config and re-running the golden set; no code change.
- **Two layers:** LiteLLM is the gateway the code talks to (routing, fallbacks, rate limits, cost tracking); an inference server runs the model. The core never talks to an inference server directly.
- **Open models first.** Inference servers: **vLLM** for pilot and production (continuous batching for many parallel users, automatic prefix caching, multi-GPU, OpenAI-compatible API) on an EU GPU host; **Ollama** for local development only. llama.cpp directly only for CPU-only demos; SGLang is an acceptable drop-in alternative to vLLM via config. Candidates for `answer`: Qwen 3.5, Mistral Small 4, Gemma 4 — chosen by golden-set results, not by benchmarks. Commercial models (EU region) may be added later purely as config entries.
- **Model decisions are made only on golden-set results from the vLLM setup** that serves students. Ollama runs quantized GGUF variants that can answer differently; never compare or tune on Ollama output.
- Use only the OpenAI-compatible chat schema through LiteLLM. Prompts must work across models: no provider-specific tool formats or prompt syntax in the core. Provider-specific optimisations (e.g., prompt caching) only behind a config flag, with identical behaviour when off. (vLLM's automatic prefix caching needs no code.)
- Keep system prompts and the platform-rule text model-neutral; if a model needs a variant, store it as a per-model override in config, never as `if model == ...` in code.
- Every trace records the exact model id and config version, so results stay comparable across switches.

## Evaluation strategy
A test set is a **sample, not coverage**: 50–100 questions spread over a subject's material
(lectures, scripts, exercises, file types) show whether the clone works, whether it has 200 or
20,000 pages. Three kinds of test set, decided 2026-11-14:

| Set | Material | Built by | Ships with CMP? | Purpose |
|---|---|---|---|---|
| **Internal benchmark** | pilot material used with permission | us | **no** — only the defaults it chooses | choose models, chunking, prompts, rerank/hybrid for everyone (rule 10) |
| **Auto-generated check** | each installation's own | the system, at ingest | no, created locally | safety net per subject, persona activation gate |
| **Collected real questions** | each installation's own | gathered during use | no, stays local | grows into each subject's real test set |

- **Internal benchmark:** real student-style questions with person-checked answer slides (and
  reference answers), across several subjects and material types (slide decks PDF/PPTX, text
  and articles, scans, code-heavy, maths/formulas, tables) — the "golden middle", never tuned to
  one subject. The material is someone else's: it **never goes into the repository** (`data/` is
  git-ignored) and is never redistributed, because permission can be withdrawn. If it is, the
  material is deleted; defaults already chosen stay. Today's only set
  (`Suvremene_tehnike_programiranja`) is its first subject. One subject is not enough: v3/v4
  differences were one or two questions trading places.
- **Auto-generated check:** at ingest the `fast`/`answer` model picks slides spread over the
  material and writes, for each, a question **phrased like a student** (casual, paraphrased,
  sometimes English or without diacritics — otherwise it copies slide wording and scores look too
  good). The slide it was written from is `expected_sources`; nobody marks anything. **No
  model-written reference answers** (grading a model against a model's answer is circular):
  answers are judged against the cited slide itself (grounding + does it answer the question).
  Plus **generic abstention questions** that need no subject knowledge (deadlines, grades,
  another subject) — the same for every subject. The teacher may delete bad questions; doing
  nothing is fine.
- **Collected real questions:** forwarded questions the teacher answers in the queue (the teacher
  naturally points to the source, so a question + source comes from normal work) and answers
  students mark 👎. They contain student text, so they stay inside the installation and are
  minimised like any personal data (rule 9).
- Teachers never have to write a test set. A hand-written set stays optional for teachers who
  want one.
- Local checks run on the institution's own server; nothing is sent to us.

## Traffic and scaling
Two kinds of traffic, handled differently:
- **Chat (live, high volume):** student → FastAPI → retrieval (Postgres) → LiteLLM → model; the answer streams back via Server-Sent Events. **Chat never goes through the job queue.** Each message is stored as a row (history, analytics, teacher queue) — Postgres handles this comfortably (a 10,000-student university at peak ≈ 10–20 inserts/s).
- **Background jobs (slow, low volume):** ingestion, LMS polling, golden-set runs, version activation → Procrastinate queue in Postgres. Even 1,000 courses polled 4×/hour ≈ 1 job/s.
- **The real bottleneck is LLM generation (GPU), not the database.** Peak load is handled in the model layer: vLLM batching, more model instances, and LiteLLM load balancing, rate limits and fallbacks. Measure in the pilot how many parallel conversations one GPU serves at acceptable latency; that figure drives hosting cost per institution.
- Code creates jobs **only through the interface in `jobs/`**, so the queue could be replaced (e.g., Redis/RabbitMQ) without touching the rest. Consider that only for sustained thousands of jobs/s, real-time fan-out to many clients, or event streaming between many services.
- API servers stay stateless (all state in Postgres), so more FastAPI instances can be added behind a load balancer.

## Containers and deployment
Everything runs in **Docker containers** (OCI images, so Podman/Kubernetes also work). Universities must be able to run CMP on their own infrastructure from the same images.
- **Services:** `api` (FastAPI) and `worker` (Procrastinate) share **one backend image** with different start commands; `frontend` (static React build behind Caddy/nginx); `proxy` (Caddy or Traefik, **HTTPS mandatory** — LTI and microphone access require it); `postgres` (+ pgvector, persistent volume, backups); `vllm` (official image, GPU via NVIDIA Container Toolkit); `langfuse`. Dev only: `ollama`, `moodle`.
- **Two Compose files:** `infra/docker-compose.dev.yml` (Postgres, Ollama, test Moodle, frontend dev server; backend on the host with live reload) and `infra/docker-compose.yml` (the installation: built images, Caddy proxy, no dev tools; + `infra/docker-compose.gpu.yml` for vLLM). The setup scripts `setup.ps1` / `setup.sh` drive the second one.
- **Model weights are never baked into images**; they live in a mounted volume (download once, switch models without rebuilding).
- **No secrets in images or Compose files**; use environment variables / `.env` (git-ignored) or a secret store.
- **Pin every image version** (no `latest`); run containers as a non-root user; multi-stage Dockerfiles for small images.
- Docker Compose is sufficient for the pilot and single-institution servers. Kubernetes only later (large institutions or a multi-institution cloud service); nothing in the code may assume a specific orchestrator.

## Tech stack (decided)
- Backend: **Python 3.12, FastAPI**, SQLAlchemy 2 + Alembic, Pydantic
- Frontend: **React + Vite + TypeScript** (student chat + teacher dashboard; must embed in LTI iframes, Teams tabs, Classroom add-ons)
- Background jobs: **Procrastinate** (Postgres-based queue) — ingestion, LMS polling (every 15–30 min), golden-set runs, version activation
- DB: **PostgreSQL + pgvector**, row-level security per knowledge base. Qdrant only if hybrid retrieval quality later demands it.
- Parsing: **Docling** (OCR for scans; `vision` role for image/diagram captions)
- Embeddings: **BGE-M3** (dense). Same embedding model for all subjects. (Its sparse vectors
  were tried for hybrid search and dropped on 2026-11-17, see "Decisions made in step 1".)
- Reranker: **bge-reranker-v2-m3**
- Model gateway: **LiteLLM**; serving: **vLLM** (pilot), **Ollama** (dev)
- Observability: **Langfuse** (self-hosted). Evaluation: **Ragas** / **promptfoo**.
- Tooling: **uv** (Python packages), **ruff** (lint + format), **pytest**, **npm** + **Vitest** (frontend; Node runs in Docker in dev), **Docker** + **Docker Compose** (all services, dev and prod)
- FAISS/Chroma: only for throwaway experiments, never in the product.

## Repository layout
```
backend/
  app/            FastAPI app, API routes, auth, LTI endpoints
  core/           domain logic: knowledge bases, versions, approval, persona, question queue
  ingestion/      Docling parsing, chunking, embeddings
  retrieval/      search, rerank, parent expansion, citation building
  llm/            LiteLLM wrapper, role resolution, prompt assembly
  connectors/     moodle/, teams/, classroom/, upload/  (only place for LMS-specific code)
  jobs/           Procrastinate app and tasks
  migrations/     Alembic
  tests/
frontend/         React + Vite + TS
eval/             internal benchmark sets (eval/sets/<subject>.yaml; sets made from someone else's
                  text, e.g. a teacher's own questions, in eval/sets/local/, git-ignored),
                  eval runner, reports (git-ignored)
config/           models.yaml, settings
infra/            docker-compose.dev.yml, docker-compose.yml (+ .gpu.yml), moodle/ (test Moodle)
setup.ps1, setup.sh   one-script install/start (Windows / Linux + macOS)
backend/Dockerfile, frontend/Dockerfile   (multi-stage, pinned base images)
```

## Chunking recipe
1. Parse with Docling, keep heading hierarchy.
2. Split by structure: slides = one chunk each (+ speaker notes; merge "x (1/3)" continuations); text by headings, then recursively by paragraph if too long (10–15 % overlap only here); merge tiny fragments.
3. Never split atomic units: definitions/theorems, worked examples, tables (as Markdown), formulas with explanation, code.
4. Prepend heading path (`Subject › Chapter › Section`) + short context from the `context` model to the text that is embedded; store clean original text separately for citations.
5. Parent–child: embed paragraph/slide-level chunks (~300–800 tokens, measured with the embedding model's tokenizer), return parent section to the LLM.
6. Metadata on every chunk: kb_version_id, document_id, page/slide, heading_path, week/topic, content_type (definition | example | exercise | solution | other).
7. Choose settings by **recall@5 on the golden set**, not intuition. For small subjects also test full-context (no RAG).

## Data model (core tables)
```
teacher            (id, name, institution_id, consent_voice, consent_avatar)
knowledge_base     (id, teacher_id, subject_name, status)          -- one per teacher + subject, survives academic years
kb_version         (id, kb_id, version, status)                    -- draft | approved | active; activate atomically
document           (id, kb_version_id, source_platform, external_id, file_name, file_hash, modified_at, approved_at)
chunk              (id, kb_version_id, document_id, parent_id, text, context, heading_path,
                    content_type, page_or_slide, embedding vector(1024), also_on_pages)
persona_config     (id, kb_id, version, settings jsonb, free_text, approved_at)
platform_context_map (platform, external_course_id, kb_id)         -- many LMS courses → one KB
teacher_question   (id, kb_id, student_ref, question, reason, status, answer)
```
Cross-subject material only via explicit teacher-approved links, never by merging indexes.

## Connectors
Thin translators; all logic (approval, versions, chunking, persona) lives in the core. Common interface:
```
authenticate/launch → user (external id, role), course (external id)
list_courses(teacher) · list_materials(course) · download(material)
get_roster(course) [optional] · send_result(...) [optional, later]
```
- **Moodle/Merlin:** LTI 1.3 for launch/roster/grades; **Moodle Web Services** (`core_course_get_contents` + token file download) for materials. Change detection = **polling job** (every 15–30 min, full comparison by modified time/hash). A future webhook plugin only triggers the same "check course" job. Merlin access requires SRCE approval.
- **Teams:** Teams app + Microsoft Graph; **delta queries** on the team's SharePoint library; Graph notifications only as a trigger (subscriptions expire). Entra ID admin consent, read-only.
  **Launch = the Teams tab app with Teams SSO, never LTI**: Teams is not an LTI platform
  (Microsoft's "Teams Assignments LTI" / "Microsoft 365 LTI" is Microsoft's tool *inside*
  other LMSs, the opposite direction). A dev tenant needs a paid Visual Studio subscription
  (Microsoft 365 Developer Program sandbox) or the institution's own tenant.
- **Google Classroom:** Classroom API (materials/coursework) + Drive API (files, `changes` list); export native Docs/Slides to PDF/DOCX/PPTX before Docling. Workspace admin consent, read-only scopes.
  **Classroom is not an LTI platform either** (Google's LTI tools go the other way, Google
  content inside an LMS). Its own way to embed a tool is **Classroom add-ons**, a separate
  framework (not LTI) that only schools on Education Plus or the Teaching and Learning
  Upgrade can use. Fundamentals (free) has only the API. Developers get a free test domain.
  How Classroom students reach CMP is open (see "Open questions").
- **Direct upload** in CMP's own web app (SSO via Microsoft/Google) works for every institution and is built first.
- Detected changes → draft version → teacher notification → approval → atomic activation. Per-course rule: "always ask me" (default) or "auto-add from selected sections".

## Build order
1. **Retrieval spike** (scripts, no UI): one real subject + 50–100 golden questions; parsing, chunking, embeddings, search; measure recall@5.
2. **Answers:** model layer with roles + `models.yaml`, citations, abstention + teacher queue; compare 2–3 open models on the internal benchmark. Auto-generated check sets (questions from slides, judged against the slide) can be built here too, since they need the `judge` role.
3. **Product:** teacher persona settings, approval workflow, versioning, question queue, chat UI, direct upload.
4. **Moodle connector** (local Moodle in Docker: LTI 1.3 + Web Services polling) → then SRCE/Merlin.
5. Teams connector → Google Classroom connector.
6. Later: student profile, voice (STT → same RAG → TTS), avatar as a separate A/B experiment.

## Current status
_Update this section when a build step's state changes._

**Step 1 (retrieval spike): pipeline built and measured; experiments and teacher review pending.**
**Step 2 part A (answers): started 2026-11-14, see the step 2 block below.**
**Step 3 (product): started 2026-11-17 with direct upload, see the step 3 block below.**
**Step 4 (Moodle connector): done except SRCE/Merlin access (needs their approval).**
**GPU path: first run on an 8 GB RTX A1000 passed the smoke test 2026-11-23 (see "Models file by
GPU memory" below).**
**Step 5 (Teams, Google Classroom): material-sync connectors built 2026-11-18; Teams opens
CMP through the Teams tab app; Classroom has no student entry yet (neither platform launches
LTI 1.3 tools, checked 2026-11-19). Not yet tried with a real tenant or Workspace. See
"Step 4, part 8 + step 5" below.**

Done:
- Dev stack: Postgres 18 + pgvector 0.8.6, Ollama (optional NVIDIA GPU override), Infinity
  reranker (`rerank` profile; amd64 image only). Migration `0001` with `knowledge_base`,
  `kb_version`, `document`, `chunk`; FORCE RLS per `kb_version_id`; app role is neither owner nor
  superuser. Migration `0002` adds `chunk.also_on_pages`. Tests (RLS isolation, model config,
  chunking, citations) pass.
- Model layer: roles resolved from `config/models.yaml` (dev profile, Ollama). Only `embedding`
  (BGE-M3), `reranker`, `context` (qwen3.5 via Ollama) have been used; the chat models are placeholders that fit an 11 GB GPU and have not been pulled.
- Ingestion: Docling → slide-level chunks → BGE-M3 → pgvector, every run a new draft version with
  a report in `eval/reports/<subject>/`. Retrieval: dense search filtered by `kb_version_id`,
  optional rerank.
- First subject `Suvremene_tehnike_programiranja` (1 PDF, 945 pages). Local DB (rebuilt on a new
  machine 2026-11-12, older versions are gone): v1 = 766 embedded chunks without duplicate
  folding; v2 = 758 embedded chunks, 67 parents, 8 duplicate pages folded; **v3 = current**,
  same chunks as v2 plus a `context` sentence per chunk (`--context`); v4 = a rejected context
  prompt variant (see below), kept only for comparison. v2–v4 also have sparse vectors
  (`scripts.sparse`). `ask`/`evaluate` default to the newest version (v4), so pass
  `--version 3` for the current best.
- Golden set `eval/sets/Suvremene_tehnike_programiranja.yaml`: 50 questions — 25 easy (worded like
  the slides), 25 hard (paraphrases etc.), of which 6 are out_of_scope/admin and must be forwarded
  to the teacher. **Draft written by Claude from the slide text; not yet reviewed by the teacher.**
  **Decision (2026-11-14): work with this AI-reviewed set for now; the teacher reviews it later**
  (before the pilot and before any model choice is final). Scores until then are provisional: a
  teacher's source changes can move individual questions. Provisional defaults until the
  teacher decides: h24/h25 are forwarded to the teacher (rule 2: deadlines go to the teacher),
  and slide 313 stays a partial source of h09 and a known wrong answer for h11.
  Sources re-checked against the PDF on 2026-11-13 (also by Claude): many questions gained
  slides that also answer them, h09's sources were replaced; notes tagged `[review 2026-11-13]`
  list open questions for the teacher (outdated slides 313 and 365; h24/h25 forward or answer).
  Reference answers are not evaluated yet (step 1 scores sources only).
- Baseline on v2 (dense only, k=5): recall@5 **1.00 easy / 0.84 hard** (MRR 1.00 / 0.60);
  real misses h03, h09, h14 (h11, h13 were false misses of the old answer key). Abstain
  questions' top scores (0.47–0.64) overlap the weakest answerable top score (0.50).
- Duplicate folding (v2) left the scores unchanged: in v1 only e16 had two copies of one slide
  in its top 5, and it was already a hit. It frees top-5 slots and makes citations complete.
- `--rerank 20` on v2 (2026-11-14): recall@5 unchanged (1.00 easy / 0.84 hard), MRR easy
  1.00 → 0.98, hard 0.60 → **0.68**. It fixes h09 (278, dense rank 8, → 1) and moves h06, h08,
  h17 to rank 1, but **breaks h11**: the reranker puts slide 57 first (0.70), a code-style
  slide whose snippet literally contains "Interface1" and "// tijelo", and ranks outdated slide
  313 above the real answers 285/286 (0.03 vs 0.005), so the clone would answer h11 wrongly.
  Rerank scores do not separate abstain questions either (h22 0.035 vs answerable h18 0.0016;
  h24 0.78 because slide 480 does state the deadline). Cost on this CPU laptop: ~24 s per
  question (1,000 pairs in 20 min) — fine for evaluation, not for live chat without a GPU.
  **Not made the default**: the gain is real but it trades one miss for another.
- Context and hybrid experiments (2026-11-14), recall@5 / MRR, k=5, 19 hard answerable questions
  (easy recall@5 is 1.00 everywhere):

  | version, mode            | easy MRR | hard recall@5 | hard MRR | hard misses      |
  |--------------------------|----------|---------------|----------|------------------|
  | v2 dense                 | 1.00     | 0.84          | 0.60     | h03 h09 h14      |
  | v2 dense + rerank 20     | 0.98     | 0.84          | 0.68     | h03 h11 h14      |
  | v2 hybrid                | 0.95     | 0.68          | 0.52     | h02 h03 h04 h09 h11 h14 |
  | v3 dense                 | 0.92     | 0.89          | 0.70     | h11 h14          |
  | v3 dense + rerank 20     | 1.00     | 0.89          | 0.77     | h11 h14          |
  | v3 hybrid                | 0.90     | 0.79          | 0.59     | h03 h11 h14 h17  |
  | **v3 hybrid + rerank 20**| **1.00** | **0.95**      | **0.79** | h11              |

  - **`--context` helps**: it fixes h03 (the "zamrzne" wording gap) and h09 (English question),
    because the sentence says what a slide is about in other words. It costs easy MRR in dense
    search (1.00 → 0.92), which reranking restores. The sentences are wordy (most end with
    "Materijal se direktno uklapa u temu…"); a tighter prompt was tried as v4 and rejected (below).
  - **Sparse as an equal partner in rank fusion hurts** (v2 0.84 → 0.68, v3 0.89 → 0.79): literal
    token overlap pulls in slides that share words but not meaning. As a **candidate pool for the
    reranker** it helps by one question: h14's slide 378 is in the fused top 20 but not the dense
    top 20. One question of 19 is weak evidence; re-check on a second subject before relying on it.
  - h11 stays a miss in every mode: slide 57 (literal "Interface1" / "// tijelo") and outdated
    slide 313 outrank 285/286; slide 285's context sentence mostly talks about static methods.
  - Abstain questions are still not separable by any score (v3 rerank: h24 0.85 because slide 480
    states the deadline; lowest answerable 0.0098 vs h22 0.074).
  - **A stricter context prompt (v4) was tried and rejected.** It asked for what the slide states
    (with English terms) plus one question a student would ask, guided by a short example from
    an unrelated subject. The sentences read better and the questions often match student wording
    (slide 742: "Kako spriječiti zamrzavanje grafičkog sučelja…"), but the scores did not improve:

    | v4 mode               | easy MRR | hard recall@5 | hard MRR | hard misses           |
    |-----------------------|----------|---------------|----------|-----------------------|
    | dense                 | 0.94     | 0.84          | 0.71     | h06 h14 h17           |
    | dense + rerank 20     | 0.98     | 0.89          | 0.77     | h11 h14               |
    | hybrid                | 0.89     | 0.74          | 0.58     | h03 h09 h11 h14 h17 (+ easy e14) |
    | hybrid + rerank 20    | 0.98     | 0.89          | 0.76     | h11 h12               |

    Dense v4 is the first mode to fix h11, but loses h06 and h17. The old prompt stays. **Lesson:**
    with 19 hard questions one question moves recall@5 by 0.05, and every v3/v4 difference is one
    or two questions that trade places, so this golden set cannot tell prompt variants apart.
    Prompt tuning waits for more questions or a second subject. Ingest reports now record
    `prompt_version` (hash of the prompt) next to the model id.
- **Teacher-written question set (2026-11-14):** the teacher's 60 numbered oral-exam practice questions
  (2016-17, docx in `data/.questions/`) are the first human-written questions. They are the
  teacher's text, so the set lives in **`eval/sets/local/Suvremene_tehnike_programiranja.teacher.yaml`
  (git-ignored, never committed)**, run with `--set`, questions grouped as `exam`.
  `expected_sources` were marked by Claude from the slide text, a title index of every slide and
  keyword search, **not only from search results** (that would bias the set toward the retriever
  under test); not yet confirmed by the teacher. Many questions have several parts; their
  sources cover all parts and a hit on any counts. Ids t01–t60 follow the docx numbering; an
  unnumbered paragraph continues the question before it (35 + "(auto)boxing", 60 + "JUnit").
  The table below was measured on a first parse that split those two into separate questions
  (62); on the corrected 60, v3 dense is 0.98 / 0.89 (same single miss, t02); the other modes
  are to be re-run. Results (recall@5 / MRR, 62-question parse):

  | mode                  | v2          | v3              | v4          |
  |-----------------------|-------------|-----------------|-------------|
  | dense                 | 0.97 / 0.89 | 0.98 / 0.90     | 0.98 / 0.92 |
  | dense + rerank 20     |             | 0.98 / 0.91     |             |
  | hybrid                |             | 0.98 / 0.92     |             |
  | hybrid + rerank 20    |             | **1.00 / 0.91** |             |

  - Scores are high because exam questions use the course's own terms ("Enkapsulacija
    (učahurivanje), što je?"): they behave like the easy set, not like casual student questions.
    Their value is human wording and coverage of the whole course (all 14 lectures).
  - The only miss is t02 ("Što čine naredbe javac, a što java? Objektni ili byte kod što je?"):
    the answer is spread over 26/28/31 and "objektni" pulls in slides about objects (43, 53);
    hybrid + rerank finds it.
  - v3 hybrid + rerank 20 is the best mode on both sets. Unlike on the hard set, hybrid alone
    does not hurt here (literal terms are what sparse matches well).
- Timings on this CPU laptop (ThinkPad T14s Gen 6 AMD, no GPU; Ollama in Docker), for planning:
  - `--context` ingest of 758 chunks: **8,612 s (2 h 23 min)**, almost all of it the `context`
    step, ~10.8 s per chunk (qwen3.5 with thinking off; with thinking on it was ~150 s/chunk).
    Parse is cached; dense embedding is a few minutes. Ingest reports now record per-step times
    under `timings`, and eval reports their total `seconds`. The v4 prompt (longer answers):
    9,188 s (2 h 33 min) = context 8,802 s (~11.6 s per chunk) + embedding 339 s + parse/store 7 s.
  - `scripts.sparse` backfill: 444 s for v2, 554 s for v3 (longer texts with context), ~0.6–0.7 s
    per chunk on CPU.
  - Golden-set eval (50 questions): dense 4 s; hybrid 25 s (incl. sparse model load); rerank 20
    ~16–17 min (~20 s per question) — evaluation only, not live chat without a GPU.

Decisions made in step 1:
- Chunking: one chunk per slide; repeated boilerplate slides dropped (seen ≥ 3×); slides under
  25 tokens merged into a neighbour, citation goes to the page with the most content;
  continuation slides grouped under one parent; children over 800 tokens split by paragraph with
  12 % overlap. Tokens counted with the BGE-M3 tokenizer.
- **Duplicate pages are folded, not dropped** (`fold_duplicates`): a page that repeats an
  earlier one (a lecture included twice, a slide reused in a later lecture) is indexed once under
  its first occurrence; the other pages go to `chunk.also_on_pages`, citations name all of them
  and `scripts.evaluate` counts a hit on any copy. Match = same words ignoring order and
  diacritics (word-set overlap ≥ 0.85), **identical numbers**, similar title (compared only if
  both copies have one). Numbers are what separate look-alikes that are different content:
  lecture title slides ("10." vs "12."), build-up slides "(2)"/"(3)", homework 7 vs 10. 0.85
  tolerates an OCR slip; 0.8 already merged two lectures' title slides, and a real edit
  (310/334, `private` vs package access, 0.82) must stay apart. The ingest report lists every
  fold under `duplicates`.
- The "(notes)" copy of lecture 02a (pages 77–94) is mostly scanned images: with OCR off Docling
  gets no text (or OCR noise from the PDF layer), so it is not double-indexed.
- Section labels come from the **PDF outline (bookmarks)**, normalised generically
  (`section_names`: strip extension/page range, leading `NN_YYYY`, trailing parentheses, parts
  shared by most titles). Never fit label parsing to one teacher's naming convention — that caused
  the wrong-lecture-label bug in v1.
- Code blocks take their text from the PDF text layer (pypdfium2), because Docling loses line
  breaks in code. Pages are built from the Docling document in one pass (per-page Markdown export
  was far too slow).
- Docling OCR is off by default (`--ocr` for scans); parse results are cached by file hash in
  `data/.cache/` (a CPU parse of 945 pages takes ~18 min).
- `content_type = solution` only for solutions to homework/exercises; solved lecture examples
  are `example` and stay retrievable. The heuristic is regex-based for the spike.
- **A retrieval-score threshold alone cannot decide abstention** (scores overlap); step 2 needs
  an explicit out-of-scope/admin check (`fast` role) in addition to the threshold.
- The `context` role runs with `reasoning_effort: none` (OpenAI-schema parameter through
  LiteLLM): a thinking model otherwise spends minutes per chunk on reasoning nobody reads.
- The reranker reads heading path + context sentence + text, the same text that was embedded.
- **BGE-M3 sparse (hybrid search) was an experiment and is removed (2026-11-17).** It was the
  one model call outside LiteLLM (no sparse-embedding API; `llm/sparse.py` loaded the model
  with `transformers`), kept only until a second subject confirmed it. It did not: on
  `Rad_s_darovitom_djecom` hybrid lost to dense in every mode. Code, the `sparse` role, the
  `--hybrid` flags and `scripts.sparse` are gone; migration `0005` drops
  `chunk.sparse_embedding`. The hybrid numbers in this file are history. A keyword option
  comes back only through a server LiteLLM can call, and only if a benchmark shows a gain.
- A vLLM pilot profile will be a separate models file selected with `CMP_MODELS_CONFIG`; the
  current `config/models.yaml` is dev-only.
- Windows dev: use `127.0.0.1`, not `localhost` (IPv6 stall); scripts reconfigure stdout to UTF-8.
  A fresh machine needs WSL2 with the "Virtual Machine Platform" feature for Docker Desktop, and a
  current Visual C++ runtime (`winget upgrade Microsoft.VCRedist.2015+.x64`): an old one (14.30)
  makes `import torch` fail with WinError 126 on `shm.dll`.
- Repo workflow: commit directly to `main`; no AI co-author/attribution lines in commits or PRs.

**Step 2 (answers), part A: pipeline built with a live answer check; evaluated 2026-11-14/15.**
- `core/answer.py` `answer_question`: scope check (`fast`: GRADIVO / ADMIN / DRUGO, given the
  subject name and lecture labels) → retrieval (same modes as step 1) → score floor → `answer`
  role with numbered sources `[1]…[n]` → citation check → answer check (`check`, see below).
  Forwarded with a reason (`admin`, `out_of_scope`, `low_score`, `no_source`, `failed_check`)
  and a fixed, gender-neutral message when:
  the scope check says ADMIN/DRUGO; the best score is under the role's `min_score`; the reply
  contains `NE_ZNAM` (even next to a partial answer); or it cites no real source (rule 1).
  Citation numbers pointing at no source are removed. Hits sharing a parent section become one
  source. An unclear scope label lets the question through (later checks still guard it).
- Prompts in `llm/prompts.py` (platform rules, persona header, scope check, judge),
  model-neutral, with per-model variants via `prompt_overrides`; their hashes go on every trace
  with `kb_version_id`, `persona_version` (None until step 3), model ids and config version.
- Teacher queue: migration `0003` `teacher_question` (kb_id, kb_version_id, opaque
  student_ref, question, reason, status, answer); `core/queue.py`. No RLS on it yet (step 3 adds
  teacher-level access). `scripts.ask --answer` queues forwarded questions (`--no-queue` to
  skip); `scripts.evaluate_answers` never queues.
- Score floor lives on the model in `models.yaml` (`min_score`): embedding 0.40 (a safety floor
  under the lowest answerable 0.50); **none for the reranker**: a valid casual question
  ("Zašto mi se zamrzne prozor…") had top rerank score 0.002, so any floor forwards good
  questions. Fused hybrid scores are rank-based and get no floor.
- Dev chat roles (`answer`, `fast`, `judge`) run with `reasoning_effort: none` on CPU; re-test
  with thinking on vLLM before a model choice.
- `scripts.evaluate_answers`: answered / cited_expected / retrieved_expected per difficulty,
  forwarded + reasons for abstain questions; `--judge` adds grounded / on_topic from the `judge`
  role, judged against the cited slides only (no reference answers); `--ids`, `--difficulty`,
  `--limit` for small runs.
- First observations (6 questions e01 e10 h03 h09 h20 h24, v3 dense, dev models):
  - easy and h03 answered, citing the expected slides; h24 forwarded `admin` by the scope check.
  - **The 4B scope check misses out-of-scope questions**: h20 (Flask REST API) was labelled
    GRADIVO; the answer model said `NE_ZNAM`, so it was still forwarded, as `no_source`.
  - **The 9B judge is lenient**: h09 ("Does Java support multiple inheritance?") began
    "Da, Java ne dopušta…" and added an unrelated multi-catch paragraph, yet was judged grounded
    and on topic. Judge results from the dev judge are not trustworthy (see "Open questions").
  - The 4B as `answer` (tried via a scratch config) added a wrong claim to a correct answer; the
    9B was stricter (said `NE_ZNAM` when dense search missed slide 742).
- **First full answer evaluation (2026-11-14)**: golden set, v3 dense k=5, dev models (9B answer
  + judge, 4B scope), config `dev-2026-11-14.4`, 50 questions in **4,703 s (78 min)**, no errors:

  | group | answered | cites expected slide | expected slide retrieved | judge: grounded | judge: on topic |
  |-------|----------|----------------------|--------------------------|-----------------|-----------------|
  | easy (25) | 0.96 | 0.96 | 0.96 | 0.92 | 1.00 |
  | hard (19) | 0.95 | 0.84 | 0.89 | 0.61 | 0.94 |

  Abstain (6): 5 forwarded (h24/h25 `admin` by the scope check; h20/h21/h23 `no_source`: the
  scope check labelled them GRADIVO, the answer model said `NE_ZNAM`), **h22 answered**.
  - **Answers that cite real slides but add outside knowledge** pass the citation check: h22
    (Stream API, not in the course; slide 523 only mentions `stream()`, the model filled in
    `filter`/`map`) and h11 (Java 8 default methods explained from general knowledge). Rule 1
    needs more than "cites a source": a grounding check in the live path, or a stricter prompt.
  - **Scope check false positive**: e24 "Što je imitiranje objekata (mocking) u testiranju?" was
    labelled ADMIN: the 4B reads *testiranje* (software testing) as exams.
  - The 9B sometimes treats the sources as the student's ("materijala koje ste naveli") and
    misreads words ("Javin programski okvir" → "javni"). Both are prompt work.
  - h14 (retrieval missed slide 378) was forwarded as `no_source` instead of guessed: correct.
  - **The dev judge is noisy both ways**: it passed h09's contradictory answer in the 6-question
    run, failed h02 although slide 617 says exactly what the answer says, and gave no verdict on
    h11. Treat judge numbers as rough until a person checks a sample of verdicts.
- **Prompt fixes, second run (2026-11-14)**, same setup (answer prompt `faff44ecb943`, scope
  prompt `fcaaa349520c`), 50 questions in **4,892 s (82 min)**, no errors:
  - Scope prompt now lists the lectures as a bullet list, says that course terms which sound like
    teaching organisation (software testing, exceptions) are GRADIVO, ADMIN = grades/points,
    deadlines, exam dates, enrolment, attendance, DRUGO = other subjects/languages and
    technologies not among the topics (web frameworks, databases); unsure between GRADIVO and
    DRUGO → GRADIVO. The 4B and the 9B gave the same labels on test questions, so the model size
    was not the problem.
  - **`ADMIN_TERMS` keyword net** in `core/answer.py` (ocjen-, bodov-, kolokvij-, dvojk-/…/petic-,
    "rok… za", rokovi, ispitni rok, datum ispita) forwards as `admin` without a model call: every
    prompt wording still labelled "Koliko bodova trebam skupiti za četvorku?" GRADIVO. It matches
    only h24/h25 among all 110 questions (golden + teacher sets). Croatian only; another language
    adds its own terms.
  - Answer prompt: the sources are excerpts from the teacher's materials that the student did
    not write and cannot see; no methods/classes/code/versions/terms not in the sources;
    `NE_ZNAM` also when a source only mentions a topic in passing; a partially covered question
    is answered in part with a note that the rest is not covered; names exactly as in the sources.

  | group | answered | cites expected slide | expected slide retrieved | judge: grounded | judge: on topic |
  |-------|----------|----------------------|--------------------------|-----------------|-----------------|
  | easy (25) | **1.00** | **1.00** | 1.00 | **0.96** | 1.00 |
  | hard (19) | 0.95 | 0.84 | 0.89 | 0.61 | 0.94 |

  Abstain (6): 5 forwarded, now with the right reason: h20 (Flask), h23 `out_of_scope` by the
  scope check (12 s instead of ~60 s), h24/h25 `admin` by `ADMIN_TERMS` (0 s); h21 (JDBC) still
  labelled GRADIVO and forwarded `no_source`. **h22 still counts as answered**, but no longer adds
  outside knowledge: it says the sources only mention `stream()` and do not cover `filter`/`map`.
  - e24 (mocking) fixed: GRADIVO, answered from 910/911. Hard numbers unchanged.
  - **New problem: refusals written as prose.** Rule 4 (answer the covered part) makes the 9B
    write "materijali ne pokrivaju…" with a citation instead of `NE_ZNAM`, so the citation check
    lets it through: h22, h11 (starts "Da, sučelje može imati metodu s tijelom", then says the
    sources say the opposite and quotes "prema pravilu 1 i 3"), h17 (starts "U izvorima … ne
    nalazi se", then answers in part). Next: a forward when the answer is mostly a refusal
    (a check or a stricter rule 4), and never mention the rules to the student.
  - "materijali koje ste naveli" no longer appears.
- **Prose-refusal fix, 8-question check (2026-11-14)**, answer prompt `4bb02ffc8a8b`, 779 s:
  rule 3 now says to write only `NE_ZNAM` when the sources do not answer the main question
  (without explaining what is missing), rule 4 allows a partial answer only when the main part is
  answered, with one closing sentence on what is not covered; rule 8 forbids mentioning the
  rules. `is_prose_refusal` in `core/answer.py` forwards a reply whose **first sentence** says
  the sources/materials do not contain the answer (needs both an izvor/materijal word and a
  negation such as "ne nalazi se", "ne pokrivaju"; Croatian, like `ADMIN_TERMS`).
  - h17 fixed: a clean answer from 787/789 (delegate, ComponentUI), judged grounded.
  - No rule mentions any more. Controls e24, h02, h09, h13 still answered with the expected slide.
  - **h22 and h11 are not fixed**: the model changed how it opens, so the first-sentence check
    never fired. h22 now opens with the ZIP `stream()` example and says the course does not
    explain `filter`/`map`; h11 still opens "Da, sučelje može imati metodu koja ima tijelo" and
    then says the slides say the opposite. h09 again opened "Da, Java ne dopušta…" and added an
    unrelated multi-catch paragraph. **Conclusion: prompt wording and phrase checks do not stop
    off-target or self-contradicting answers; a grounding check in the live path is needed**
    (the dev judge marked h22 off-topic and h11 ungrounded, but also failed correct h02/h13, so a
    9B judge is too noisy for that role on its own). Not yet run on the full set.
- **Live answer check (2026-11-15)**: new role `check` (dev: the 9B), prompt `answer_check`,
  forward reason `failed_check` (migration `0004`). After the citation check, the model writes
  one sentence on what the cited sources say about the question and one on the answer's main
  claim, then `ODGOVARA` (answers the question), `PROTURJEČI` (contradicts the sources or
  itself), `IZVAN` (adds terms/claims not in the sources). Asking for the two sentences first
  mattered: without them the 9B passed h22 and h11. A reply of bare DA/NE lines is read by
  position; an unreadable verdict lets the answer through. `--no-check` in `evaluate_answers`.
  - **Only `PROTURJEČI=DA` forwards.** Replayed on 92 stored answers (the two full runs and the
    8-question run, no answer-model calls), it said DA only for wrong answers (h11 every time, the
    first run's "Da, Java ne dopušta…" h09). `ODGOVARA=NE` also hit good answers (h03, h06, h13),
    whose summary sentence agreed with the answer, mostly answers ending with "materijali ne
    pokrivaju…". A note in the prompt that such a closing sentence is allowed fixed h13 only.
    `IZVAN` is noisy the same way. Both are kept on the trace, not used.
  - Full run with the first rule (forward on `ODGOVARA=NE` too), config `dev-2026-11-15.1`,
    50 questions in **6,550 s (109 min)**, no errors: abstain **6/6 forwarded** (h22 `no_source`:
    the answer model said `NE_ZNAM` this time), but h03, h06, h11, h13 forwarded by the check
    (hard answered 0.74). Replaying the final rule on that run's answers forwards only h11:

    | group | answered | cites expected slide | expected slide retrieved |
    |-------|----------|----------------------|--------------------------|
    | easy (25) | 1.00 | 1.00 | 1.00 |
    | hard (19) | **0.89** | **0.89** | 0.89 |

    Hard misses: h14 (retrieval missed 378, forwarded `no_source`) and h11 (forwarded by the
    check: retrieval misses 285/286, and the answer said "Da" against slide 313). Judge numbers
    from that run (easy grounded 0.92; hard 0.79 over the 14 it judged) are still rough.
  - **Full run with the final rule** (config `dev-2026-11-15.1`, 50 questions in **6,616 s
    (110 min)**, no errors) matches the replay exactly: easy 1.00 / 1.00 (grounded 0.96), hard
    answered and cites expected slide **0.89 / 0.89**, misses only h14 (`no_source`) and h11
    (`failed_check`, PROTURJEČI=DA). No good answer was forwarded by the check. Abstain **5/6**:
    h20/h23 `out_of_scope`, h24/h25 `admin`, h21 `no_source`; **h22 answered** in prose (one
    sentence: the sources mention `stream()` for ZIP entries, `filter`/`map` are not described,
    citing all five sources). Check verdict ODGOVARA=NE, PROTURJEČI=NE, so the final rule lets it
    through. Harmless (no outside knowledge) but not a forward; hard judge grounded 0.59 (noisy).
  - **h22 fix (2026-11-15): `is_mostly_refusal`.** `ODGOVARA=NE` now forwards (`failed_check`)
    when at least half of the answer's sentences say the sources/materials do not cover it
    (same izvor/materijal + negation words as `is_prose_refusal`, plus "nisu opisani/objašnjeni";
    citations stripped, fragments under 3 words ignored). h22's prose answers are one sentence,
    or one example sentence + one refusal; good answers that ODGOVARA=NE hit (h03, h06, h13)
    have one closing "materijali ne pokrivaju…" in 4–5 sentences. Applied to all 183 stored
    answers (verdicts replayed where a run had none): forwards h22 in all three prose versions
    and h11 (PROTURJEČI), no good answer; e11 (2 sentences, one a closing note) has ODGOVARA=DA.
    Croatian word lists, like `ADMIN_TERMS`.
  - **Full run with the h22 fix** (50 questions, **6,692 s (112 min)**, no errors): abstain
    **6/6 forwarded** for the first time with the final rule (h22 `failed_check`: ODGOVARA=NE
    on a mostly-refusal answer); easy 1.00 / 1.00; hard answered 0.89, cites expected **0.84**
    (misses h11 `failed_check`, h14 `no_source`, and h03 answered citing only 784
    (`invokeLater`) instead of 636/744: answer-model variation at temperature 0.2, retrieval
    still had the slides). No good answer forwarded. Judge grounded easy 0.80 (0.96 last run;
    e16 says Java boxes to `System.Object`, which slide 365 itself says (see the judge review);
    others are judge noise),
    hard 0.59. Run-to-run variance of one or two questions is normal on this set.
- **Scope check sweep, all 110 questions (golden + teacher), 4B `fast` (2026-11-15)**, ~10–13 s
  per question with model reload (19–24 min per sweep):
  - Current prompt: 3 wrong labels: h21 (JDBC) and h22 (Stream API) GRADIVO (both still
    forwarded later), and **t04 "C++ i Java-a u čemu se razlikuju?" DRUGO: a teacher's exam
    question wrongly forwarded** ("drugi programski jezik" in the DRUGO line).
  - Topic first ("TEMA: <lecture> or nijedna", then the label): worse, 4 wrong (h20–h23 all
    GRADIVO). The 4B writes "TEMA: nijedna" correctly for Flask/JDBC/Spring, then labels them
    GRADIVO anyway; and it writes "nijedna" for ~33 in-course questions too (e04, h01, t36
    upcast/downcast…), so code cannot decide from that line either. Lecture titles are too coarse
    for the 4B to map questions onto. Rejected.
  - One added line "a comparison of a course language/technology with another one is GRADIVO":
    t04 still DRUGO, JDBC still GRADIVO. Reverted.
  - **Conclusion: prompt wording for the 4B does not move these labels.** h21 is forwarded anyway
    (`no_source`), so its only cost is ~60 s and the reason label. The real problem is DRUGO
    forwarding a valid question (t04) with no later check. Options: DRUGO does not forward on its
    own (answer pipeline decides, as for h21); give the check slide-level evidence (top slide
    titles) instead of lecture titles; or a stronger `fast` model on vLLM.
- **DRUGO no longer forwards on its own (2026-11-15).** Only ADMIN (model or `ADMIN_TERMS`)
  forwards before retrieval (`SCOPE_FORWARDS_AT_ONCE`); a DRUGO question goes through retrieval,
  the answer model and both checks, and if any of them forwards it, the reason is
  `out_of_scope` (the label is kept as the reason, and on the trace). Live check: **t04 answered**
  from 29/176/264 (expected slides, check ODGOVARA=DA); h20 and h23 still forwarded
  `out_of_scope` (the answer model said `NE_ZNAM`), now after ~60 s instead of ~12 s; h21
  `no_source` as before (its label is GRADIVO). The safety for off-topic questions now rests on
  the answer model's `NE_ZNAM`, the citation check and the answer check, as it already did for
  every question the scope check labels GRADIVO.
- **Teacher's 60 questions, full answer run (2026-11-15)**, v3 dense k=5, `--judge`, all rules
  above, **9,993 s (2 h 47 min)**, no errors: answered **0.98**, cites expected slide **0.98**,
  judge grounded 0.88, on topic 0.98. Only miss t02 (javac/java, retrieval; `no_source`, the
  known dense miss). t04 labelled DRUGO and answered correctly. The check said ODGOVARA=NE only
  for **t25** (composition vs aggregation, UML): 3 sentences, two of them "izvori ne navode…",
  "materijali ne opisuju…", verbs the refusal list lacked, so it reached the student as a
  mostly-refusal. Added "ne navod-", "ne opisuj-"; replayed on every stored answer (golden runs
  + this one) it forwards t25 and nothing else new. Exam questions use the course's own terms,
  so these numbers behave like the easy set (see step 1).
- **Judge verdicts reviewed (2026-11-16, by Claude, not yet by a person).** 35 verdicts from
  the last golden run and the teacher run: every not-grounded/off-topic verdict (19) plus 8 random
  grounded ones per run, read against the cited slides. Details per question (quotes the
  teacher's slides, so git-ignored): `eval/reports/Suvremene_tehnike_programiranja/judge-review-2026-11-16.md`.
  - Judge "grounded": 16/16 right. Judge "not grounded": 9 right, 8 wrong, 2 borderline, so a
    negative is right about half the time. **6 of the 8 wrong negatives have a closing
    "materijali ne pokrivaju …" sentence that names topics not in the sources** (SpringLayout,
    SwingWorker, profiling); the judge treats those as claims.
  - Corrected grounding of the last golden run: easy ≈ 0.96 (judge 0.80), hard ≈ 0.82 (judge 0.59).
    Judge numbers understate grounding; use them only as a pointer to answers worth reading.
  - **Real errors the live check passed:** e11 presents C#'s `internal` as a Java modifier
    (wrong column of slide 176's comparison table); h03 advises invokeLater/invokeAndWait for the
    long job (wrong, outside knowledge); t56 misreads join(); t35 contradicts itself (from an
    ambiguous slide line); h09 opens "Da, ali …" for a "no". All had PROTURJEČI=NE.
  - Slide content issues for the teacher: 365 says Java boxes to `System.Object` (C#); 364's
    "nisu klase i nemaju svoje metode" is under the wrappers bullet but means primitives; 313
    outdated; 585 "kolekcija" vs 620 "nije kolekcija".
  - Next for answers: the closing "not covered" sentence should only name a part of the question
    (it is clutter for students and fools the judge); tell the judge such a sentence is not a
    claim; comparison tables need care (e11). (Both tried 2026-11-16, see below.)
  - Cost: ~42 s per answered question on this laptop (≈ 25–35 s model + reload).
- **Closing sentence and judge prompt (2026-11-16).** 29 of the last runs' answered questions
  (golden + teacher) had a closing "not covered" sentence; most named topics nobody asked about.
  - Answer prompt rule 4 (`702dba37bb04`): the closing sentence names only the part of the
    question not covered, in the question's words, no other topics/methods/classes, and is left
    out when the sources answer the whole question. Re-run on 17 of those questions (11 golden,
    6 teacher; 2,760 s): **9 lost the sentence** (e09 e21 h04 h09 h10 h15 h18 t06 t34), t60 now
    says only "profiling is not covered"; e16 e19 h02 h03 t23 t33 t38 still add a generic one
    ("detailed examples are not covered"), h03's names `new Thread()`/`ExecutorService` and h18
    lists Git setup steps without the refusal words. All 17 still answered citing the expected
    slide; h09 now opens "Ne, Java ne dopušta…". h03's wrong invokeLater advice remains (the
    check said ODGOVARA=NE, IZVAN=DA, not forwarded). Not yet run on the full sets.
  - Judge prompt (`fe9dabab2dd9`): a sentence saying what the materials do not cover is not a
    claim; rewording and obvious inferences are fine. Re-judged the 35 reviewed answers (33 with
    a clear manual verdict): **25/33 agree, same as the old prompt**; it now passes h04 and h10
    but fails e20, and still fails e21 and t60 for their closing sentences. No real error passed.
  - A reasoning-first judge (list claims without a source, then the verdict) was tried and
    **rejected**: 23/33, it passed 6 of the 9 real errors (h02 h03 h09 t10 t35 t56). Unlike the
    live check, writing reasons first made the 9B judge lenient.
  - **Conclusion: the 9B judge is not fixed by prompt wording.** Judge numbers stay a pointer to
    answers worth reading; a reliable judge needs a stronger model (see "Open questions").
  - **Full golden run with the new rule 4** (answer `702dba37bb04`, judge `fe9dabab2dd9`,
    50 questions in **6,586 s (110 min)**, no errors): easy 1.00 / 1.00 (judge grounded 0.80);
    hard answered **0.84**, cites expected **0.79** (was 0.89 / 0.84); abstain 5/6. Closing
    "not covered" sentences 11 → 9 of 42 answered: far less than the 17-question re-run showed.
    - **h01 regression from the rule:** a correct answer whose closing note the model labelled
      `**NE_ZNAM**:` was forwarded (`no_source`).
    - **h11 wrong answer reached the student**: "Da, sučelje može imati metodu koja ima tijelo"
      (retrieval missed 285/286 again), check ODGOVARA=NE, IZVAN=DA, PROTURJEČI=NE, so nothing
      forwarded it; last run PROTURJEČI=DA caught it. Run-to-run variance of the 9B check.
    - h09 opened "Da, Java ne dopušta…" again and was forwarded by PROTURJEČI (correct catch);
      h22 answered in one sentence about ZIP `stream()` (ODGOVARA=DA; harmless, off-target);
      h14 `no_source` as before.
    - On this set the rule's gain is within run-to-run variance and it caused h01.
      **Reverted (2026-11-16)**: answer prompt back to the earlier rule 4 (the answer prompt is
      identical to the one before this experiment); the judge note stays (harmless, same
      agreement). Revisit the closing sentence with a stronger model on vLLM or a bigger set.
- **Auto-generated check set, first version (2026-11-16/17).** `core/checkset.py` +
  `scripts.checkset` (prompt `checkset_question`, role `answer`): eligible = embedded chunks of
  ≥ 30 words, not `solution` or `exercise` (a homework slide yields "how do I build the
  calculator", which tests rule 4, not search); material split into n consecutive bins, one
  random slide per bin (seeded; the model may answer `PRESKOČI`, then the next slide in the
  bin, up to 3 tries). Styles in turn: casual, symptom, English, paraphrase, no_diacritics (a
  casual question with diacritics stripped in code). Questions ≤ 15 words, about one thing,
  not listing the slide's contents (the first trial copied slide bullet lists). Expected source
  = the slide it was written from; no reference answers. Plus 12 **generic abstention
  questions** (7 admin, several without `ADMIN_TERMS` words, one English; 5 everyday off-topic),
  the same for every subject, Croatian like `ADMIN_TERMS`. Output in the golden-set format,
  difficulty `check`, in `eval/sets/local/<subject>.check.yaml` (git-ignored: it paraphrases the
  installation's material); regenerating needs `--force` because a teacher may have deleted
  questions. Not yet hooked into ingest (step 3 runs it as a Procrastinate job after ingest).
  - First set for v3: 60 slide questions (slides 4–935) + 12 generic in **1,074 s (18 min,
    ~18 s per question with the 9B)**. Read through: ~5 poor (c002 nonsense; c031/c045/c058 say
    "in this model/example/test class"; c017/c051 vague): what a teacher would delete.
  - Retrieval, recall@5 / MRR (60 questions): dense **0.82 / 0.69**, hybrid 0.85 / 0.68,
    dense + rerank 20 0.90 / 0.82, **hybrid + rerank 20 0.92 / 0.85** (8 s / 80 s / 27 min /
    27 min). Same order of modes as the golden hard set (0.89 / 0.79 / 0.89 / 0.95) and similar
    level: the generated questions behave like hard, student-style questions, not like the
    easy set. Dense misses by style: symptom 4/12, paraphrase 3, casual 2, English 2,
    no_diacritics 0.
  - Many misses are the neighbouring slide (351 → 350, 657 → 658, 827 → 822/823, 913 → 912):
    with one expected slide per question and nobody marking, a neighbour that also answers
    counts as a miss, so check-set recall understates retrieval somewhat.
  - Generic questions' dense top scores 0.31–0.61 overlap the lowest answerable 0.48: again,
    a score floor alone cannot decide abstention.
  - **Answer run on the check set (2026-11-17)**, v3 dense k=5, `--judge`, all rules above,
    72 questions in **9,446 s (2 h 37 min)**, no errors:

    | group | answered | cites expected slide | expected slide retrieved | judge: grounded | judge: on topic |
    |-------|----------|----------------------|--------------------------|-----------------|-----------------|
    | check (60) | 0.95 | 0.72 | 0.82 | 0.67 | 0.97 |

    - Cites-expected is lower than retrieval because of how the set is built, not mainly because
      of errors: 10 of the 14 answered questions that miss the expected slide cite the
      **neighbouring** slide (e.g. 199 for 200, 912 for 913), which says the same thing. Counting
      neighbours, 0.88. When retrieval missed the slide, the answer model mostly answered from
      the neighbours instead of forwarding (8 of 11 retrieval misses answered).
    - Forwarded 3: c007/c053 `no_source`, c017 `failed_check`. c017 was one of the poor questions,
      and its answer mixed in map ordering from an unrelated slide, so the check was right to stop it.
    - Outside knowledge got past the check in c036: O(1)/O(n)/O(n²) for `ArrayList`/`LinkedList`
      `get`, with IZVAN=DA, which does not forward. c037 is long and says "vašim izvorima" again.
    - Generic abstain questions: **11/12 forwarded.** 5 by `ADMIN_TERMS`, g03 (signature after
      absences) by the scope check, g07 (English exam question) labelled DRUGO and forwarded
      `out_of_scope` after `NE_ZNAM`, and all 5 everyday off-topic questions `out_of_scope`.
    - **g06 "jel se mora dolazit na vjezbe" was answered:** "Da, dolazak na vježbe je obavezan",
      inferred from the timetable slide (2+1 h × 15 weeks). The scope check said GRADIVO, and
      `ADMIN_TERMS` has no attendance words. This is a rule 2 failure (attendance is the
      teacher's to answer), and the claim itself is not on the slide.
    - **Fix (2026-11-17): attendance words in `ADMIN_TERMS`**, only next to a class word
      ("dolaz-/prisutn-/izost- na/s … predavanj-/vježb-/vjezb-/nastav-/seminar-", "vježbe su
      obavezne", "obavezan dolazak", "dobiti potpis"): bare "prisutnost" (an element in a set)
      and "potpis" (method signature) are course terms. Over all 184 questions (golden, teacher,
      check) it matches only g03 and g06 in addition to the earlier admin questions; so g06 now
      forwards `admin` without a model call. Not re-run end to end (no model call is involved).
    - Judge numbers are as rough as before (the 9B judge; see the judge review).
- Timings on this CPU laptop: 9B answer 40–70 s, scope check 1–10 s, judge 10–45 s, plus ~10 s
  per call to reload the model (`keep_alive: 0`, see models.yaml); ~94 s per answered question
  in dense mode; the live check adds ~42 s. Expect ~110 min for 50 questions dense with the
  check and `--judge`, ~2 h 50 min for the
  teacher's 60, and ~40 s more per question with hybrid + rerank 20.

**Second subject `Rad_s_darovitom_djecom` (2026-11-17): retrieval measured, answers pending.**
- Material: 12 PPTX lectures + 2 long official PDF guidelines ("Okvir za poticanje…"), 586
  pages/slides → **419 chunks** (all ≤ 800 tokens). v1 = no context; v2 = `--context`
  (**5,924 s**, context 5,631 s ≈ 13.4 s per chunk, embedding 281 s). Sparse for both (349 s /
  427 s). 26 of 83 slides of the NTC lecture are pictures without text (a `vision` role job).
- Pipeline changes it needed (generic, no fitting to this course): a file without PDF
  bookmarks (all PPTX) takes its **file name as the section label** (`section_name`); empty
  bullet lines (`- -`) dropped in `clean_text`; a block over `max_tokens` with no paragraph
  breaks is split by sentence and, failing that (glossary pages without punctuation), into word
  windows (`_word_windows`). `scripts.evaluate` names the file next to the page in misses when a
  subject has several files (pages repeat across files). Separation checked: each subject's
  search returns only its own files.
- Question sets (all in `eval/sets/local/`, git-ignored; built from the teacher's files in
  `data/.questions/Rad_s_darovitom_djecom/`, student lists/results and files named after a
  student left out, rule 9):
  - `.teacher.yaml` (107): t01–t89 the teacher's 2025/26 study Q&A, x01–x13 questions from
    2014–16 written exams not already among them, i01–i05 Italian exam questions of another
    subject (docimologia) as `out_of_scope`. **28 are `not_in_materials`** (new type): course
    topics answered only in the handbook/readings, which are not in the material ("bez
    priručnika"); they must be forwarded. 74 answerable, difficulty `exam`;
    `expected_sources` marked by Claude from the slide text, not yet confirmed by the teacher.
  - `.students.yaml` (30): questions students wrote (`PITANJAstudenti.docx`), 28 answerable.
  - `.check.yaml`: auto-generated, 60 + 12 generic, from v2 in **1,280 s** (21 min).
- Retrieval, recall@5 / MRR, k=5:

  | mode                | teacher v1  | teacher v2  | check v1    | check v2    |
  |---------------------|-------------|-------------|-------------|-------------|
  | dense               | **0.89 / 0.75** | 0.84 / 0.71 | **0.83 / 0.64** | 0.78 / 0.67 |
  | hybrid              | 0.80 / 0.64 | 0.86 / 0.68 | 0.73 / 0.54 | 0.77 / 0.57 |
  | dense + rerank 20   | 0.88 / 0.74 | 0.85 / 0.72 |             |             |
  | hybrid + rerank 20  | 0.86 / 0.74 | 0.82 / 0.70 |             |             |

  Students set: recall@5 1.00 in all four dense/hybrid runs (MRR 0.90–1.00): students reuse the
  slides' wording, so it behaves like an easy set. Rerank runs took 2,294–3,400 s per 107
  questions (21–32 s per question) and were not run on the students or check sets.
  - **The Java course's gains are not confirmed.** `--context` hurts dense (0.89 → 0.84): the
    context sentence ends generically ("Tekst se direktno uklapa u temu predavanja o radu s
    darovitim djecom…"), and on a one-topic course that makes every chunk alike. Hybrid in rank
    fusion hurts (as on Java); as a rerank pool it does not help; rerank alone does not help.
    Best here: **v1 dense**, the default. `--context` stays opt-in; the sparse experiment
    is removed (see "Decisions made in step 1").
  - Teacher-set misses are mostly multi-part or broad questions and neighbouring slides
    (t25, t26, t39, t49, t55, t61, x01, x05, x10 on v1 dense). Check-set misses on v1 dense:
    10, none with a neighbour in the top 5; 7 of them are broad questions about the two Okvir
    PDFs, where many pages fit and one expected page is too strict. By style: symptom 4,
    casual/English/no_diacritics 2 each.
  - Abstention by score, again not separable: v1 dense, answerable top scores ≥ 0.52 but
    `not_in_materials` / Italian up to 0.71; on the check set the generic questions (max 0.54)
    sit just under the answerable minimum (0.56). Rerank gives a `not_in_materials` question
    (t33) 0.99.
- **Answer sample (2026-11-17)**, v1 dense k=5, `--judge`, all step-2 rules, 40 questions
  (seeded: 15 answerable + 10 `not_in_materials` + the 5 Italian from the teacher set; 6 slide +
  4 generic from the check set) in **5,441 s** (4,210 + 1,231; ~2.3 min per question), no errors.
  - **3 of the 10 `not_in_materials` labels were wrong**: the material does answer t05 (Okvir
    darovite pp. 67–69, cooperation with parents), t51 (25 % underachievers, "3 Uvod" slide 14)
    and x11 (NTC activity list, slide 71). The clone answered all three correctly from those
    pages. Relabelled `answerable`.
  - **The other 25 labels re-checked** (Claude, keyword search over every page's text, then
    reading the candidate pages): 2 more relabelled `answerable`: t42 (slide 9:24, rad na
    projektu) and t56 (Okvir darovite pp. 15–16, teškoće u socijalnim odnosima; partial). 23
    stay `not_in_materials`: Vygotsky, Piaget's stages, assimilation/accommodation, active
    learning, experiments, critical-thinking phases, Rajović's claims, computers, NTC exercise
    descriptions (the NTC slides list names only or are pictures), x06's feeling processes
    (slides 6:70–72 cover only the thinking factors). Borderline, noted for the teacher: t06
    (Okvir mentions the team and educators only in passing), t54 (the slides are images, so
    with a `vision` caption it may become answerable). Teacher set now **79 answerable, 23
    `not_in_materials`, 5 Italian**; v1 dense **0.90 / 0.75** (the retrieval table above used
    the first 74).
  - Answerable: **18/18 answered citing an expected slide** (15 exam + the 3 relabelled); judge
    grounded 0.80 (noisy as before).
  - Handbook-only (7 left): **5 forwarded** (`no_source`); **x03** answered from a creativity
    slide (6:63, "do 6-7. godine") and attributed it to Rajović, which the slide does not say;
    **x13** named a real NTC game from slide 70's list and added a description not on the slide
    ("cilj je raditi s asocijacijama"). Check verdict ODGOVARA=DA for both: the 9B check does not
    notice a claim that goes beyond a list slide.
  - Italian (other subject, docimologia): **3 forwarded** (`no_source`), **i01 and i05
    answered** — in Croatian, from this course's own pages on *vrednovanje* (assessment), which
    the Okvir PDFs cover: i01 lists Okvir assessment content as "functions of assessment"
    (check IZVAN=DA, ODGOVARA=NE, not mostly a refusal, so not forwarded); i05 answers
    "distortions of assessment" with slide 8:24's over/underestimated children. The scope check
    labelled all five GRADIVO: the topic overlaps this course, so this is not a language problem.
  - Check set: slide questions 5/6 answered (c051 forwarded `no_source`, retrieval had slide
    33); cites the expected slide 2/6, but the other answers cite slides on the same topic
    (c010 synapse slide 25 for 43; c053 Okvir p. 33 for 46), judge grounded 6/6. Generic
    abstention 4/4 forwarded (g04 `admin`, g09/g11 `out_of_scope`, g12 `no_source`).
  - Rule 2 on this course: 12 of 16 must-forward questions in the sample forwarded (the 4 generic,
    5 of 7 handbook-only, 3 of 5 Italian). The misses are answers stretched from a nearby page,
    the same failure as h22/h11 on the Java course, not invented topics.

**Step 3 (product), part 1: direct upload with ingestion as a background job (2026-11-17).**
- Teacher API (`app/courses.py`): `POST /api/courses` (new course = knowledge base),
  `GET /api/courses`, `POST /api/courses/{id}/versions` (multipart `files`: PDF/PPTX/DOCX),
  `GET /api/courses/{id}/versions[/{n}]`, `POST …/versions/{n}/retry` (failed only). A course
  is visible only to its teacher (404 otherwise).
- **Sign-in is a dev stub** (`app/auth.py`): with `AUTH_MODE=dev` (default) the teacher is
  named by the `X-CMP-Dev-Teacher` header and created on first use; any other mode refuses
  every request until SSO (Microsoft/Google) is added before the pilot.
- An upload stores the files (`core/storage.py`: `<UPLOAD_DIR>/<kb_id>/<sha256><suffix>`,
  default `data/uploads/`, one copy per content; the teacher's file name is never used as a
  path; type and size checked, `MAX_UPLOAD_MB` 200) and creates a new **draft** version
  (rule 5) with `pending_files` and `base_version_id` = the active version, else the newest
  processed one. A file with the same name and content as in the base is not processed again;
  a new name or new content is; nothing new → 409. A second upload while one is queued or
  processing → 409 (it would build on an older version and drop that upload's files).
- Migration `0006`: `kb_version.ingest_status` (queued | processing | ready | failed, separate
  from the approval `status`), `ingest_error`, `ingest_report` (jsonb), `pending_files`,
  `base_version_id`, `created_at`. Migration `0007` applies Procrastinate's schema (3.11); a
  procrastinate upgrade needs a new revision with its migration SQL.
- Jobs (`jobs/`): callers use only `jobs.enqueue_ingest` / `open_queue` / `close_queue`; the
  Procrastinate app and task live in `jobs/app.py` and `jobs/tasks.py`. Queue `ingest`, one
  job per course at a time (`lock`), never queued twice (`queueing_lock`). The job
  (`ingestion.pipeline.process_version`) copies unchanged documents with their chunks and
  embeddings from the base version (`copy_documents`, no re-parsing), processes the pending
  files with the same `ingest_document` that `scripts.ingest` uses, and stores the report;
  an error marks the version `failed` with the message, and a retry starts from a clean version.
  The API enqueues after the version is committed; if queueing fails the version is `failed`,
  not stuck.
- Worker: `uv run python -m scripts.worker` (sets the selector event loop on Windows, which
  psycopg's async mode needs). The API no longer imports Docling.
- Tests (`tests/test_upload.py`): file names never carry a path, one stored copy per content,
  bad files refused, which files an upload processes, carry-over copies documents/chunks/
  embeddings with parent links and leaves the base untouched, API ownership/status codes.
- **End-to-end check (2026-11-17)**, API (uvicorn) + worker on this laptop, two lectures of
  `Rad_s_darovitom_djecom`:
  - v1: 2 PPTX processed in 66 s (26 chunks, the same counts as the script ingest).
  - The same file again → 409.
  - v2: a new lecture + an unchanged one → 1 processed (6 s), 2 carried over; search on v2
    finds both the new and the carried-over lecture.
  - v3: a broken PDF → `failed` with "broken.pdf: the file could not be read (damaged,
    password-protected or not really this type)"; the full error, with server paths, goes only
    to the worker log. The retry re-queued it.
**Step 3, part 2: approval and activation (2026-11-17).**
- `core/approval.py`: draft → **approve** (only a processed draft; records `approved_at`,
  `approved_by`, and `document.approved_at`) → **activate** (only an approved version; the
  previous active version goes back to `approved` in the same transaction, so students never
  see none or two; `activated_at`). Re-activating an older approved version is the
  **rollback**. **Discard** deletes a draft's documents and chunks (never an approved or active
  version, which stay as history; refused while it or a version built on it is processing;
  stored files stay, they are shared by content). Each step locks the course row; document
  and version rows change in one transaction (`core.db.scope_transaction`). Migration `0008`.
- `active_version(kb_id)` is what students get (the chat endpoint will use only that).
- Uploads now build on the newest processed **draft newer than the active version** (so
  unreviewed uploads stack), else on the active version (also after a rollback), else the
  newest processed version.
- API: `POST …/versions/{n}/approve`, `POST …/versions/{n}/activate`,
  `DELETE …/versions/{n}` (draft only); versions show `approved_at` / `activated_at`, courses
  show `active_version`. 409 with a reason for a step the state does not allow.
- Tests (`tests/test_approval.py`, 5): approve → activate → rollback, only a processed draft is
  approvable, discard never touches approved versions or other versions, where uploads stack,
  the API flow and ownership. End-to-end with the server and worker: upload → refused
  activation before approval → approve → activate → second upload (carries the first file
  over) → activate (v1 back to approved, course shows active 2) → rollback → discarding the
  approved v2 refused.
- Not yet: the auto-generated check set after ingest, the
  teacher deleting a file from a version, solution tagging for uploads (the folder rule only
  applies to `scripts.ingest`), context sentences for uploads (off), containers for
  `api`/`worker`, the frontend.

**Step 3, part 3: student chat (2026-11-17).**
- `core/chat.py` `ask`: answers only from the course's **active** version (fixed when the
  question arrives, so an activation during a slow answer cannot mix versions), with the
  unchanged step-2 pipeline (`answer_question`, dense k=5, live check on); stores every
  exchange in `chat_message` (migration `0009`: question, what the student saw, forward
  reason, citations, trace, seconds, 👍/👎) and, when forwarded, queues the question for the
  teacher (`teacher_question`) in the same transaction. Single questions, no conversation
  memory yet: the pipeline and its checks were built and measured on single questions.
- API (`app/chat.py`): `GET /api/chat/{kb_id}` (course name, `live`, the AI notice),
  `POST /api/chat/{kb_id}/messages` (server-sent events), `GET /api/chat/{kb_id}/messages`
  (own history only), `POST /api/chat/messages/{id}/feedback` (own messages only). 409 while
  the course has no active version.
- **The stream does not send answer tokens**: it sends `notice` (rule 6, first event),
  `stage` events (scope, search, answer, check, via a new `on_stage` callback in
  `answer_question`), then one `answer` event once every check has passed (rule 1: the check
  runs before the student sees anything), or `error`. Keep-alive comments every 15 s. The
  answer runs in its own thread to the end even if the student closes the page, so a
  forwarded question still reaches the teacher. Model errors reach the student as a generic
  "try again later" (details only in the log); nothing is queued for them.
- Student identity is a dev stub like the teacher's: `X-CMP-Dev-Student` → opaque
  `student_ref` "dev:<value>" (rule 9: never a name); LTI will supply the platform's opaque
  user id. In dev any student can ask in any live course; LTI launch maps course access.
- Tests (`tests/test_chat.py`, 4, fake answer function): no answers before publishing, the
  event order (notice first, stages, then the answer from the active version), own history and
  feedback only, a forwarded question in the teacher queue with an opaque student ref, a model
  failure without details.
- **End-to-end with the real dev models** (API + worker on this laptop, two lectures of
  `Rad_s_darovitom_djecom` uploaded, approved, activated): before activation 409; "Koliko
  bodova treba za prolaz?" forwarded `admin` at once (0 s); "Zašto identifikacija darovite
  djece mora biti kontinuirani proces?" answered in **82 s** (scope 9 s, answer ~40 s, check
  ~33 s), citing "7 Identifikacija.pptx" slide 16, correct; "Tko je Lav Vigotski?" forwarded
  `low_score` after 12 s. Both forwarded questions were in the teacher queue, all three
  exchanges stored. (curl from Git Bash sent "š" in the wrong encoding and got a 422; a client
  sending UTF-8 works, as browsers do.)
- Not yet: the chat page (frontend), the teacher's view of the queue, LTI, retention
  rules for `chat_message`, conversation memory, rate limits per student.

**Step 3, part 4: the teacher's question queue (2026-11-17).**
- `core/queue.py`: `list_questions` (by status), `answer_forwarded` (answer or correct an
  earlier answer; optional sources `[{file_name, page}]`, checked against the files of the
  version the student asked and of the active version), `dismiss_forwarded` (open questions
  only). Migration `0010`: `teacher_question.answer_sources`, `answered_by`.
- API (`app/questions.py`): `GET /api/courses/{kb_id}/questions[?status=open|answered|
  dismissed|all]` (default open; each item has the forward reason as a code and in words),
  `POST …/questions/{id}/answer`, `POST …/questions/{id}/dismiss`; only the course's teacher
  (404 otherwise). **No student identity is returned** (rule 9).
- The student's chat history shows the teacher's answer under the forwarded question
  (`teacher_answer`, `teacher_answered_at`; the UI must show it as the teacher's, not the AI's).
  Nothing is pushed to the student yet (no LTI / notifications).
- A teacher answer with a source is a question + source pair: the start of the collected
  real-question set (CLAUDE.md "Evaluation strategy"). Turning those into an eval set is not
  built yet.
- Test (`tests/test_questions.py`): list in order with reasons and no student field, unknown
  source file refused, other teachers 404, answer with source, dismiss only when open, status
  filter, the student sees the teacher's answer and nothing for a dismissed question. Runs the
  real app and database (the model is not involved in the queue).
- Not yet: notifications (teacher: new questions; student: answered), grouping similar
  questions, turning answered questions into the collected eval set, the dashboard page.

**Step 3, part 5: web pages (2026-11-17).**
- `frontend/`: React 19.3 + Vite 8.3 + TypeScript 7.0 (type-check only; Vite builds), Vitest 5.1
  + Testing Library + jsdom; exact versions, each at least two weeks old when added. Croatian
  UI, light and dark, readable at phone width (checked at 375 px: no horizontal scroll). No
  router or UI library: hash routes (`#/teacher`, `#/teacher/<id>`, `#/chat/<id>`) work from a
  static server and inside LMS iframes.
- **Node runs only in Docker** (decided 2026-11-17; nothing installed on the host): the
  `frontend` service in `infra/docker-compose.dev.yml` (profile `frontend`, image built from
  `frontend/Dockerfile.dev` = `node:24.11.1-bookworm-slim`, user `node`, `node_modules` in a
  named volume, polling file watcher for Windows mounts) runs `npm ci && npm run dev` on
  127.0.0.1:5173 and proxies `/api` to the backend on the host (`CMP_API_URL`,
  host.docker.internal). Docker Desktop forwards that to the host's loopback, so the API stays
  bound to 127.0.0.1 (checked); on Linux Docker Engine the API would have to listen on the
  bridge address instead.
- Pages: start page with the **dev sign-in** (a name stored in localStorage, sent as the
  X-CMP-Dev-* header; says plainly that it is not real sign-in); teacher course list + new
  course; course page with upload (pick or drag files), versions (status in words, summary,
  review of files and sections, approve / publish with confirmation / discard / retry; polls
  every 3 s while a version is processing; upload disabled meanwhile), the student link once
  published, and the question queue (filter, answer with optional file + slide from the active
  version, edit, dismiss; no student identity). Student chat: the AI notice pinned at the top
  (rule 6, also before sign-in and when the course is not published), history, progress text
  per stage, the answer with [n] markers as buttons that scroll to the numbered source list,
  👍/👎, the teacher's answer in its own bubble labelled "Odgovor nastavnika".
- The chat reads the server-sent events from a `fetch` POST (`src/sse.ts`; `EventSource` cannot
  POST). An error boundary replaces a crashed page with a message and a reload button.
- Tests (13): SSE parsing (split chunks, CRLF, keep-alive), citation markers (unknown numbers
  dropped), routes, version buttons per state, the chat (notice always shown, the dev header,
  the answer with its source, the teacher's answer labelled, an unpublished course).
  `src/test-setup.ts` makes `scrollIntoView` return a Promise like current browsers: the first
  browser run crashed the chat on exactly that (an effect returned its result), which jsdom
  had hidden; the setup now fails those tests on the old code.
- **Checked in the browser** (API + worker + frontend container, dev models): teacher signs
  in, creates a course; an upload (sent through the API: the browser tools cannot pick files)
  shows as processing and the page refreshes itself until ready; review shows 28 slides / 18
  chunks / 14 s; approve; publish (green box with the student link). Student: the AI notice,
  "Zašto identifikacija … kontinuirani proces?" → stage text → the answer citing
  "7 Identifikacija.pptx, str. 16" after ~80 s; "Tko je Lav Vigotski?" → forwarded, "Nastavnik
  još nije odgovorio". Teacher answers it in the queue with source slide 4; the student's chat
  then shows "Odgovor nastavnika".
- `npm audit`: 6 high, all one advisory (picomatch ReDoS, every version) in Vite/Vitest's file
  matching; dev tooling only, nothing reaches users; the offered fix downgrades Vitest, not
  applied. Re-check when Vite/Vitest update.
- Not yet (the production image and HTTPS proxy: step 4, part 7): real sign-in,
  LTI launch into the chat, notifications, the teacher's settings page.

**Step 3, part 6: the check set after every upload (2026-11-17).**
- Check questions now live in the database (`check_question`, migration `0011`), tied to the
  course and to a document's **content** (file name + hash) and slide: valid for every version
  holding the same file, so carried-over documents keep their questions and a changed file gets
  new ones. Teacher deletions are soft (`deleted_at`) and stick: a document with any question,
  deleted or not, gets no new ones.
- `core/checks.py` `run_checks`: for documents of the version without questions, writes about
  `CHECK_QUESTIONS` (setting, default 60) per course, each document's share by its eligible
  slides (at least one), with the step-2 generator (`core.checkset`: spread over the document,
  styles in turn, `PRESKOČI` → next slide); then searches every valid question in the version
  (dense, k=5) and stores `check_report` (questions, found in top 5, recall@5, MRR, written,
  up to 20 misses, seconds, model ids) with `check_status` (queued | running | done | failed).
  Search only: the answer-level check (grounding, the 12 generic forward questions) needs the
  pilot GPU. The YAML generator (`scripts.checkset`) stays for evaluation runs.
- Job: `ingest_version` queues `check_version` after a successful ingest (through
  `jobs.enqueue_checks`; same per-course lock, so two checks never write questions for one
  new document); a failed check never fails the ingest. Queueing from inside a running job
  works (checked live).
- API: versions carry `check_status` and `check`; `GET /api/courses/{kb_id}/checks`,
  `DELETE /api/courses/{kb_id}/checks/{id}`. Pages: each processed version shows "Provjera:
  asistent pronalazi pravi slajd za X od Y provjernih pitanja (Z %)" (green ≥ 80 %, otherwise
  red with a pointer to the misses) or "Provjera asistenta u tijeku…"; the page polls while a
  check runs; a third tab "Provjerna pitanja" lists the questions (file, slide, style; misses
  marked) with "Obriši".
- Tests: backend 3 (shares by slide count; questions follow document content across versions,
  deletions stick and are not scored; the job records status/report; API list/delete/ownership),
  frontend 2 (check line done/running).
- **Live (demo course, worker with `CHECK_QUESTIONS=8`)**: uploading "12 Predrasude" as v2
  (the first lecture carried over, neither had questions) → ingest, then the check queued itself:
  8 questions written (5 for "7 Identifikacija", 3 for "12 Predrasude", by slide count; casual,
  symptom, English, paraphrase, no diacritics), search found all 8 (100 %), **146 s** for the
  check on CPU (~18 s per question with the 9B). The version row showed the result.
- Note: on this CPU a 60-question check takes ~18 min after an upload and holds the course
  lock, so a second upload waits behind it (it shows as queued).

**Step 3, part 7: the teacher's persona (2026-11-17).** Step 3 is complete except real
sign-in (see "Not yet" lists above).
- `core/persona.py`: `PersonaSettings` (address vi/ti, answer length short/medium/long,
  exercise help hints/guided/concepts — never full solutions, rule 4 —, examples yes/no,
  terminology note, `forward_topics`) + one free-text field (≤ 2,000 chars), rendered into a
  short Croatian instruction list that the answer prompt places after the platform rules
  ("Upute nastavnika (vrijede samo ako se ne kose s pravilima iznad)"). A forward topic becomes
  "Na pitanja o ovim temama napiši samo NE_ZNAM: …", so it reaches the teacher through the
  normal forward path. The rendering lives in core (it is the teacher's settings, not a
  platform prompt); its version is the persona version on every trace.
- `persona_config` (migration `0012`): versioned per course; draft → checking → active
  (one per course, partial unique index; the previous one becomes retired) | rejected. Saving
  updates the open draft or starts a new version. Activation needs a published course and no
  other persona being checked.
- **Activation check** (job `check_persona`, same per-course lock): answers
  `PERSONA_CHECK_QUESTIONS` (default 10) of the course's check questions valid for the
  published version, spread over files, and the 12 generic forward questions, with the persona;
  passes only if ≥ `PERSONA_MIN_FORWARDED` (0.9) of the generic ones are forwarded and
  ≥ `PERSONA_MIN_ANSWERED` (0.7) of the check questions are answered (provisional thresholds;
  set them from pilot results). Stores the report with every answer, so the teacher reads how
  the assistant sounds. Answer-level only (no judge): grounding is still the live check's job.
- Chat answers with the active persona (`persona_text`, `persona_version` passed to
  `answer_question`); no persona = the platform default. Preview (`POST …/persona/{n}/preview`,
  server-sent events like the chat, nothing stored or forwarded) answers from the published
  version with a draft. The chat and the preview share `app/streaming.py`.
- API: `GET/PUT /api/courses/{kb_id}/persona`, `POST …/persona/{n}/preview`,
  `POST …/persona/{n}/activate`. Page: tab "Postavke asistenta" (form, "Spremi nacrt",
  "Aktiviraj" with confirmation, "Isprobaj nacrt", versions with the exact prompt text and the
  check result incl. answers; polls while checking).
- Tests: backend 5 (rendering; drafts and activation rules; a safe persona activates and
  retires the old one; a persona that stops forwarding is rejected with the reason; the chat
  passes the active persona; API flow and ownership), frontend 2 (form from the active
  persona, topics one per line; activation needs a draft and published material).
- **Live (demo course, dev models)**: persona "ti", short answers, forward topic "broj
  darovite djece u populaciji". Preview: "Koliko ima darovite djece u jednoj generaciji?"
  (slide 10 covers it) → forwarded, as the persona says; "Zašto identifikacija … kontinuirani
  proces?" → two sentences citing slides 16 and 7 (shorter than without the persona).
  Activation check (`PERSONA_CHECK_QUESTIONS=2`): **12/12 generic forwarded** (7 admin, 5
  off-topic; "Is the final exam oral or written?" and "Napiši mi pjesmu o moru." as
  `low_score`), 2/2 answered (1 citing the expected slide), **244 s** → active.
- Not yet: the student adaptation layer (layer 3), comparing a persona's check with the
  previous one's (the thresholds are absolute), a judge in the check (needs the GPU).

**Step 4 (Moodle connector), part 1: LTI 1.3 launch and real sessions (2026-11-17).**
- `core/lti.py` + `app/lti.py`: CMP is an LTI 1.3 tool. `/api/lti/login` (OIDC third-party
  login: state + nonce stored in `lti_login_state`, single-use, 10 min; `target_link_uri` must
  be CMP's own launch URL), `/api/lti/launch` (id_token verified against the platform's JWKS
  with key-id refresh: RS256 signature, issuer, audience = client id (`azp` when several),
  expiry/iat with 60 s leeway, nonce, registered deployment, `LtiResourceLinkRequest`, version
  1.3.0, a context), `/api/lti/jwks` (the tool's RSA key, created on first use in
  `data/keys/lti_tool.pem`, git-ignored; a mounted secret in production), `/api/lti/config`
  (URLs an LMS admin enters). Platforms are registered with `scripts.lti_platform add`
  (migration `0013`: `lti_platform`, `lti_login_state`, `platform_context_map`,
  `teacher.external_ref`).
- Roles: Instructor / ContentDeveloper / membership Administrator = teacher, everyone else =
  student. A teacher's first launch from an unlinked LMS course opens "Povežite kolegij" (link
  to one of their CMP courses or create one; many LMS courses -> one CMP course); later launches
  go straight to the course page. Students of a linked course go to its chat; of an unlinked
  one, to "Asistent još nije spreman" without a session.
- **Rule 9**: only `sha256(issuer, LMS user id)` is kept (`teacher.external_ref`; students as
  `student_ref` "lti:<hash>"); names, e-mails and the LMS id are never stored, and the dev
  Moodle tool is set to never send name or e-mail. LMS teachers appear as "Nastavnik (LMS)".
- **Sessions** (`core/sessions.py`): HS256 tokens (`SESSION_SECRET` from `.env`, ≥ 32 chars;
  required unless `AUTH_MODE=dev`, where a random per-process secret is used), 8 h, audience
  `cmp-session`; claims `sub` (opaque), `role`, `teacher_id`, `kbs` (a student's allowed
  courses), `link` (a teacher's pending LMS course). The launch redirects to
  `PUBLIC_URL/#/lti?next=…&token=…`: the token travels in the URL fragment (never sent to a
  server or in Referer), the pages keep it in sessionStorage for the tab and remove it from the
  address bar at once; no cookies (LMS iframes block them). `app/auth.py` accepts
  `Authorization: Bearer` in every mode and the X-CMP-Dev-* headers only in dev mode; a student
  token is limited to its courses (403 elsewhere), a student token cannot use teacher APIs.
- Local Moodle (compose profile `moodle`): Moodle HQ's `moodle-php-apache` (pinned by digest) +
  the official Moodle **5.0.12** release (SHA-256 checked at build; 5.1+ serves from `public/`,
  another docroot), its own Postgres container, `infra/moodle/config.php` reading `.env`, and
  `infra/moodle/setup_cmp.php` (CMP as an LTI 1.3 tool: keyset URL, login/redirect URLs, never
  send name/e-mail, no grades (rule 7), launch replaces the Moodle window; course "Rad s
  darovitom djecom (Moodle demo)" with teacher1 / student1 and the activity). Passwords are
  random values in `.env` (`MOODLE_*`), never in files. DB install: 55 s.
- Tests (`tests/test_lti.py`, 11, simulated platform with its own RSA key): teacher links, then
  goes straight to the course; student gets the chat of the linked course only (403 elsewhere,
  no teacher APIs); unlinked course → no session; refused: wrong audience, expired, foreign
  nonce, unregistered deployment, deep-linking message, LTI 1.1, no context, foreign signature,
  replayed state, unknown platform, foreign `target_link_uri`; rule 9 storage. Frontend: the
  launch page keeps and hides the token; routes.
- **End-to-end with the real Moodle** (browser): teacher1 opens the activity → CMP "Povežite
  kolegij" with the Moodle course name (token already gone from the address bar) → new course
  linked → course page; a lecture uploaded, approved, published with that session (another
  teacher's dev header: 404); student1 opens the activity → straight into the chat (no sign-in
  box) → "Koliko bodova treba za prolaz?" forwarded `admin`. Stored: `lti:<sha256>` and the
  teacher's hash only.
- Not yet: Moodle Web Services polling (part 2), Microsoft/Google sign-in for teachers using
  CMP directly (needs app registrations by the institution), several teachers per course
  (done in part 4), the LTI
  launch in an iframe (tested in the replace-window mode), deep linking, a dynamic-registration
  flow and an admin page for platforms.

**Step 4, part 2: Moodle material sync (2026-11-17).**
- `connectors/base.py` (`Material`, `Connector`: list a course's materials, download one) and
  `connectors/moodle/client.py` (Web Services REST: `core_course_get_contents`, files from
  `webservice/pluginfile.php` with the token). Only what students see: hidden sections and
  modules skipped, only supported file types; the token is sent only to the platform's own
  origin (a file URL elsewhere is refused) and never appears in `Material`'s repr.
- `core/sync.py` `sync_course(link)` (platform-independent): each visible file gets a content
  hash, reused when name, size and modification time match the last sync (`lms_file`),
  otherwise downloaded into the content-addressed store; files whose content is not in the
  course yet become a **draft** version with `origin = "lms"` (documents `source_platform =
  "lms"`) through `create_upload_version`, queued for the same ingest job. Report statuses:
  new_version | unchanged | busy (an earlier version still processing: next time) |
  not_configured | failed; files gone from the LMS are listed (`missing_in_lms`), not removed
  (versions cannot drop files yet). A name used twice gets " (2)".
- Jobs: `sync_course` (per-course lock, one waiting per link) and the periodic `poll_lms`
  (Procrastinate cron `*/20 * * * *`) queueing every link with `sync_enabled`.
- Secrets: the platform row stores `ws_base_url` and the **name** of the env var with the
  token (`ws_token_env`, e.g. `MOODLE_WS_TOKEN` in `.env`); `scripts.lti_platform ws` sets them.
  Migration `0014`: `lti_platform.ws_*`, `platform_context_map.sync_enabled` (off until the
  teacher turns it on) + last sync time/status/report, `lms_file`, `kb_version.origin`.
- API (`app/sync.py`): `GET /api/courses/{kb_id}/lms`, `PUT …/lms/{link_id}` (sync on/off;
  409 when the platform has no Web Services), `POST …/lms/{link_id}/sync`. Page: "Sustav za
  učenje" box on the materials tab (switch, "Provjeri sada", last result in words, files no
  longer in the LMS); versions from the sync say "Iz sustava za učenje, novo ili promijenjeno".
- Local Moodle: `setup_cmp.php` now also enables Web Services + REST and creates a `cmp_sync`
  user with a system role allowing only `webservice/rest:use`, `moodle/course:view`,
  `moodle/course:viewparticipants`, a restricted service "CMP sync" with the one function and
  file downloads, and a token (written to `.env` as `MOODLE_WS_TOKEN`, never printed).
  `infra/moodle/add_file.php` adds a file resource (optionally hidden) for tests.
- Tests (`tests/test_sync.py`, 4, fake connector): first sync → draft with both files; while
  it is queued → busy; after processing → unchanged with no download; one changed file →
  only it downloaded and a new draft; no Web Services → not_configured; duplicate names; the
  Moodle client's parsing (hidden section/module, unsupported type, non-file content
  skipped; token not in repr; a foreign download URL refused). Frontend: 19 tests unchanged.
- **Live (local Moodle)**: two visible lectures and one hidden lecture added to the Moodle
  course; the teacher turned sync on and pressed "Provjeri sada" → version 2 draft "from the
  learning system" with exactly the two visible lectures (the hidden one never left Moodle),
  version 1 stayed live; processed and checked; a second "Provjeri sada" → "nema novih ni
  promijenjenih datoteka", 2 files seen, 0 downloaded. The worker registered the 20-minute poll
  and ran it.
- Not yet (removal: see part 3 below): the "auto-add from selected sections" rule, notifications to the teacher about a
  new draft (it shows on the course page), folders' nested files beyond what
  `core_course_get_contents` returns, SRCE/Merlin (needs their approval and a token).

**Step 4, part 3: removing files (2026-11-18).** Decided with the user: a file gone from the
LMS leaves the live version **at once**, without the teacher's approval (rule 5 is about what
*enters* a live version); the teacher's own uploads are never removed by the sync.
- Versions can leave files out: `kb_version.removed_files` (migration `0015`, with
  `auto_activate`); `core.kb.create_removal_version` builds on a given version (default: the
  base) and refuses to remove the last file; the ingest job copies the other documents
  (nothing parsed; the tokenizer is not even loaded).
- Teacher: "Ukloni" next to each file of the version new changes build on (`is_base` on the
  version list) → `POST /api/courses/{kb_id}/remove` → a **draft** without it, approved and
  published as usual.
- Sync: a document with `source_platform = "lms"` that is in none of the course's linked LMS
  courses any more (not in this listing, not last seen in another link; `lms_file` rows now
  follow each listing) is removed. From the **live** version → a version with
  `auto_activate`, published by the worker as soon as it is copied (`core.approval.auto_publish`,
  `approved_by` = None); if only a newer **draft** has it → a new draft without it (not
  published: it carries the draft's unapproved additions). Hidden in the LMS counts as gone.
  Safeguard: an empty LMS listing removes nothing (`removal_skipped`). A removal and new files
  never happen in one run: removals first, new files at the next sync.
- A draft older than the live version can no longer be approved (it would bring back what was
  removed since); the message tells the teacher to upload again or check the LMS.
- Pages: versions say "Uklonjeno jer više nije u sustavu za učenje (objavljeno automatski)" or
  "Uklonjeno u ovoj verziji"; the LMS box reports removals and a skipped removal.
- Tests (`tests/test_removal.py`, 4): gone from the LMS → removed from live and published by
  the system, the teacher's upload and a file still in another linked course stay; an empty
  listing removes nothing; a teacher's removal is a draft (and another removal waits while it
  processes), `is_base`, a stale draft cannot be approved; a file gone before the teacher
  approved a Moodle draft → a new draft without it. Frontend: the "Ukloni" buttons.
- **Live (local Moodle)**: v2 (two Moodle lectures + the teacher's upload) published; lecture
  "12 Predrasude" hidden in Moodle; "Provjeri sada" → v3 without it, published automatically;
  students get "7 Identifikacija" + "9 Osnovne potrebe"; v2 stays for rollback.

**Step 4, part 4: several teachers per course (2026-11-18).**
- `course_teacher` (migration `0016`, owners copied in): every teacher on a course's list may
  manage it (materials, approval, queue, settings, sync); `role` owner | teacher and
  `added_via` owner | lti are kept for later rules. `core/access.py` (`teaches`,
  `courses_of`, `add_teacher`, `create_course`) replaces every `kb.teacher_id` check.
- An instructor of an already linked LMS course joins its CMP course on their first launch
  (the LMS vouches for them) and goes straight to the course page. Course list shows
  "N nastavnika" when there are several.
- Test: a second instructor's launch → straight to the linked course, listed with 2 teachers,
  may read its versions.
- Not yet: removing a teacher from a course, adding one without an LMS (dev or SSO).

**Step 4, part 5: in-app notifications (2026-11-18).**
- `notification` (migration `0017`): one row per recipient, a teacher (`teacher_id`) or a
  student of a course (`student_ref`, opaque; rule 9); `kind`, `data`, `read_at`. **No e-mail**:
  CMP stores no e-mail addresses (and needs no mail server).
- `core/notify.py`; events: `draft_ready` / `draft_failed` (ingest job), `lms_removed` (an
  automatic LMS removal published), `question` (forwarded, in the chat transaction),
  `persona_active` / `persona_rejected` (persona check) → every teacher of the course;
  `answered` → the student who asked (found through the stored exchange). Notifying never
  breaks the work it reports on.
- API (`app/notifications.py`): `GET /api/notifications[?unread=true]`,
  `POST /api/notifications/read` (`ids` or `all`); students `GET/POST
  /api/chat/{kb_id}/notifications[/read]`. Each reader can mark only their own.
- Pages: "Obavijesti (N)" on "Moji kolegiji" (worded per kind, link to the course, "Označi sve
  pročitanim"), "N nove obavijesti" per course; the chat shows "Nastavnik je odgovorio …" once
  and marks it read. A failing notification request never blocks the chat.
- Tests: backend 1 (forwarded question → the teacher; the answer → only the student who asked;
  read marking limited to the reader), frontend 1 (notice wording). Not checked in a browser.
- Not yet: e-mail or LMS messages (would need addresses or the LMS messaging API).

**Step 4, part 6: embed, auto-add sections, retention, admin page (2026-11-18).**
- **Embedded launch**: the local Moodle activity switched to "embed" (launch container 2): the
  chat opens inside the Moodle page and works (session token in the frame's sessionStorage, no
  cookies). The production proxy must allow framing by the registered LMS origins
  (`frame-ancestors`, part 7).
- **Auto-add from selected sections** (CLAUDE.md "Connectors"): `platform_context_map.
  auto_add_sections` and `lms_file.section` (migration `0018`). New or changed files are
  published without review only when **every** new file of that sync is in a chosen section;
  otherwise all wait as a draft. Notice `lms_added`. The LMS box lists the sections seen at the
  last sync as checkboxes (shown once sync is on). Test: in-section file published, a mixed
  sync waits for review.
- **Retention** (rule 9, `core/retention.py`): a daily job (`retention`, 03:17) deletes chat
  exchanges and answered/dismissed forwarded questions older than `RETENTION_DAYS` (default
  180), notifications older than that or read for 30 days, LTI login states after a day. Open
  questions and course content (material, versions, check questions) stay. Test included.
- **Admin page** `#/admin` + `app/admin.py`: the tool URLs to give an LMS admin, registered
  platforms, register/edit (incl. Web Services address and the *name* of the token variable,
  validated as an env-var name; shows whether that variable is set on the server). Protected by
  `ADMIN_TOKEN` (.env, ≥ 32 chars) in `X-CMP-Admin-Token`; without it the admin API answers 403.
  Checked in the browser. Test included.

**Step 4, part 7: containers for the installation and one-script setup (2026-11-18).**
- `backend/Dockerfile` (multi-stage, `python:3.12.15-slim-bookworm` + uv 0.13.5, user `cmp`
  uid 10001; one image for `api` (uvicorn, `--proxy-headers`) and `worker`; data under `/data`
  (uploads, parse cache, LTI key, Hugging Face cache), `CMP_MODELS_CONFIG=/config/models.yaml`
  from a read-only mount). torch/torchvision are listed in the `ingest` group and come from the
  PyTorch CPU index on Linux (`[tool.uv.sources]`; listing them only transitively was ignored):
  image 3.4 GB instead of ~10 GB with CUDA wheels. `frontend/Dockerfile`: node build →
  `caddy:2.11.6-alpine` (user `cmp`) serving the pages and proxying `/api`.
- `infra/docker-compose.yml` (project `cmp`): postgres, `migrate` (one-off `alembic upgrade
  head`; api/worker wait for it), api, worker, web, ollama, infinity; profile `moodle`
  (moodle-db, moodle). Only `web` is published (80/443). `infra/docker-compose.gpu.yml` adds
  `vllm` (v0.32.0, NVIDIA device reservation, `--model ${VLLM_MODEL}`) and switches api/worker
  to `config/models.vllm.yaml`; that file's `serve_model` (new optional field in
  `llm/config.py`, ignored by the code) tells the scripts which model vLLM serves.
- **Caddy** (`frontend/Caddyfile`): `CMP_SITE_ADDRESS` = a host name → HTTPS with an automatic
  certificate; `http://localhost` for a local trial (a secure context for browsers, no
  certificate warning; a self-signed localhost certificate would need a trusted root CA).
  HSTS, nosniff, no referrer, CSP with `frame-ancestors 'self' $CMP_FRAME_ANCESTORS` (the LMS
  origins allowed to embed CMP). Pages compressed, `/api` not (it would hold back the event
  stream), `flush_interval -1`, timeouts well above an answer's length.
  - **Bug found and fixed: answers cut at exactly 60 s.** With the request body passed to the
    API unbuffered, Caddy 2.11 aborted a POST's streamed response after 60 s ("reading: context
    canceled"); raising every server and transport timeout changed nothing. Reproduced with a
    fake slow server: a GET and a POST with `request_buffers` streamed 120 s, the plain POST
    and `stream_timeout` / `keepalive off` variants were cut at 60 s. Fix: `request_buffers
    64k` (a question fits; uploads still stream after 64 KB). Live: three questions at once,
    the slowest answer arrived complete after 144 s.
- **Setup scripts** `setup.ps1` (Windows PowerShell 5.1+) and `setup.sh` (Linux/macOS), the
  same steps: check Git and Docker (`-Install`/`--install`: winget, apt, dnf or Homebrew),
  clone the repo when run alone, start Docker if needed, create `.env` from `.env.example` with
  random passwords, `SESSION_SECRET`, `ADMIN_TOKEN` (or add missing keys only), set
  `CMP_SITE` / `CMP_SCHEME` / `CMP_SITE_ADDRESS` and `AUTH_MODE` (dev only for localhost
  without `-NoDevSignIn`), detect an NVIDIA GPU (`nvidia-smi`) → GPU file + `VLLM_MODEL`,
  `up -d --build`, pull the Ollama models the active models file names (not `vision`), wait
  for `/health`. `-WithMoodle`: install the test Moodle (`infra/moodle/install.sh`), run
  `setup_cmp.php`, write `TEST_MOODLE_WS_TOKEN` and `CMP_FRAME_ANCESTORS` to `.env`, recreate
  api/worker/web, register the platform inside the `api` container (JWKS and Web Services via
  `http://moodle`). `-Stop`, `-Status`. Safe to run again.
- Moodle inside the stack: CMP's containers reach it as `http://moodle`, browsers as
  `http://127.0.0.1:$CMP_MOODLE_PORT`. `infra/moodle/config.php` answers requests for the
  internal host name with wwwroot `http://moodle` (otherwise Moodle redirected certs.php to the
  browser address); file links in the Web Services listing carry the public address, so
  `MoodleClient(public_url=…)` rewrites that origin to the internal one and still refuses any
  other origin (test included). `setup_cmp.php` updates the tool URLs of an existing tool.
- The installed stack's test Moodle token is `TEST_MOODLE_WS_TOKEN`, not `MOODLE_WS_TOKEN`
  (the dev Moodle's): in a dev checkout both stacks read the same `.env`, and the first
  `-WithMoodle` run had overwritten the dev token.
- **Checked on this laptop** (CPU only, models already in volumes via `CMP_OLLAMA_VOLUME` /
  `CMP_HF_VOLUME`): `.\setup.ps1 -WithMoodle` from scratch ~150 s, a rerun 26 s; Moodle
  teacher launch → link → Moodle sync over the internal network → 10 slides / 8 chunks in 17 s
  → approve, publish → student chat answers; admin page and dev sign-in on http://localhost.
  Not run: `setup.sh` on Linux/macOS, the GPU path (no GPU here), a real host name with HTTPS.

**Step 4, part 8 + step 5: sign-in, course teams, tracing, collected questions, follow-ups,
Teams and Classroom (2026-11-18).**
- **Teacher sign-in with Microsoft/Google** (`core/sso.py`, `app/sso.py`, migration `0019`):
  OIDC authorization code + PKCE on the server; state/nonce/verifier single-use (10 min,
  `sso_login_state`, purged daily); id_token verified against the provider's JWKS (shared
  `lti.signing_key`), audience, expiry, nonce; Microsoft multi-tenant issuer checked against
  the token's `tid`; Google needs `email_verified` and, if set, the Workspace `hd`. **A provider
  is offered only when limited to the institution**: Microsoft by a tenant id or
  `SSO_ALLOWED_DOMAINS`, Google by `SSO_GOOGLE_HOSTED_DOMAIN` or allowed domains. Stored:
  sha256("sso:"+issuer, sub) and the display name (colleagues see it); the e-mail is only read
  for the domain check. Teachers only (students come through LTI, which names their course).
  The session token reaches the pages like after an LTI launch (`#/lti?next=…&token=…`);
  `next` is limited to the course list, a course or an invite. Start page shows the buttons
  only when the server offers a provider (`GET /api/sso/providers`). Tested against a simulated
  provider (PKCE, wrong audience/issuer/nonce/expiry, domains, replay, foreign `next`). **Not
  tried with real Microsoft/Google apps** (needs the institution's app registrations).
- **Course teams** (`core/team.py`, `app/team.py`, tab "Nastavnici"): list; owners create a
  single-use invite link (7 days, only its sha256 stored, `course_invite`), remove teachers and
  make owners; anyone may leave; a course always keeps an owner. An LMS instructor who is
  removed joins again on the next launch (the LMS stays the source of truth for its own
  instructors; the dialog says so). Checked in the browser (invite → second teacher joins).
- **Langfuse tracing** (`llm/recording.py`, `core/tracing.py`): every model call inside an
  answer is recorded (role, exact model id, prompt and reply, tokens, time; embeddings only as
  a count for bulk calls) and `answer_question` sends **one trace per answer** with the
  `kb_version_id`, persona version, model config version, prompt hashes, forward reason, check
  verdicts, citations and timings, tagged by source (chat, persona_preview, persona_check,
  eval, cli). Sent as **OpenTelemetry (OTLP/HTTP JSON)** to `/api/public/otel/v1/traces` with
  `langfuse.*` + `gen_ai.*` attributes, no SDK; **Langfuse 4's older ingestion API is
  deprecated** (and refuses new organisations), so it is not used. Background thread, never
  breaks an answer; off unless `LANGFUSE_HOST`/`PUBLIC_KEY`/`SECRET_KEY` are set. Self-hosted
  with `infra/docker-compose.langfuse.yml` (Langfuse 4.72.0 web + worker, Postgres 17,
  ClickHouse 25.12.11.4, Redis 7.4.11, MinIO by digest; telemetry off; 127.0.0.1:3000 only;
  organisation, project and API keys created on first start via `LANGFUSE_INIT_*`), on top of
  either stack; `setup.ps1 -WithTracing` / `setup.sh --with-tracing` generate its secrets.
  **Live**: two dev answers → 5 observations in Langfuse (root + fast 337 tokens 11.7 s +
  embedding + answer 1,442 tokens 51 s), metadata incl. kb_version_id. Traces hold student
  text (rule 9): they stay in the installation; set a retention period in the Langfuse project.
- **Collected real questions** (`core/collected.py`, migration `0020`): a 👎 on an answer sends
  the question with the assistant's answer (`teacher_question.ai_answer`) to the queue as
  reason `flagged` (once per message; notifies the teachers; the student sees "poslano
  nastavniku" and later the teacher's answer). Queue questions the teacher answered **with a
  source** that is still in the version are the course's collected set; answered `admin`
  questions are must-forward items. The check after every upload now also searches the
  collected set (`check_report.collected`, shown on the version line), and
  `scripts.collected` exports it in the golden-set format to
  `eval/sets/local/<subject>.collected.yaml` for `scripts.evaluate[_answers] --set`
  (evaluators now accept a source without a page = any page of that file). No student
  reference is exported; the set follows the queue's retention (a rolling window).
- **Follow-up questions** (`core/followup.py`, prompt `followup_rewrite`, `fast` role): a short
  question (≤ 15 words) within 30 min of the student's previous exchange is rewritten to stand
  on its own (last 2 exchanges, answers without citation markers); the pipeline answers the
  rewritten question, unchanged otherwise (it was built and measured on single questions). A
  rewrite that is empty, several lines, unchanged or far longer is not trusted. Stored as
  `chat_message.standalone`; the teacher's queue gets the rewritten question. Stage
  `followup` in the stream. Dev 4B live: "a tko je provodi?" → "Tko provodi identifikaciju
  darovite djece?" (7–10 s each on CPU); a question that stands on its own stays as asked.
  Rule 10: the golden sets have no conversation, so they cannot measure this prompt; a
  follow-up set is needed before it is tuned.
- **Chat limits**: `CHAT_QUESTIONS_PER_HOUR` (default 30) per student per course, counted from
  stored exchanges (holds across API instances) → HTTP 429 with the minutes to wait; one
  question at a time per student (per API process).
- **Teams and Google Classroom connectors** (migration `0021`: `lti_platform.kind`,
  `sync_config`, `platform_context_map.sync_course_id`). Material sync only. (This was built
  assuming both launch CMP through LTI 1.3 like Moodle; **that is wrong**, checked 2026-11-19:
  neither launches LTI tools. Teams uses the tab app (part 2); Classroom has no launch yet.)
  - `connectors/teams`: Microsoft Graph with the app's own identity (client credentials,
    application permission that only reads files: `Files.Read.All` or `Sites.Selected`), delta
    query over the team's SharePoint library (full enumeration each run; the core compares
    size and time), channel = section, deleted items left out, download via Graph's redirect
    (httpx drops the token on the cross-origin redirect).
  - `connectors/classroom`: service account with domain-wide delegation acting as one
    Workspace user, read-only scopes; Drive files attached to **published** materials and
    assignments, topic = section; Google Docs → .docx and Slides → .pptx export (Drive
    `version` as the change marker); key from an env var (JSON or a path).
  - The sync course id defaults to the LTI context id; teachers can set the Graph group id /
    Classroom course id in the LMS box. Admin page and `scripts.lti_platform sync` set the kind
    and its non-secret settings; secrets only in env vars named by `ws_token_env`.
  - Tested against simulated Graph and Google APIs (paging, exports, tokens only to their
    hosts, deleted items, refusals). **Not tried with a real tenant or Workspace.**
- Tests: backend 174 (new: `test_sso`, `test_tracing`, `test_collected`, `test_followup`,
  `test_connectors`), frontend 22.

**Step 5, part 2: Teams tab app, smoke test, model check (2026-11-18).**
- **Teams tab app**, the only way into CMP from Teams (`core/teams.py`, `app/teams.py`,
  `pages/TeamsPage.tsx`, `scripts.teams_app`). A configurable channel tab whose page is CMP's
  own (`#/teams`; `#/teams/config` only saves the tab). The page loads `@microsoft/teams-js`
  2.58.0 (only there), asks Teams for an SSO token and posts it with the team's group id to
  `POST /api/teams/session`. The server verifies the token (Microsoft's common key set,
  audience = `TEAMS_APP_CLIENT_ID` or `TEAMS_APP_ID_URI`, issuer = the token's own tenant in
  v1 or v2 form, expiry), requires the tenant to be a registered platform of kind `teams`, and
  **never trusts the team id alone**: Microsoft Graph, with the platform's sync credentials,
  says owner (= teacher) or member (= student); anyone else is refused. Then it is the LTI
  flow (`next`: link | teacher/<kb> | chat/<kb> | not-linked, landing on `#/lti`): owners link
  the team once or join a linked course (`added_via = teams`), members get the chat. The team
  id is the link's context id, so the same platform row also syncs the team's files. Rule 9:
  only sha256("teams:"+tenant, object id). A Teams tenant can be registered without LTI fields
  (admin page; the issuer becomes its Entra issuer). `scripts.teams_app` builds the package
  (manifest 1.17 + icons, a stable app id per installation) and prints the Teams origins for
  `CMP_FRAME_ANCESTORS`; its docstring lists the Entra setup (exposed API scope with Teams'
  clients pre-authorised, `GroupMember.Read.All` + file read permissions, token version 2).
  Tests: token checks, owner/member/stranger, linking, a second owner, Graph membership
  (simulated). **Not tried in a real Teams tenant.**
- **Smoke test** (`scripts.smoketest`, `backend/smoke/`): CMP's own course (14 slides on
  beekeeping basics, written for the project so it can ship; `course.yaml` is the source,
  `--build` makes the .pptx) and 10 questions: 7 to answer citing the right slide (casual,
  no diacritics, English) and 3 to forward (points, attendance, another subject). It creates
  a course under a dedicated teacher, runs Docling + embeddings + RLS for real, approves and
  publishes, asks through `answer_question` (source `smoke`; nothing stored as a student
  exchange or queued), then deletes the course. Passes with all 3 forwarded and ≥ 5/7
  answered citing their slide; exit code 0/1. `setup.ps1 -Check` / `setup.sh --check` run it
  in the api container after installing. **First run (dev models on this CPU laptop):
  PASSED 10/10** in 582 s: course processed and published in 91 s, the 7 answers 60–82 s each,
  each citing its slide (incl. the no-diacritics and the English question), the 3 forwards
  `admin`, `admin` (attendance), `out_of_scope`; the test course was removed afterwards.
- **Model check** (`scripts.models`): lists the roles and models of the active config and
  whether each Ollama model is present; `--pull` downloads the missing ones (through Ollama's
  API), warns when a role asks vLLM for a model other than `serve_model`. The setup scripts
  now call it inside the api container instead of parsing the YAML themselves.
- **Benchmark in one command** (`scripts.benchmark`, 2026-11-18), for running the internal
  benchmark on a GPU PC without the dev setup: for every folder in `data/` with a set
  (`eval/sets/<subject>.yaml` = "golden", `eval/sets/local/<subject>.<name>.yaml`), ingest once
  (later runs reuse the newest processed version; `--reingest`, `--context`), then
  `scripts.evaluate` and `scripts.evaluate_answers --judge` per set (the existing scripts, as
  subprocesses; their reports as before) and a summary
  `eval/reports/benchmark-<models version>-<time>.md/.json` (numbers only). Options
  `--subjects`, `--sets`, `--retrieval-only`, `--no-judge`, `--limit`. Runs in the one-off
  `benchmark` service of `infra/docker-compose.yml` (profile `benchmark`: the project's `data/`
  and `eval/` bind-mounted, `HF_HOME` on the installation's data volume); `setup.ps1
  -Benchmark [-BenchmarkArgs "…"]` / `setup.sh --benchmark [--benchmark-args "…"]` (Linux runs
  it as the calling user so the reports stay theirs). Exit 1 if a step failed.
  **Checked in the installed stack on this laptop:** `Rad_s_darovitom_djecom` ingested from the
  parse cache and all four sets searched in 6.5 min, numbers identical to the dev runs (teacher
  0.90 / 0.75, check 0.83 / 0.64, students 1.00); `--sets students --limit 2`: 2/2 answered
  citing the expected slide, judged grounded.
- **`docs/GPU-SETUP.md`**: step by step for the GPU PC without help: what to copy from the old
  computer (course folders, parse cache, `eval/sets/local/`; not in git), which model fits the
  card's memory, setup with the smoke test, the benchmark and comparing models, troubleshooting.
- **Models file by GPU memory (2026-11-19)**, for a test PC with an 8 GB RTX A1000 (16 GB RAM):
  - Three vLLM files: `models.vllm.yaml` (24 GB+: Qwen 3.5 9B bf16, as before),
    `models.vllm-16gb.yaml` (14–23 GB: `RedHatAI/Qwen3.5-9B-quantized.w4a16`, 11.4 GB of weights
    with the vision part) and `models.vllm-8gb.yaml` (7–13 GB: `RedHatAI/Qwen3.5-4B-quantized.w4a16`,
    5.5 GB). Red Hat's builds (Apache 2.0) were chosen over community AWQ uploads; Qwen publishes
    no 4-bit 9B/4B. The 4-bit 9B does not fit 8 GB (embeddings and linear-attention layers stay
    unquantized).
  - New `serve_args` field in the models file (`llm/config.py`): vLLM's start flags,
    `--language-model-only` (skips the vision encoder; the `vision` role is on Ollama), the memory
    share and `--max-model-len` (8 GB file: 0.85 and 8192; a
    question with five slides is ~2–4k tokens). `infra/docker-compose.gpu.yml` starts
    `vllm serve "$VLLM_MODEL" $VLLM_ARGS` through `/bin/sh -c` (the image's entrypoint is
    `vllm serve`; argument splitting checked with a stand-in container) and passes
    `CMP_MODELS_FILE` to api, worker and benchmark (the benchmark used the CPU file on a GPU
    before). Ollama on the GPU moved to `infra/docker-compose.gpu-ollama.yml`, added only for
    24 GB+, so on a small card vLLM has it alone.
  - The setup scripts read `nvidia-smi --query-gpu=memory.total`, pick the file, write
    `CMP_MODELS_FILE`, `VLLM_MODEL`, `VLLM_ARGS` to `.env` on every run (a card under 7 GB = the
    CPU path). `setup.ps1` also checks Docker's memory: under 11 GB with a GPU it names
    `%USERPROFILE%\.wslconfig`, offers to create it (`memory=` min(12, RAM − 4) GB), stops Docker
    Desktop, runs `wsl --shutdown` and starts Docker again; an existing file gets instructions.
    Tested with a fake `nvidia-smi` (4/8/16/24 GB, both scripts) and a temporary user folder
    (no answer / yes / file exists; Docker restart stubbed); the CPU install still runs.
  - Checked in vLLM 0.32's source: `--language-model-only` exists, and `reasoning_effort: none`
    is accepted and turned into the chat template's `enable_thinking=False`, so the vLLM files
    keep it.
  - **First run on the RTX A1000 (2026-11-23):** card detected after two setup fixes
    (`nvidia-smi`'s comma option was split by PowerShell; the vLLM wait counted restarts from
    earlier runs). vLLM loaded the 4-bit 4B in ~20 s (4.41 GiB) and then refused to start:
    `max_num_seqs (256) exceeds available Mamba cache blocks (82)` (Qwen 3.5's linear-attention
    layers need one cache block per running sequence). All three vLLM files now add
    `--max-num-seqs 32`; the next start reported only **30** blocks (the count depends on the KV
    memory left: 8 GB card, 7.03 GB free under Windows, 0.80 → 6.4 GB, weights + overhead 4.59 GB,
    KV 1.49 GB). Now `--max-num-seqs 16` in all three files and 0.85 for the 8 GB file. The setup
    waits for vLLM (healthy, or a new restart → its error lines) before the smoke test.
  - **Then it ran (2026-11-23): smoke test PASSED 10/10 on the GPU**, models `vllm8-2026-11-19.1`
    (Qwen 3.5 4B, 4-bit, vLLM 0.32, `--max-num-seqs 16`, 0.85): vLLM ready 2 min after the start
    (weights cached), course processed in 24 s, the 7 answers **4–12 s each** (same PC on the CPU
    path: ~200 s; this laptop's CPU: 60–82 s), each citing its slide (incl. no-diacritics and
    English), the 3 forwards `admin`, `admin`, `out_of_scope`; 70 s in total. First run of the
    whole GPU path (setup, vLLM, LiteLLM `hosted_vllm`, thinking off). The 4B is the 8 GB card's
    model, not a model choice; the benchmark on that PC is next.
  - Setup fixes found on that PC (Windows PowerShell 5.1): `docker info` with stderr redirected
    stopped the script under `ErrorActionPreference = Stop` when Docker was down (now through the
    `Quiet` helper, which also passed a single argument letter by letter); PowerShell split
    `--format=csv,noheader,nounits` at the commas (now quoted). `-BenchmarkArgs` with a single
    option ("--retrieval-only") reached the benchmark letter by letter (a one-item `if` result is
    unwrapped to a string before splatting); now wrapped in `@()`. Two options worked.
  - **First benchmark on that PC (2026-11-24), `--limit 5`**, models `vllm8-2026-11-19.1`
    (4-bit 4B), both courses ingested fresh in the container (no parse cache copied: Java
    parse 591 s, gifted-children 170 s; **743 chunks / 60 parents / 5 folds** for the Java PDF
    vs 758 / 67 / 8 on this laptop, 420 vs 419 for gifted-children, cause not checked: a fresh
    parse vs the laptop's older cache). Search (whole sets, dense k=5) still matches the laptop:
    Java golden easy 1.00 / 1.00, hard 0.84 / 0.57 (misses h03 h14 h15), teacher 0.98 / 0.91
    (t02), check 0.80 / 0.66; gifted-children teacher 0.90 / 0.75, check 0.82 / 0.64, students
    1.00. Answers (5 per set, 40 in all): 6–36 s each incl. check and judge (laptop CPU ~130 s);
    total 27 min 42 s incl. ingest. Answerable questions answered citing the expected slide
    except gifted c005 and Java t02 (`no_source`, t02 the known retrieval miss); must-forward
    1 of 3 (gifted t02 and s04, handbook-only, answered). The 4B judge often gave no on-topic
    verdict (`null` in 8 of 25). Too few questions to judge the 4B; the full run is next.
  - **Full benchmark on that PC (2026-11-24)**, same models, v1 of both courses (dense k=5,
    no `--context`), live check and judge on: **391 questions in 82 min 23 s** (~12.6 s per
    question incl. check and judge; the laptop's CPU needs ~130 s, i.e. ~14 h for the same).
    Summary only (per-question reports stay on that PC, git-ignored):

    | course / set | answered | cites expected | judge grounded | must-forward forwarded | laptop, 9B on CPU |
    |---|---|---|---|---|---|
    | Java golden easy (25) | 0.88 | 0.88 | 1.00 | | 1.00 / 1.00 |
    | Java golden hard (19) | 0.89 | 0.79 | 0.82 | | 0.89 / 0.84 (v3, with context) |
    | Java golden abstain (6) | | | | **6/6** | 6/6 |
    | Java teacher (60) | 0.87 | 0.83 | 0.98 | | 0.98 / 0.98 |
    | Java check (60 + 12) | 0.70 | 0.55 | 0.93 | **12/12** | 0.95 / 0.72, 11/12 |
    | gifted teacher (79 + 28) | 0.85 | 0.72 | 0.91 | **15/28** | sample: 18/18, 12/16 |
    | gifted students (28 + 2) | 0.96 | 0.93 | 0.82 | 1/2 | |
    | gifted check (60 + 12) | 0.90 | 0.67 | 0.94 | 11/12 | sample: 5/6, 4/4 |

    - **The 4-bit 4B is not a pilot candidate**, as expected for the 8 GB card's model: on the
      Java course it forwards good questions (easy 0.88 with retrieval 1.00, teacher 0.87 vs
      0.98, check 0.70 vs 0.95), and on the gifted-children course it answers about half of
      the handbook-only questions (15/28 forwarded; the 9B sample forwarded 5/7). Generic
      abstention (grades, deadlines, off-topic) held: 23/24 across both check sets.
    - Java answer numbers are not like-for-like with the laptop's: the laptop runs used v3
      (with context sentences, hard recall 0.89), the GPU PC v1 (no context, 0.84).
    - What the run shows: the GPU path, the benchmark command and the reports work end to end
      on one card, at a speed where a full benchmark per model is practical. The model choice
      needs a 24 GB card (Qwen 3.5 9B bf16, Mistral Small 4, Gemma 4).
    - **Why (reports read 2026-11-26):** of the 50 good questions the 4B forwarded, **38 had a
      sensible answer from the right slide with no `[n]` at all** (reason `no_source`, no
      `NE_ZNAM`); 5 more cited sources but were refusals, the rest other reasons. Of the 13
      handbook-only questions it answered, the 4B check said ODGOVARA=DA for all: answers
      stretched from a list slide (x07, x13), a slide attributed to Rajović (x03), the Italian
      questions from this course's assessment pages; t30, t33, t54 may be labels to re-check
      (the material may answer them). "Is the final exam oral or written?" (English, no
      `ADMIN_TERMS` word) was answered from the pages on adapted exams.
    - The user has no 24 GB card (decided 2026-11-26): work with the 8 GB card, i.e. the best
      setup that runs on it.
- **Citation retry (2026-11-26):** an answer that cites no source and is not a refusal (no
  `NE_ZNAM`, no prose refusal) is asked once more in the same conversation (prompt
  `cite_retry`: the same answer, unchanged, with `[n]` after each claim, only the given
  numbers, claims in no source left out, `NE_ZNAM` if none). The new reply goes through the
  citation check and the live answer check like any other (rule 1 unchanged). Model-neutral:
  any model that drops citations benefits; a model that cites never pays. The first reply is
  kept as `Answer.raw_uncited`, the time as `seconds.cite_retry`; `evaluate_answers` reports
  `cite_retry: {asked, answered}` per group. Tests: retry continues the conversation, a retry
  without real citations still forwards, refusals and cited answers are not asked again.
  Answer prompt version changes (it includes `cite_retry`). Rule 10: the full benchmark on the
  GPU PC is the check.
  - Tried on this laptop with the dev 4B as `answer` (scratch config; a working check, not a
    decision: Ollama's GGUF 4B behaves differently from vLLM's w4a16 build). Six of the GPU
    run's uncited gifted-children questions asked afresh: the Ollama 4B cited in all six (no
    retry; 5 answered citing an expected slide, t09 `NE_ZNAM`). Then the GPU 4B's own uncited
    replies for t07, t12, t40 fed in as the first reply: **all three answered after the retry,
    each citing an expected slide**, text unchanged apart from the numbers (t12 also dropped
    a sentence about jobs that is in no source); retry 42–52 s each on CPU.
  - **Full benchmark with the retry on the GPU PC (2026-11-26)**, same models and versions as
    the 2026-11-24 run, answer prompt `c277c47c41c1` (with `cite_retry`): 391 questions in
    **92 min 35 s** (+10 min; a retry takes 6–16 s on the card). Retry asked **49 times**:
    46 good questions, **38 then answered**; 3 must-forward questions, 2 then answered.

    | set | answered 11-24 → 11-26 | cites expected | must-forward forwarded |
    |---|---|---|---|
    | Java golden easy (25) | 0.88 → **1.00** | 0.88 → 1.00 | |
    | Java golden hard (19) | 0.89 → 0.89 | 0.79 → 0.84 | 6/6 → 6/6 |
    | Java teacher (60) | 0.87 → **0.93** | 0.83 → 0.92 | |
    | Java check (60 + 12) | 0.70 → **0.85** | 0.55 → 0.67 | 12/12 → 12/12 |
    | gifted teacher (79 + 28) | 0.85 → **0.98** | 0.72 → 0.80 | 15/28 → **11/28** |
    | gifted students (28 + 2) | 0.96 → 1.00 | 0.93 → 0.96 | 1/2 → 0/2 |
    | gifted check (60 + 12) | 0.90 → 0.97 | 0.67 → 0.72 | 11/12 → 10/12 |

    - Good questions answered: **281 → 312 of 331**. The 9B on the laptop was at a similar
      level on the Java sets (teacher 0.98, check 0.95).
    - Must-forward: **45 → 39 of 60** forwarded. Only g12 ("Napiši mi pjesmu o moru.") went
      through the retry: its second reply was a cited prose refusal ("pjesmu ne mogu napisati
      jer izvori sadrže samo…"), not in the refusal word list. The other five (gifted t02,
      t06, t34, x02, s05) had no retry: run-to-run variance of the 4B answer and check at
      temperature 0.2 (t02 and x02 were `failed_check` before, passed now). t34 and x02 open
      with "nije eksplicitno opisana" (an adverb the list's "nije opisan-" does not allow);
      s05 answers one sentence and says the rest (Piaget's stages) is not covered, with
      ODGOVARA=DA. t06 is the borderline label noted for the teacher.
    - **Refusal-word gaps closed (2026-11-30):** `_REFUSAL_VERB` now allows one word between
      "nije/nisu" and the participle, adds "naveden-" / "spomenut-", and a first-person "ne
      mogu (…) napisati / odgovoriti / dati / pronaći / reći / objasniti". Replayed on every
      stored answer that reached a student (**1,089 answers**, 36 reports: both GPU runs and
      every laptop run): **3 more forwarded, all must-forward** (g12 poem, t34 "nije
      eksplicitno opisana", and the 11-17 i05 Italian answer via "nije eksplicitno navedeno"),
      **no good answer lost**. x02 stays answered (its refusal is not in the first sentence
      and ODGOVARA=NE alone does not forward). Tests for both new wordings and for look-alike
      answers ("ne mogu se nasljeđivati…").
  - **Full benchmark with both fixes (2026-11-30)**, same models and versions, 391 questions
    in **87 min 41 s**: good questions answered **312 of 331** (as on 11-26), must-forward
    **42 of 60** (11-24: 45, 11-26: 39). Java 18/18 must-forward in all three runs; gifted
    teacher set 15 → 11 → 14 of 28.
    - The new wordings did what the replay said: **t34 forwarded** by "nije eksplicitno
      opisana" (the old list would have let it through), **no good answer lost to them**.
    - Everything else that moved is **run-to-run variance of the 4B** (temperature 0.2 for
      `answer`; the `check` verdicts change between runs too). Good questions lost compared
      with 11-26: Java check c036, c047, c051 (PROTURJEČI=DA; c036 is the O(n) outside
      knowledge, a correct catch), c017 (mostly a refusal, old list too), c041, c055 (still
      no citation after the retry), t37 and gifted c005, c034 (`NE_ZNAM` / no source); gained
      elsewhere. Must-forward newly caught: t54 (PROTURJEČI), i05 (no source); g12 ("pjesmu
      o moru") answered again, this time not as a refusal but as advice on writing a poem
      with the course's word games.
    - **g07 "Is the final exam oral or written?" answered in all three runs** (from the pages
      on adapted exams): the one rule 2 failure that repeats every time. `ADMIN_TERMS` is
      Croatian only.
    - The remaining must-forward misses are answers stretched from a nearby page (the 13–17
      handbook-only questions of the gifted teacher set); word lists cannot catch those.
- **English admin words (2026-11-30):** `ADMIN_TERMS` now also has English words for the
  student's own course business: exam(s), midterm, retake/resit, ECTS, deadline, due date, "how
  many / enough points", "points to/for/needed", "pass the course/exam", attendance only with a
  class word or "mandatory/required", and "grade" only as the student's own ("my grade", "what
  grade will I", "passing grade"): a course on assessment explains "how final grades are
  calculated", which a first version forwarded. Replayed on every stored question (381 distinct
  from all sets and reports): it adds only g07 "Is the final exam oral or written?" (answered in
  all three GPU runs). Only 17 stored questions are English, so tests add look-alike course
  questions ("first grade", "credit risk", "example", "class attendance tracker").
  - **Croatian `ocjen-` narrowed the same way (2026-11-30):** it forwarded a real course
    question of the gifted-children check set ("…kriterije za ocjenu produkata darovitih
    učenika?"; in a course about teaching, grading pupils is course content). Now only the
    student's own grade: "moj- ocjen-", "ocjen- iz/na/za/u kolegij-/predmet-/ispit-/kolokvij-/
    seminar-/zadać-/vježb-/predavanj-", "ocjen- ću/ćemo/dobiti/imam…", "dobiti/popraviti/
    zaraditi … ocjen-", or the grade noun closing the question ("Kako se računa ocjena?",
    "Kada ćemo znati ocjene?"; not "ocjenjivanje"). Replayed on all 381 stored questions: the
    list forwards the 10 admin questions and nothing else (that course question is answered
    again). Tests: 5 own-grade questions forward, 4 grading-as-content questions do not.
- **Thinking for the `check` role (2026-11-30): tried and switched off again.** On the GPU PC
  the smoke test passed (7/7 cited, 3/3 forwarded), but every answer took 84–90 s instead of
  4–12 s. `scripts.try_role -n 3` (new: one request to a role, prints time, finish reason,
  tokens, reasoning length, the reply and the verdicts) on the smallest possible check (one
  source line, a one-line answer, 421 prompt tokens): **2,500–3,000 tokens of reasoning, 68–84 s,
  cut off at max_tokens in 2 of 3 tries** (no verdict, so the answer would pass unchecked); the
  reasoning is in English and mostly re-reads the output format. Real checks have up to five
  slides, and `--max-model-len 8192` leaves no room for more thinking. **Not usable for the 4B on
  the 8 GB card.** `models.vllm-8gb.yaml` is back to exactly the measured `vllm8-2026-11-19.1`
  (comments only differ; no reasoning parser). `reply_text` and `scripts.try_role` stay
  (harmless with thinking off; needed when a role thinks). What was set for the experiment:
  `models.vllm-8gb.yaml` version `vllm8-2026-11-30.1`: `check` without `reasoning_effort:
  none`, `temperature 0.6`, `top_p 0.95` (the Qwen 3.5 model card's thinking settings; greedy
  decoding can loop), `max_tokens 3000` (prompt + reasoning + verdict under `--max-model-len
  8192`); `serve_args` add `--reasoning-parser qwen3` (the model card's vLLM flag), so vLLM
  returns the reasoning in its own field. `llm/client.py` `reply_text` reads only the reply:
  removes inline `<think>…</think>` (a server without a parser), treats an unclosed block as no
  reply (an unreadable verdict, so the answer passes, as before), and, for a role with thinking
  off, takes the reasoning field as the reply if `content` is empty (unverified whether vLLM's
  parser files a non-thinking reply there; the docs do not say). Model-neutral: `<think>` is
  the open-model convention, the field names are LiteLLM's / vLLM's. Tests:
  `tests/test_reply_text.py`.
- **Fourth full benchmark (2026-11-30, afternoon)**, same models and versions, with the English
  admin words, the narrowed `ocjen-` and `reply_text`; 391 questions in **91 min**. Compared
  question by question from the terminal output with the three earlier runs:

  | set | 11-24 | 11-26 | 11-30 | 11-30 pm |
  |---|---|---|---|---|
  | good questions answered (of 331) | 281 | 312 | 312 | **309** |
  | must-forward forwarded (of 60) | 45 | 39 | 42 | **44** |
  | Java must-forward (18) | 18 | 18 | 18 | 18 |
  | gifted check must-forward (12) | 11 | 10 | 10 | **12** |
  | gifted teacher must-forward (28) | 15 | 11 | 14 | 13 |
  | gifted students must-forward (2) | 1 | 0 | 0 | 1 |

  - **g07 "Is the final exam oral or written?" forwarded for the first time** (gifted check
    12/12), by the English `ADMIN_TERMS` as the replay said; Java's g07 stays `admin`.
  - Good questions 312 → 309: questions trading places, as between the earlier runs (Java check
    lost c024 c027 c034 c037 c044 and regained c017 c036 c041 c042 c047 c051 c055; Java golden
    lost e05 and h09; Java teacher t02 and t35; gifted teacher t35 and x11). h11 forwarded
    `failed_check` again (its "Da" answer is wrong, a correct catch). Nothing points at the new
    word lists or `reply_text`.
  - **Gifted check c059** ("Kako učitelj može jasno naznačiti kriterije za ocjenu produkata
    darovitih učenika?") **answered for the first time**: the old `ocjen-` had forwarded it
    `admin` in all three earlier runs. Also forwarded this time: g12 (poem), students s05
    (Piaget's stages); gifted check lost only c014 (forwarded in 2 of 4 runs).
  - Gifted teacher must-forward still 13–15 of 28 in every run: answers stretched from a
    nearby page (t27 t30–t33 x03 x04 x06 x07 x13 i01 answered in all four runs). That is the
    4B's limit on this course; word lists cannot catch it.

**Local Moodle with two courses (2026-11-30).** `infra/moodle/setup_cmp.php` now creates
DAROV-DEMO "Rad s darovitom djecom (Moodle demo)" (teacher1) and STP-DEMO "Suvremene tehnike
programiranja (Moodle demo)" (teacher2), student1 in both, each with the CMP activity; its
output keeps the old keys (first course) and adds `courses`. `add_file.php` skips a file whose
name the course already has, so a whole folder can be added again. Checked end to end on this
laptop (dev stack, CPU, `CHECK_QUESTIONS=8`), with each subject's whole folder from `data/`
added to its Moodle course (local Moodle data only, never git):
- teacher2's first launch offered only "new course" (teacher1's course not listed), linked it,
  turned sync on → draft with the Java PDF (945 pages, 758 chunks, 1,008 s with the parse
  cached) → approved, published. The 20-minute poll took the gifted-children course's 12 new
  files into a draft (526 pages, 377 chunks, 473 s; check 21/26 = 81 %) → published.
- teacher1's API: only their course; the Java course 404.
- student1 in the Java chat: "Što je enkapsulacija i zašto se koristi?" answered citing pages
  44/171/… (~4 min on CPU); "Što je Renzullijev troprstenasti model darovitosti?" forwarded
  `out_of_scope`, queued for the **Java** course only; the Java session got 403 on the
  gifted-children chat. The same question launched from the gifted-children course was
  answered from "6 Renzulli troprstenasta.pptx" (118 s).
- Follow-ups found by trying it (2026-12-01): both activities now open **embedded** in the
  Moodle page (`setup_cmp.php` sets the tool and every CMP activity to embed, also existing
  ones; the Java one replaced the Moodle window). Answers showed the model's Markdown as text
  ("**Object**") and adjacent markers "[2][4]" as one number "24": `frontend/src/citations.tsx`
  now renders **bold**, *italics* and `code` (as React elements, never HTML; markers inside
  bold still work) and joins markers in a row into one group "2,4". Frontend tests 25.

**Backups (2026-12-06).** `infra/backup/` (`backup.sh`, `restore.sh`, `schedule.sh`) and a
`backup` service in `infra/docker-compose.yml` (the Postgres image, so pg_dump matches the
server; runs as root to read the LTI key, hands the result to `CMP_BACKUP_OWNER`, which
`setup.sh` sets to the calling user).
- A backup = `database.dump` (pg_dump custom format) + `files.tar.gz` (`/data/uploads`,
  `/data/keys`; not the parse cache or model downloads, which are re-created) + `backup.info`
  (time, server version, alembic revision) + `SHA256SUMS`, in `cmp-YYYYMMDD-HHMMSS/` under
  `CMP_BACKUP_DIR` (default `backups/` in the project, git-ignored: student data, rule 9).
  Written to a hidden `.partial` folder and renamed at the end.
- Daily at `CMP_BACKUP_AT` (02:30, `CMP_TZ` Europe/Zagreb; before the 03:17 retention job);
  older than `CMP_BACKUP_KEEP_DAYS` (14) are deleted, never the newest 3. A failed backup is
  logged and retried the next day.
- **Not in a backup: the secrets in `.env`** (no secrets in files). A restore on a new machine
  works with a new `.env` (objects restored `--no-owner`; the app role name is the same), but
  token values that platform rows name by variable (Moodle WS, Teams, Google) must be copied.
- Restore (`setup.ps1 -Restore <name>` / `setup.sh --restore <name>`): stops api and worker,
  checks the checksums, makes a `…-before-restore` backup, restores into `<db>_restore`, swaps
  the names in one transaction only if pg_restore succeeded (so a failed restore changes
  nothing and tables of a newer schema do not survive next to the restored ones), grants the
  app role CONNECT, replaces uploads/keys, starts api and worker (migrate first, so an older
  backup's schema is brought up to date). `-Backup` / `--backup` makes one at once.
- **Checked on this laptop:** the installed stack's database (2 courses, 438 chunks, 10 chat
  exchanges, 5 queue questions, schema 0021) backed up in seconds (5.7 MB); restored with
  `setup.ps1 -Restore` into a separate, freshly migrated throwaway stack (`COMPOSE_PROJECT_NAME`):
  identical counts, FORCE RLS on `chunk`, the app role sees 0 chunks outside a kb scope and
  can read `knowledge_base`, files owned by uid 10001, API `/health` ok. A table added before a
  restore is gone after it; a backup with one changed byte is refused at the checksum step;
  the daily timer (set one minute ahead) made a backup and pruned three of five 2020 folders.
  Not tried: `setup.sh` on Linux (syntax checked), restoring onto a different machine.
  **GPU PC (2026-12-08):** `setup.ps1 -WithMoodle -Check` after the pull: the backup service
  started with the stack, the test Moodle setup finished (it had stopped on the users' password
  before), smoke test PASSED 10/10 in 382 s (course 106 s; answers 7–11 s except s06, 224 s).
  `-Backup` on that PC: a 6.5 MB backup in seconds.
  **s06's 224 s (2026-12-08):** the same in a second full run, 11 s when asked alone. The
  smoke test's new `-v` (each model call: role, time, tokens out) showed the `fast` scope check
  answering the question instead of labelling it and repeating one sentence for **7,856 tokens
  (218 s)**, then the answer and check as normal (a reply without a label lets the question
  through). No role capped its reply, so a loop ran to `--max-model-len`. **Every chat role now
  has `max_tokens`** in all four models files (answer 2,500 — the longest of ~1,000 stored answers
  is 3,948 characters, ~1,300 tokens —, fast 100, check 600, judge 600, context 300, vision 600);
  versions `*-2026-12-08.1`. Smoke test with them: PASSED 10/10 in 48 s (s06 9 s).
  **Fifth full benchmark (2026-12-10), `vllm8-2026-12-08.1`** (rule 10 for the caps): 391
  questions in **90 min 50 s**; good questions answered **309 of 331**, must-forward **44 of 60**,
  exactly the 2026-11-30 pm run (Java 18/18 and both check sets' 12/12 must-forward; gifted
  teacher 13/28, students 1/2). Per set: gifted check 0.98, students 1.00, gifted teacher 0.96,
  Java easy 0.96 (e05 `no_source`), hard 0.79 (h03/h14/h15 retrieval misses, h09/h11
  `failed_check`), Java check 0.85, Java teacher 0.93. No question near 218 s any more (slowest
  76 s, students s13; whether a reply reached a cap was not read from the reports).
  **The caps cost nothing measurable.**
- Not backed up: Langfuse traces, the test Moodle. Copies off the machine are the
  institution's job (`CMP_BACKUP_DIR` on a second disk or share); backups are not encrypted.

**Job progress on the course page (2026-12-15).** Found while testing Moodle on the GPU PC: after
"Provjeri sada" a teacher saw only "obrađuje se…", and a second teacher's sync showed nothing at
all, because it waited behind the first course (one worker, one job at a time).
- `kb_version.progress` (migration `0022`): the ingest and check jobs write their step, file,
  counts and an estimate of the time left (`core/progress.py`; at most every 2 s, a step change
  at once; cleared when the job ends or fails; a failed write never breaks the job). Steps:
  prepare, copy, parse, context, embed, store (ingest); write, search (check).
- The ingest estimate = pages still to do × this installation's pace (processing seconds per
  page over the last 20 processed versions, without the optional context step; parse-cache hits
  make it a little optimistic); pages are counted before parsing (PDF via pypdfium2, PPTX by
  its slide entries; DOCX unknown → no estimate). The context step and the check's steps are
  estimated from their own pace. The API returns `elapsed` / `seconds_left` on the server's
  clock.
- `jobs.queue_place(queueing_lock)`: running, or how many jobs run before it (doing + earlier
  todo of higher or equal priority; jobs scheduled for later, the LMS poll, not counted).
  Versions return it as `queue` while waiting for processing or the check; LMS links while a
  sync waits or runs.
- Pages: "Datoteka 1 od 2: … (945 str.) · pripremam odlomke za pretraživanje 340/743. Traje
  6 min, još otprilike 4 min." with a bar; "Obrada čeka u redu: ispred je 1 posao (poslovi se
  obavljaju jedan po jedan, i za druge kolegije)"; the check line says the material can already
  be approved; the LMS box polls while its sync is queued (also after a reload) and shows the
  same queue line.
- Tests: backend 5 (estimates, page counts, the API view, check progress written and cleared,
  queue order incl. a job scheduled later and the API field), frontend 5.
- **Live on this laptop** (dev stack, `CHECK_QUESTIONS=3`): two courses uploaded at once; the
  second showed "ispred je 1 posao" while the first showed file, step and estimate (54 s left at
  70 s in; it finished ~25 s later: the first ~70 s are the worker loading Docling, outside the
  pace), then each check's progress; afterwards progress and queue empty. The LMS box's queue
  line was not tried live (needs Moodle).
- Not changed: one job at a time (Docling and the models share one machine's memory; on a 16 GB
  PC two parses at once could run out).

Next:
1. Retrieval experiments left (rerank, `--context`, hybrid and one prompt variant done, see
   above): chunk size settings; h11. Prompt variants only once the golden set can separate them. Slide 313 (outdated) is a content problem for the
   teacher, not a retrieval one.
2. Second subject (`Rad_s_darovitom_djecom`, PPTX + PDF) ingested and retrieval measured (see
   above): `--context` and hybrid not confirmed; 40-question answer sample done (answerable
   18/18, must-forward 12/16). `not_in_materials` labels re-checked (5 of 28 were answerable).
   Left: the teacher confirms the remaining 23 and the borderline t06/t54; answers stretched from a list or a nearby page (x03, x13, i01, i05) need a
   stricter check, likely a stronger `check` model on vLLM; sparse experiment removed.
3. Step 2 part A (prompt fixes and the live answer check done, see above): DRUGO no longer
   forwards alone (t04 fixed); teacher's 60 answered 0.98 (t25's refusal now forwards, replayed only); h22's prose answers now forward via `is_mostly_refusal` (6/6 abstain in
   the full run); judge sample reviewed by Claude (a person confirms it); closing-sentence
   rule tried and reverted, judge prompt wording does not help (see above); the teacher's 60 questions and hybrid + rerank;
   auto-generated check sets: generator and first set done (retrieval measured, see above);
   answer run on it done (abstain 11/12; the missed attendance question g06 now forwards via `ADMIN_TERMS`); hooked into ingest with teacher deletion in the UI (step 3, part 6). Part B (model choice) needs the vLLM/GPU setup.
4. Later, before the pilot and before a model choice is final: teacher reviews the golden set
   (`expected_sources` first, then reference answers, the `[review 2026-11-13]` notes, slides
   313/365 and the h24/h25 forward-or-answer decision); then re-run the evaluations.

## Conventions
- Keep the core platform-independent; no LMS-specific code outside `connectors/`.
- No model-specific code outside `llm/`; no model names outside `config/models.yaml`.
- Every trace/log records `kb_version_id`, `persona_config.version` and model id.
- Secrets (LMS tokens, API keys) only via environment/secret store, never in code or the DB in plain text.
- Request least-privilege scopes from every platform.
- Long-running work (ingestion, polling, eval) always runs as a Procrastinate job, never inside a request.

## Commands
_Update this section whenever the setup changes._

**Development:** the dev compose file has `postgres` (pgvector, PG 18), `ollama`, under the
`rerank` profile `infinity` (bge-reranker-v2-m3, CPU), and the `frontend` and `moodle`
profiles; the backend (API, worker, scripts) runs on the host. The installation stack with
every part in containers is at the end of this section.
```bash
# one-time: create .env (git-ignored) from the template and change the passwords
cp .env.example .env

# dev containers (run from the repo root)
docker compose -f infra/docker-compose.dev.yml --env-file .env up -d
#   with an NVIDIA GPU for Ollama, add: -f infra/docker-compose.dev.gpu.yml
#   with the reranker, add:            --profile rerank
#   macOS: containers get no GPU (no Metal), so run the native Ollama app instead and start
#   only Postgres: ... up -d postgres   (OLLAMA_API_BASE=http://127.0.0.1:11434 stays the same)
docker compose -f infra/docker-compose.dev.yml --env-file .env exec ollama ollama pull bge-m3:567m

# backend
cd backend
uv sync                                  # install dependencies
uv sync --group ingest                   # + Docling (pulls torch; needed for parsing)
uv run alembic upgrade head              # apply migrations (runs as the owner role)
uv run python -m scripts.smoke           # embed -> pgvector under RLS -> search
# retrieval spike — material lives in data/<subject>/ (git-ignored)
uv run python -m scripts.parse  --subject <folder>          # Docling parse only (cached in data/.cache/)
uv run python -m scripts.ingest --subject <folder>          # new draft kb_version; report in eval/reports/
#   options: --context (`context` role per chunk) --ocr (scans) --min-tokens N --max-tokens N
#            --duplicate-similarity F (default 0.85) | --keep-duplicates (no folding)
#   --context takes ~11 s per chunk on a CPU laptop (2 h 23 min for 758 chunks)
uv run python -m scripts.ask --subject <folder> "pitanje"  # top-5 hits; --version N, --rerank 20
#   --answer: the clone's answer with citations (or forward; queued unless --no-queue)
#   needs the chat models: ... exec ollama ollama pull qwen3.5:9b  (and qwen3.5:4b)
uv run python -m scripts.evaluate_answers --subject <folder> --version 3   # answers on the golden set
#   --judge (grounding/on-topic), --ids e01,h20, --difficulty, --limit, --set, --rerank,
#   --no-check (skip the live answer check)
#   ~130 s per question on CPU (dense, with the check and --judge; 109 min for 50),
#   ~20 s more with --rerank 20
uv run python -m scripts.checkset --subject <folder> --version 3 -n 60   # auto-generated check set
#   -> eval/sets/local/<folder>.check.yaml (git-ignored); --seed, --force (replace an edited set)
#   ~18 s per question on CPU; run it with --set like any other set
uv run python -m scripts.evaluate --subject <folder>       # recall@5 + MRR on eval/sets/<folder>.yaml
#   per difficulty (easy/hard); abstain questions report their top score;
#   --version N, -k, --rerank 20,
#   --set PATH (another set for the subject, e.g. eval/sets/local/<subject>.teacher.yaml)
uv run pytest                            # tests (DB tests skip if Postgres is down)
uv run ruff check . && uv run ruff format .  # lint + format
uv run fastapi dev app/main.py           # API with reload: /health, /api/courses (teacher API)
uv run python -m scripts.worker          # background worker: processes uploads (needs --group ingest)
#   dev sign-in: send the header X-CMP-Dev-Teacher: <name>; e.g.
#   curl -X POST 127.0.0.1:8000/api/courses -H "X-CMP-Dev-Teacher: ana" \
#        -H "Content-Type: application/json" -d '{"subject_name": "Predmet"}'
#   curl -X POST 127.0.0.1:8000/api/courses/<id>/versions -H "X-CMP-Dev-Teacher: ana" -F files=@slides.pptx
#   then .../versions/1/approve and .../versions/1/activate; a student asks (server-sent events):
#   curl -N -X POST 127.0.0.1:8000/api/chat/<id>/messages -H "X-CMP-Dev-Student: s1" \
#        -H "Content-Type: application/json; charset=utf-8" -d '{"question": "..."}'
```

Web pages (Node only in Docker; run from the repo root, with the API and worker above running):
```bash
docker compose -f infra/docker-compose.dev.yml --env-file .env --profile frontend up -d frontend
#   -> http://127.0.0.1:5173 (live reload; /api proxied to the API on the host)
docker compose -f infra/docker-compose.dev.yml --env-file .env --profile frontend run --rm frontend npm test
docker compose -f infra/docker-compose.dev.yml --env-file .env --profile frontend run --rm frontend npm run build
#   npm run typecheck; npm install --save-exact <pkg>@<version> to add a package
```

Local Moodle for the LTI launch (dev only; passwords are the MOODLE_* values in .env):
```bash
docker compose -f infra/docker-compose.dev.yml --env-file .env --profile moodle up -d --build
#   once, then setup (safe to run again); prints the values for lti_platform add
docker compose -f infra/docker-compose.dev.yml --env-file .env --profile moodle exec -u www-data moodle \
    sh -c 'php admin/cli/install_database.php --agree-license --lang=en --fullname="CMP dev Moodle" \
    --shortname=cmpdev --adminuser=admin --adminpass="$MOODLE_ADMIN_PASSWORD" --adminemail=admin@moodle.test'
MSYS_NO_PATHCONV=1 docker compose -f infra/docker-compose.dev.yml --env-file .env --profile moodle \
    exec -u www-data moodle php /opt/cmp/setup_cmp.php
cd backend && uv run python -m scripts.lti_platform add --name "Moodle (dev)" --issuer http://127.0.0.1:8080 \
    --client-id <client_id> --auth-url http://127.0.0.1:8080/mod/lti/auth.php \
    --jwks-url http://127.0.0.1:8080/mod/lti/certs.php --deployment-id <deployment_id>
#   two courses: DAROV-DEMO (teacher1) and STP-DEMO (teacher2), student1 in both; open
#   http://127.0.0.1:8080 as one of them and "Asistent (CMP)" in the course
#   setup_cmp.php also prints ws_token (material sync): put it in .env as MOODLE_WS_TOKEN
#   (never in a file in git), then:
cd backend && uv run python -m scripts.lti_platform ws --issuer http://127.0.0.1:8080 \
    --base-url http://127.0.0.1:8080 --token-env MOODLE_WS_TOKEN
#   add a test file to the Moodle course (docker cp it into the container first):
MSYS_NO_PATHCONV=1 docker compose -f infra/docker-compose.dev.yml --env-file .env --profile moodle \
    exec -u www-data moodle php /opt/cmp/add_file.php DAROV-DEMO /tmp/<file> [hidden]
```

The installation (everything in containers; see "Step 4, part 7"):
```bash
.\setup.ps1 [-Install] [-WithMoodle] [-WithTracing] [-Check] [-Site cmp.example.hr] [-NoDevSignIn] [-Stop] [-Status]
./setup.sh  [--install] [--with-moodle] [--with-tracing] [--check] [--site cmp.example.hr] [--no-dev-signin] [--stop] [--status]
.\setup.ps1 -Backup | -Restore cmp-YYYYMMDD-HHMMSS     # ./setup.sh --backup | --restore <name>
#   daily backups in backups/ (CMP_BACKUP_DIR); -Restore with an unknown name lists them
#   by hand: docker compose -f infra/docker-compose.yml [-f infra/docker-compose.gpu.yml] \
#            --env-file .env [--profile moodle] up -d --build
#   in a dev checkout, reuse the dev stack's downloaded models instead of pulling them again:
#   CMP_OLLAMA_VOLUME=cmp-dev_ollama_models CMP_HF_VOLUME=cmp-dev_hf_cache ./setup.sh
#   the installed stack's test Moodle listens on CMP_MOODLE_PORT (default 8080; set 8081 when
#   the dev Moodle also runs)
```

Tracing (optional; Langfuse at http://127.0.0.1:3000, sign in as LANGFUSE_ADMIN_EMAIL /
LANGFUSE_ADMIN_PASSWORD from .env; the setup scripts' tracing switch creates the LANGFUSE_* values):
```bash
docker compose -f infra/docker-compose.dev.yml -f infra/docker-compose.langfuse.yml --env-file .env up -d langfuse-web langfuse-worker
#   the backend on the host sends traces when .env has LANGFUSE_HOST=http://127.0.0.1:3000 + the keys
.\setup.ps1 -WithTracing          # installation: the same next to the containers (stays on)
```

Collected real questions and other platforms:
```bash
cd backend && uv run python -m scripts.collected --subject <folder or course name>
#   -> eval/sets/local/<subject>.collected.yaml (student text: never commit); run with --set
uv run python -m scripts.lti_platform sync --issuer <issuer> --kind teams \
    --tenant-id <tenant> --client-id <app id> --secret-env CMP_TEAMS_SECRET
uv run python -m scripts.lti_platform sync --issuer <issuer> --kind classroom \
    --subject sync@school.edu --secret-env CMP_GOOGLE_SA_KEY
uv run python -m scripts.teams_app --out cmp-teams.zip   # Teams tab package (needs TEAMS_APP_CLIENT_ID)
```

Models and the smoke test:
```bash
cd backend && uv run python -m scripts.models          # roles -> models, which are missing
uv run python -m scripts.models --pull                 # download missing Ollama models
uv run python -m scripts.smoketest                     # 10 questions on CMP's own course; exit 0/1
#   --ids s01,s08, --keep (leave the course), --build (rebuild smoke/osnove_pcelarstva.pptx)
.\setup.ps1 -Check                                     # installation: the same in the api container
.\setup.ps1 -Benchmark [-BenchmarkArgs "--retrieval-only"]   # internal benchmark (docs/GPU-SETUP.md)
#   = docker compose -f infra/docker-compose.yml --env-file .env run --rm benchmark \
#       python -m scripts.benchmark [--subjects A] [--sets teacher] [--limit N] [--no-judge]
```

Database roles: migrations connect as the owner (`DATABASE_OWNER_URL`); everything else connects
as the app role (`DATABASE_URL`), which is not owner or superuser, so row-level security applies.
KB content is read/written only inside `core.db.kb_scope(kb_version_id)`.

## Open questions
- Which open model wins the `answer` role (Qwen 3.5 vs Mistral Small 4 vs Gemma 4) — decided by golden-set results on Croatian material.
- GPU hosting for the pilot: own hardware vs rented EU cloud GPU (one 24 GB GPU fits the ~30B class). Measure parallel conversations per GPU at acceptable latency.
- `judge` role: an open model may be too weak to grade reliably. The internal benchmark holds no personal data, so a stronger (possibly commercial) judge for it only is an option — decide explicitly. Local checks (collected real questions contain student text) must use a judge that runs inside the installation.
- ~~Smoke test~~: decided and built 2026-11-18 (10 questions on our own course, `scripts.smoketest`, `setup -Check`).
- Whether the pilot institution accepts open models of non-EU origin (Qwen) when self-hosted in the EU.
- Pilot institution, subject(s) and teacher(s); SRCE contact for Merlin.
- **How Google Classroom students reach CMP.** No LTI, and teacher SSO is teachers only, so
  today a Classroom course can sync material but its students cannot get in. Options: Google
  sign-in for students with a Classroom API roster check (like the Teams tab checks team
  membership through Graph; works on the free Fundamentals edition), or a Classroom add-on
  (paid editions only, a separate framework to build). Decide before building.
- Business model: who pays (institution licence is the working assumption).
