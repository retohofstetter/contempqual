# ContempQual

ContempQual is a session-based web workspace for contemporary qualitative consumer research. A conversational orchestrator commissions specialists, passes their outputs to dependent agents, and keeps a record of the evidence and the researcher’s interpretation.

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
4. Choose **New study** and enter a research question. The framework figure highlights active specialists and shows which agents supply their inputs. Completed agent outputs appear in the research journal. The database lives on the mounted disk across redeploys.

When upgrading a database from the single-user version, its existing studies stay together in a separate session. The service owner can retrieve that session ID from the earliest row of the original database with `SELECT session_id FROM studies ORDER BY rowid LIMIT 1`.

## The research framework

The website’s interactive figure maps the five recommendations in *Contemporary Qualitative Consumer Research: A Forward-Looking Agenda* to seven specialist assignments. The mapping is an implementation choice. AI support and reflexive, rigorous inquiry also operate across the team.

| Recommendation | Specialist | Assignment |
| --- | --- | --- |
| Phenomenon-centered discovery | Phenomenon scout | Identify a consequential empirical puzzle. |
| Phenomenon-centered discovery | Abductive theorist | Develop a provisional explanation from puzzles, passage codes, and case comparisons. |
| Unstructured, multisource data | Evidence planner | Propose complementary sources, sampling, and collection context. Can work before evidence is available. |
| Unstructured, multisource data | Case comparator | Identify convergences and differences across cases or sources. |
| Progressive development across studies | Study designer | Turn a reviewed interpretation and its limitations into a follow-up design. Consider phenomenon, vantage-point, methodological, and mixed-method progression. |
| Integration of AI into qualitative inquiry | Open coder | Code passages and explain what each code captures. |
| Flexible, open, rigorous inquiry | Negative-case analyst | Examine the strongest available counterevidence or rival reading. |

## Working on a study

1. Create a study with a topic and question. Optionally paste an interview, observation, or other empirical material. ContempQual commissions all seven specialists and posts the provisional explanation, negative-case check and follow-up design with exact quotations in chat. Reopening a topic that stopped at its initial explanation continues the same run using its saved outputs.
   When a study lacks empirical material, the hosted configuration sends its title and question to OpenAI web search. It retrieves up to three cited public pages through Jina Reader and saves only relevant short excerpts verified against the retrieved text, with their page titles, URLs, and timestamps. The source library labels them **Public web excerpt**. If no passage can be verified, resume the run or add your own material and resume. Local inference providers can analyze supplied material. Automatic web discovery requires OpenAI.
2. Ask the orchestrator to commission an evidence plan. Add text from interviews, observations, diaries, transcripts, or other sources in the source library. Record the source context and provenance. Each study currently supports 24 text sources and 18,000 source characters in total. Audio, images, and video can be represented by researcher-supplied transcripts or descriptions.
3. Request a single specialist or the full team. For example, ask “Compare the interview and diary for points of disagreement” or “Run the full team and focus on safety-related purchases.” The orchestrator selects an action based on the conversation. The coordinator runs any required upstream specialists and records each handoff.
4. Inspect the run. Every empirical output must include an exact quote from its named source. Selecting a quote opens its original context. Mechanical matching establishes that the passage exists. The researcher evaluates whether it supports the interpretation.
5. In an automatic topic run the designer receives the provisional explanation and critique directly. A manually commissioned team run pauses after critique for your interpretation. Select a completed design to open a linked follow-up with its own source library.
6. Revisit the research question in the research journal as the phenomenon changes. The journal records the previous question, revision, and rationale. Each earlier run retains its original question and corpus.
7. Export a Markdown report or a JSON audit record. The audit includes the run’s corpus snapshot, model IDs, prompts, schema, outputs, citation validation, and researcher decisions. It contains the supplied source texts.

The full team reads the corpus in parallel where assignments are independent. The theorist consumes the scout, coder, and comparator outputs. The negative-case analyst tests the resulting explanation against the corpus. The designer receives the sampling plan, theory, critique, and any researcher review. Failed runs can resume from saved, validated outputs.

## Development

```sh
python -m unittest discover -s tests -v
```

Agent contracts and the five recommendations are in `contempqual/agents.py`. The orchestrator and handoffs are in `engine.py`, inference transport in `provider.py`, persistence in `store.py`, and the HTTP interface in `server.py`. The browser client and framework figure are in `contempqual/static/`.
