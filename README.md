# ContempQual

ContempQual is a session-based web workspace for contemporary qualitative consumer research. The researcher selects one agent at a time, inspects its evidence and chooses which result to carry forward.

## Run the website

Python 3.10 or newer is sufficient. The application uses the Python standard library, SQLite, and a browser. No frontend build is required.

With a compatible local model server already running, start the workspace from the project directory:

```sh
export CQ_MODEL_URL=http://127.0.0.1:8931/v1
export CQ_MODEL=Qwen3-4B-Instruct-2507
python -m contempqual.server --port 8080
```

Open http://127.0.0.1:8080. The model server must support JSON-schema structured outputs on the chat completions endpoint. The model name should match the alias configured on that server. An optional `CQ_MODEL_KEY` supplies a bearer token to a custom provider.

The local configuration used with this project runs [llama.cpp](https://github.com/ggml-org/llama.cpp) release b6949 and the Q4_K_M quantization of [Qwen3-4B-Instruct-2507](https://huggingface.co/unsloth/Qwen3-4B-Instruct-2507-GGUF). After installing the runtime and downloading the weights separately, a matching inference command is:

```sh
llama-server -m /path/to/Qwen3-4B-Instruct-2507-Q4_K_M.gguf \
  -a Qwen3-4B-Instruct-2507 --host 127.0.0.1 --port 8931 \
  -np 2 -c 32768 --jinja
```

To use OpenAI instead, unset `CQ_MODEL_URL`, supply `OPENAI_API_KEY` in the server environment, and set `CQ_MODEL=gpt-6-astra`. Source texts, study context, and relevant handoffs go to the configured inference provider. With no provider configured, the workspace still supports managing sources and viewing the framework.

The server binds to loopback by default and stores study records in `.data/workspace.sqlite3`. Use `--db` to choose a different location. Run one application process per database. The Research desk opens at the root URL. Join a listed session or choose **Create session** to start an empty shared workspace. Anyone can read and edit listed sessions. Earlier sessions open by ID or link and can be listed from **Sessions**. Legacy demo records are archived in SQLite. The session ID travels in the link fragment and the `X-CQ-Session` request header. The model and database are separate from the source distribution.

## Deploy on Render

The included Render Blueprint defines a single Python web service running Waitress and a persistent 1 GB disk for SQLite. It selects the paid 512 MB web service. Model inference runs at the configured provider.

1. Push this project to the repository root. In the [Render Dashboard](https://dashboard.render.com/), choose **New → Blueprint**, connect the repository, and review the service and disk charges.
2. Supply a valid `OPENAI_API_KEY` in Render's environment prompt. The default hosted model is `gpt-6-astra`. For a different provider, configure a reachable HTTPS `CQ_MODEL_URL`, model alias, and provider credential before deploying.
3. Deploy. Render checks `/healthz`. Open the service’s HTTPS URL and join or create a session directly on the Research desk.
4. Choose **New study** and enter a research question. Choose a specialist in the left menu and start it with the Run button. Completed agent outputs appear in the research journal. The database lives on the mounted disk across redeploys.

When upgrading a database from the single-user version, its existing studies stay together in a separate session. The service owner can retrieve that session ID from the earliest row of the original database with `SELECT session_id FROM studies ORDER BY rowid LIMIT 1`.

## The research framework

The interactive figure maps the five recommendations in *Contemporary Qualitative Consumer Research: A Forward-Looking Agenda* to specialist assignments. The mapping and two-stage workflow are implementation choices.

## Working on a study

1. Enter a phenomenon, question and source text. Record the source type and provenance. A study supports 24 text sources and 18,000 source characters in total. Use **Phenomenon** to add sources, revise the question, change roles or set a method. The Data Collection Agent can plan sampling. Its optional web search sends the title and question to OpenAI and retrieves up to three cited pages through Jina Reader, retaining verified excerpts with URLs.
2. **Stage 1** starts close to the evidence. The Assumption Agent questions a premise. Coding and Comparison produce passage codes and contrasts. The GGT Agent can develop categories from a selected reading. Run the Induction Agent on the source material or a selected result to develop multiple tentative theories.
3. **Transition** offers an optional comparison of inductive theories. Choose Divergence to reverse an assumption and generate rival readings, or Convergence to identify shared mechanisms and unresolved differences.
4. **Stage 2** uses wider theoretical knowledge. Select an induction or comparison result for the Abduction Agent. Inspect revisiting, defamiliarizing and alternative casing separately. The Enabling Lens Agent applies a named theory to a selected result. Each agent runs only on explicit request.
5. Choose a negative-case check and supply your own interpretation for the Study Design Agent. Opening a proposed follow-up creates a linked study. The Writing Agent drafts selected sections from one analysis session. A Digital Twin pilot requires one consented US participant interview. Simulated outputs are excluded from analysis and writing.

Input results carry forward the original question, source snapshot and prior findings. Select a quotation to inspect its context. Exact matching confirms that a passage exists. The researcher evaluates the interpretation. **Journal** contains results, study history and Markdown or JSON exports. The audit includes source texts, model requests and responses.

## Development

```sh
python -m unittest discover -s tests -v
```

Agent contracts and the five recommendations are in `contempqual/agents.py`. Agent execution and selected inputs are in `engine.py`, inference transport in `provider.py`, persistence in `store.py`, and the HTTP interface in `server.py`. The browser client and interactive framework are in `contempqual/static/`.
