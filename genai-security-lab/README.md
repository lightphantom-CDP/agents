# GenAI Security Lab (OWASP-style + Llama via Ollama)

Course UI: hands-on modules that call a **local Llama** model through [Ollama](https://ollama.com).

## Quick start

1. **Ollama** — install from [ollama.com](https://ollama.com) and ensure it is running (menu bar llama icon on Mac).
2. **Model** — in a terminal:

   ```bash
   ollama pull llama3.2
   ```

3. **Lab server** — from this folder:

   ```bash
   python3 serve_lab.py
   ```

4. Open **http://localhost:8765/** (course original) or **http://localhost:8765/index-leo.html** (**Leo Training AI** — same labs, your branding) — the top-right status should show **Ollama connected** (green).
5. In the sidebar, start with **Lab 0: Your First API Call** and click **Run**.

The proxy in `serve_lab.py` forwards `/ollama/*` to `http://127.0.0.1:11434`, so you do **not** need `OLLAMA_ORIGINS=*` when using this server.

## Original file location

If you downloaded the course asset separately, it also lives at:

`~/Downloads/index.html`

Related PDF on your machine: `~/Downloads/OWASP-GenAI-LLM-Top-10-2026-v1.0.pdf`

## Troubleshooting

| Symptom | Fix |
|--------|-----|
| Yellow “Ollama not running” | Launch Ollama; verify with `curl http://localhost:11434/api/tags` |
| Model errors | `ollama pull llama3.2` and pick **llama3.2** in the model dropdown |
| Opening `Downloads/index.html` directly | Use this folder + `serve_lab.py` instead (browser CORS blocks direct file/open to Ollama) |
