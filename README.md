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

To use OpenAI instead, unset `CQ_MODEL_URL`, supply `OPENAI_API_KEY` in the server environment, and set `CQ_MODEL=gpt-6.2-sol`. Source texts, study context, and relevant handoffs go to the configured inference provider. With no provider configured, the workspace still supports managing sources and viewing the framework.

The server binds to loopback by default and stores study records in `.data/workspace.sqlite3`. Use `--db` to choose a different location. Run one application process per database. The Research desk opens at the root URL. Creating a study starts a private session. Use **Sessions** to switch between sessions in the same browser.

Access depends on an HttpOnly session cookie shared by tabs in the same browser profile. SQLite stores its hash. Each request checks ownership before opening the session selected by the URL fragment and `X-CQ-Session` header. Access ends when the browser discards the cookie. Browsers that restore tabs may restore session cookies. Export reports and audits from **Journal** before ending the session.

## Deploy on Render

The included Render Blueprint defines a single Python web service running Waitress and a persistent 1 GB disk for SQLite. It selects the paid 512 MB web service. Model inference runs at the configured provider.

1. Push this project to the repository root. In the [Render Dashboard](https://dashboard.render.com/), choose **New → Blueprint**, connect the repository, and review the service and disk charges.
2. Supply a valid `OPENAI_API_KEY` in Render's environment prompt. The default hosted model is `gpt-6.2-sol`. For a different provider, configure a reachable HTTPS `CQ_MODEL_URL`, model alias, and provider credential before deploying.
3. Deploy. Render checks `/healthz`. Open the service’s HTTPS URL and choose a specialist in the left menu.
4. Add evidence and start the agent with the Run button. Completed agent outputs appear in the research journal. The database lives on the mounted disk across redeploys.

The upgrade preserves previous public and link-only sessions in SQLite. Those records have no verified owner, so the application excludes them from listings and access by ID.

## The research framework

The interactive figure maps the five recommendations in *Contemporary Qualitative Consumer Research: A Forward-Looking Agenda* to four research agents. Researcher judgment and transparent use of AI apply throughout the inquiry.

## Working on a study

Paste text or choose **Upload files** to preview one or more DOCX, TXT, MD or CSV files up to 5 MB each. Text files use UTF-8. Word files are sent to the application server for text extraction. Check the text before saving. **Add evidence** creates a private session automatically or uses the selected session. A title, question and source details are optional. Use **Sources** to edit the title and question later.

Each study supports up to 24 text sources and 18,000 source characters. Start any agent from the current sources or select an earlier result to use its original question, sources and findings.

Choose **Guided example** to practice with three synthetic interviews. You can visit the agents in any order.

- **Evidence Agent** requires a phenomenon. A research interest or question is optional. The agent compares sources, questions assumptions and identifies an empirical puzzle. Choose **Use in Analysis** or **Use in Abduction** to transfer it. **Explore potential sources** proposes a sampling plan.
- **Analysis Agent** supports exploration, coding and categorization, comparison, computational text analysis, Generative Grounded Theory (GGT), conversational analysis and researcher-defined approaches. Computational analysis shows the 20 most frequent case-folded words in the selected sources. **Use in Abduction** transfers one finding and its cited sources. Earlier induction results remain available in the journal.
- **Abduction Agent** revisits anomalies, defamiliarizes familiar practices and tries alternative casings. Keep theoretical perspectives open, request suggestions or specify one or more enabling theories. Choose divergence to explore rivals or convergence to combine mechanisms.
- **Study Design Agent** can start from a question alone. **Use in Study Design** carries the main question, a selected explanation, its cited sources and open issues into an editable plan. Select previous studies for context and choose changes to the phenomenon, perspective or method. Open the proposal to start a linked study.

Choose **What should I do next?** on a result to request one assessment of what the evidence supports, what remains unresolved and which move would help most. The first request uses one model call. Reopening the saved advice uses none. You choose when to run an agent.

Each agent drafts a result, checks it against its own skills and, if needed, revises it once and checks again. A run normally uses two or four model calls. A validation error allows one retry of that call. Select a quotation to verify its context. **Review needed** flags unresolved concerns. **Refine with feedback** starts a new round when you submit your instructions. The previous result stays in **Journal**, along with study history, reports and a JSON audit of prompts, responses and checks.

## Development

```sh
python -m unittest discover -s tests -v
```

Agent contracts and the five recommendations are in `contempqual/agents.py`. Agent execution and selected inputs are in `engine.py`, inference transport in `provider.py`, persistence in `store.py`, and the HTTP interface in `server.py`. The browser client and interactive framework are in `contempqual/static/`.
