# Predicto Chat

A separate, local-first chat app alongside the existing exam evaluator. It has a responsive interface, streaming text, three styles, stop/regenerate, copy, dark/light themes, and browser-only history (with opt-out, delete and export).

It supports ordinary sensitive and controversial discussions without gratuitous refusals. It is not a guarantee of unrestricted answers: the baseline system instruction excludes serious harm, exploitation and illegal abuse, and the connected model has its own behavior.

## Run locally — no paid API required

Use Python 3.11+ on a computer and install [Ollama](https://ollama.com/download). From the repository root:

```sh
python -m venv chatbot/.venv
# macOS/Linux:
source chatbot/.venv/bin/activate
# Windows PowerShell instead: chatbot\.venv\Scripts\Activate.ps1
pip install -r chatbot/requirements.txt
ollama pull qwen3:4b
# Ensure Ollama is running (on Linux, start with ollama serve if needed).
python -m uvicorn chatbot.server:app --host 127.0.0.1 --port 8000
```

Open http://127.0.0.1:8000. Ollama's [Qwen3 4B](https://ollama.com/library/qwen3:4b) is about 2.5 GB to download and is published under Apache 2.0. Actual memory use is higher than the file size and depends on context, runtime and hardware; 8 GB system RAM is a starting point for testing, not a performance guarantee. CPU-only inference can be slow. A smaller model (e.g. qwen3:1.7b) can reduce compute requirements. No model files are included.

## Configuration

The defaults work with Ollama's [OpenAI-compatible API](https://docs.ollama.com/api/openai-chat-completions). For custom configuration, copy `.env.example` to `chatbot/.env` and restart the server. Environment values override that file.

| Setting | Purpose |
|---|---|
| CHAT_BASE_URL | OpenAI-compatible API base including /v1; defaults to loopback Ollama |
| CHAT_MODEL | Installed model name (available on the endpoint) |
| CHAT_API_KEY | Optional provider secret, stored only server-side |
| CHAT_SYSTEM_NOTE | Operator's additional tone and task preferences, subject to baseline safeguards |
| CHAT_ALLOWED_HOSTS | Hosts accepted by the app; default loopback only |

A compatible vLLM server may be configured on loopback. A remote server must use HTTPS and may charge for inference; the UI identifies it as remote because prompts will leave the local computer. Check model/provider license and restrictions before deployment. Never commit the .env file.

## Privacy and deployment

By default the web server binds to loopback only. There is no analytics, cloud database, or app-level server conversation logging. Requests send the recent conversation and style to the configured model; the model runtime may have its own logs. History is saved in browser localStorage only; turn off saving to remove persisted history and keep it only in the current tab. Clear/delete removes app history, not external copies, exported files, browser backups, or provider logs. Browser storage is not encrypted by this app.

This is a single-user local MVP, not a public service. For remote access, run behind an authenticated HTTPS reverse proxy or private VPN, restrict hosts, preserve the original Host and scheme, disable proxy buffering for streamed responses and enforce production ingress/rate limits. Do not expose Ollama or the chatbot directly to the internet. The app has a per-process global rate/concurrency limit and rejects cross-origin browser requests; it is not a substitute for authentication or enterprise moderation. Public hosting may cost money.

## Test

From the repository root:

```sh
python -m unittest discover -s chatbot/tests -v
python -m compileall -q chatbot
node --check chatbot/static/chat.js
```

Backend tests use a mock OpenAI-compatible streaming model endpoint so they require no download or paid keys. Test actual inference on your machine with an installed model. The server forwards messages as text (not HTML), has size limits, streaming and request timeouts, and returns safe errors rather than upstream response bodies.

Optional browser smoke test (uses fake replies, not a real model):

```sh
pip install playwright
playwright install chromium
python -m chatbot.tests.browser_smoke
```

Set `CHROMIUM_PATH` if using a separately installed Chromium binary.
