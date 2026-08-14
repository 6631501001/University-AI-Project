# MCP Agent University Chatbot — OpenAI / ChatGPT API Version

This version uses the OpenAI / ChatGPT API as the default AI provider, with strict role-based access, MongoDB/PostgreSQL tools, PDF + Excel knowledge uploads, chat memory, typo-tolerant routing, and a React UI.

## Main features

- ChatGPT-style replies for normal chat, writing, coding, math, translation, and explanations.
- MCP/database routing for private university data.
- Student self-data questions route to the logged-in student's own record.
- Student can only read advisor documents for enrolled subjects.
- Advisor can upload/search/delete only their own subject PDF/Excel files.
- Admin can upload/search/delete global files and view all admin/advisor knowledge files.
- Upload supports PDF, XLSX, XLS, and CSV.
- Upload form lets you choose storage target: PostgreSQL, MongoDB clone, or Excel-agent store.
- PDF/Excel processing creates richer stored information, not only a short conclusion.
- Left chat history has delete buttons.
- Right knowledge panel has file cards, document count, ask buttons, and detailed table modal.

## Required API key

Create `.env` beside `docker-compose.yml`:

```env
AI_PROVIDER=openai
OPENAI_API_KEY=your_openai_api_key_here
OPENAI_MODEL=gpt-4.1-mini
OPENAI_TIMEOUT=120
OPENAI_INTENT_TIMEOUT=60
OPENAI_DOCUMENT_TIMEOUT=240
OPENAI_STATUS_TIMEOUT=15
```

Do not put quotation marks around the API key.

## Run

```bash
docker compose down
docker compose up --build
```

Check AI connection:

```bash
curl http://localhost:8000/ai/status
```

If your old Postgres tables are out of date and you are okay resetting sample data:

```bash
docker compose down -v
docker compose up --build
```

## Optional legacy Gemini mode

OpenAI is now the default. Gemini is only kept as a legacy option so old deployments do not break. To use it intentionally, set:

```env
AI_PROVIDER=gemini
GEMINI_API_KEY=your_gemini_key_here
GEMINI_MODEL=gemini-2.5-flash
```

## Admin universal access

Admin can query all student records, advisors, programs, admin/global documents, and advisor subject documents. Broad admin questions can collect multi-tool context through MCP, but private data still comes from database tools, not from model guessing.

## Admin AI-to-AI database flow

1. Admin-facing AI understands the user naturally.
2. Internal Database AI plans the safe MCP/database call.
3. MCP tools pull data from MongoDB/PostgreSQL/PDF/Excel stores.
4. Final OpenAI answer AI explains the result naturally.

See `README_ADMIN_AI_TO_AI_FLOW.md` for more details and test prompts.
