# Enterprise Client Onboarding & AI Scope Builder (Interactive MVP)

A pre-sales web app. Paste a client's problem statement in their own words, and the app:

1. **Extracts requirements:** goals, users, constraints, integrations, data, assumptions, risks, out of scope.
2. **Asks clarifying questions** the pre-sales person should confirm with the client.
3. **Builds modules** (functional blocks) with **MoSCoW priority** and **S/M/L/XL complexity**.
4. **Writes user stories** with acceptance criteria and story points.
5. **Estimates the timeline** with fixed, transparent rules (no AI guessing), shows a Gantt chart, and says whether it fits the deadline and what to cut if not.
6. **Stores everything in MySQL** and tracks **discovery metrics**: time to scope, win rate, scope size.

It also has a **REST API** (FastAPI), so a CRM or website form can create scopes automatically.

Built with Python, Streamlit, LangChain, Google Gemini, Pydantic, SQLAlchemy, MySQL, FastAPI and Plotly. Wireframes designed in Figma.

## Setup (Windows)

1. Install Python 3.10+ from python.org (tick "Add Python to PATH"). Get a free Gemini API key at https://aistudio.google.com/apikey.
2. Copy `.env.example` to `.env` in this folder and paste your key after `GOOGLE_API_KEY=`.
   **MySQL (optional):** also put your MySQL root password after `MYSQL_PASSWORD=`. The `scope_builder` database and all tables are created automatically.
   *(Leave `MYSQL_PASSWORD` empty and the app uses a local SQLite file instead. The sidebar shows which database is in use.)*
3. Double-click **`run_setup.bat`**. The app opens at **http://localhost:8502**.
4. Optional: double-click **`run_api.bat`** to start the REST API. Interactive docs are at **http://localhost:8000/docs**.

## Demo flow (2 minutes)

1. **New discovery** → "Start from an example" → *D2C skincare brand: repeat purchases* → **Analyse problem**
2. Read the requirements, answer 1–2 clarifying questions → **Build modules, stories and timeline**
3. **Scopes** page: see the Gantt chart, change a module from *Must* to *Could* → **Save** → the timeline shrinks
4. Set the status to *Sent* or *Accepted* → check the **Metrics** page
5. **Download scope (Markdown)**: the document you'd send the client

## Project structure

```
app.py             Streamlit app (New discovery, Scopes, Sessions, Metrics)
api.py             REST API (FastAPI)
src/pipeline.py    The AI prompt pipeline (3 LLM steps + JSON validation + self-repair)
src/schemas.py     Pydantic models: the exact JSON shape expected from the AI
src/estimator.py   Timeline and effort rules (plain Python, no AI)
src/service.py     Save/load scopes, metrics, scope document (shared by app and API)
src/db.py          Database tables (SQLAlchemy), MySQL with SQLite fallback
src/llm.py         Gemini model setup, backup models, fast mode
src/config.py      Settings: database, estimation rules, dropdown lists
src/samples.py     Example client problem statements
```

## Troubleshooting

- **Sidebar says "Could not connect to MySQL"**: check that the MySQL service is running (Windows: Services → MySQL80 → Start) and that the password in `.env` is right. The app keeps working on SQLite meanwhile.
- **"Gemini's free tier allows only a few requests per minute"**: wait a minute; a full scope needs 3 AI calls.
- **Port in use**: this app runs on port 8502; change it in `run_setup.bat` if needed.
