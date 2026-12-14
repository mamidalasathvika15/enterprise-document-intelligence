# EDIA 3.1 — Adaptive Document Intelligence

A local, authenticated document-QA research prototype with FastAPI, Streamlit, Gemini, MiniLM, ChromaDB and SQLite. Upgrades the V3 working pipeline without altering the original installation.

## Quick start (Windows, existing V1 environment)

1. Extract the complete ZIP to a new folder. Do not overwrite V3.
2. Open the extracted folder containing `start_v31.bat`. Double-click it or run `.\start_v31.bat` in PowerShell.
3. At the path prompt enter your working V1 folder (not the ZIP):
   `C:\Users\sathv\Downloads\Enterprise_Document_Intelligence\enterprise-document-intelligence`
4. The launcher reuses the V1 interpreter and copies `.env` only if no local `.env` exists. The original key/model remain unchanged. Create a new local admin account with a password of 12+ characters. V3.1 uses a new data directory, so re-index your documents. No users, data or chats are migrated.
5. Leave both terminals running. Open http://127.0.0.1:8504 ; API http://127.0.0.1:8003/docs ; health http://127.0.0.1:8003/health .
6. Login and load bundled sample documents or upload authorized documents. In AI mode ask multi-part questions. Expand Query plan and recovery, and Verified quote matches. Generation takes more calls than V3: planning, answer, review. A plan failure falls back to generic local splitting; answer or review failures surface as errors, not fabricated answers.

Fresh environment: `setup.bat`, then `enable_ai.bat` for AI dependencies. Configure `.env` with EDIA_MODE=ai and your own working Gemini API key/model. Run start_v31.bat. Demo mode is still local keyword search. Never disclose or commit `.env`.

### Manual startup if launcher fails

From this extracted project root, in terminal 1:
```powershell
$py = "C:\Users\sathv\Downloads\Enterprise_Document_Intelligence\enterprise-document-intelligence\.venv\Scripts\python.exe"
$env:EDIA_DATA_DIR = Join-Path (Get-Location) "data"
& $py -m backend.bootstrap
& $py -m uvicorn backend.v3:app --host 127.0.0.1 --port 8003
```
If `.env` is absent, copy it locally from the V1 root first (do not print its contents). In terminal 2, from this same directory:
```powershell
$py = "C:\Users\sathv\Downloads\Enterprise_Document_Intelligence\enterprise-document-intelligence\.venv\Scripts\python.exe"
$env:EDIA_API_URL = "http://127.0.0.1:8003"
& $py -m streamlit run frontend/app.py --server.address 127.0.0.1 --server.port 8504
```

## What's new

- Gemini query planner, bounded to four generated queries plus original query. Independent sub-questions and alternate wording; generic local fallback if invalid/unavailable. Previous conversation is bounded and untrusted.
- Hybrid retrieval per query, one recovery pass per empty lane with lower candidate threshold, and round-robin evidence selection (up to 10 unique passages) to reduce starvation across topics. Recovered candidates are not proof of an answer.
- Structured claims with exact source quotes; Python checks source IDs and verbatim substring matching. A separate Gemini call reviews claim support and missing parts. Validated partial answers are labeled. Neither exact matching nor LLM review proves faithfulness; human evaluation remains necessary.
- One additional attempt for provider error codes 429, 500, 502, 503, 504. No unlimited loops. Requests can still fail.
- Existing explicit arithmetic, summary and comparison routes remain rule-based; summary/compare retain V3 bounded 12-passage review and original citation validation, not the new claim reviewer.
- Dashboard retrieval-only benchmark consumes no Gemini quota and preserves individual error rows. Existing monitoring counts reported tokens and request latency. Upload UI now enforces 10 MB to align with backend.

## Evaluation (run from project root, separate from servers)

Set `$py` as above. All scripts create their own temporary index; your workspace is unchanged.

```powershell
& $py .\adaptive_benchmark.py --limit 15
```
Runs all 15 independent synthetic cases on fictional sensor, laboratory and warehouse documents, comparing V3 baseline hybrid with V3.1 local fallback retrieval. No Gemini calls. `--suite policies --limit 60` runs the original suite. `--planner --limit 5` enables actual Gemini planning for five cases. `--planner --answers --limit 3` also generates and reviews answers; manually assess correctness from the report. `--start` is 1-based. Planner may fall back and this is recorded. With `--answers`, the generation path performs its own planning and retrieval, so generated citations need not match the separately measured retrieval run. JSON reports are saved in `benchmark_results/`. The old `edia_benchmark.py` is included unmodified as a baseline (not V3.1).

Generate draft cases from arbitrary authorized files:
```powershell
& $py .\generate_benchmark.py "C:\path\to\documents" --count 10 --allow-send
```
The script sends up to 24 sampled passages to Gemini. It may return fewer than requested; candidates are NOT ground truth. Read every question, reference and quote against your original documents. Edit incorrect entries and mark each `human_review` as `approved`. Add human-written unsupported cases with `expected_documents: []` and a suitable reference answer. Then run:
```powershell
& $py .\adaptive_benchmark.py --documents "C:\path\to\documents" --cases "C:\path\to\reviewed.json" --limit 10
```
Use unique file names and independent unseen questions. Report Recall@5 and full expected-document coverage separately from answer correctness, abstention and faithfulness. Unsupported no-passages rate is not the model's abstention rate. Evaluate on longer documents, mixed file types and human-reviewed cases before making generalization claims.

## Checks and limitations

Run `& $py -m pytest -q`. In the build environment, all 50 tests passed (41 regression + 9 new); tests use local SQLite and simulated planner/generator outputs, not live Gemini/ChromaDB. Python compilation passed. Windows launcher, actual Gemini JSON output, live embedding search and Streamlit browser execution require verification. The new retrieval scores have not been measured yet. V3.1 does not guarantee answers to all questions; scanned PDFs need OCR; tables/charts and very long documents remain limited. No internet research tool or ungrounded external answers. Workspace roles are shared-library permissions, not per-document ACLs. Not a hardened production deployment. Use authorized/non-sensitive documents: AI mode transmits questions, relevant history and retrieved excerpts to Gemini. Do not deploy publicly without additional security controls.

Docker configuration is included for local use, not verified in this build. For AI container mode set `INSTALL_AI=true` before building and supply local `.env`; bootstrap first with `docker compose run --rm backend python -m backend.bootstrap`, then `docker compose up --build`.
## Application Screenshots

### 1. Secure Authentication
![Login](screenshots/login.png)

### 2. Enterprise Document Intelligence Workspace
![Dashboard](screenshots/dashboard.png)

### 3. Multi-Document Reasoning
![Multi-Document Reasoning](screenshots/multi-document.png)

### 4. Dynamic Query Planning and Evidence Verification
![Query Planning](screenshots/query-planning.png)

### 5. Intelligent Document Summarization
![Summarization](screenshots/summarization.png)

### 6. LLM Monitoring and Observability
![Monitoring](screenshots/monitoring.png)
