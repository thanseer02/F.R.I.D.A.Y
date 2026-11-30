# Friday — Local AI Assistant

Friday is a lightweight, event-driven, cross-platform (macOS & Windows) local AI assistant powered by Ollama and modular plugins.

---

## Features (Phase 1)

- **Streaming local LLM chat** (`ollama`, configurable `keep_alive`, default `2m`)
- **Hybrid routing (`CHAT` vs `SEARCH`)**: rule-based keywords first, short `YES/NO` LLM fallback only when unsure
- **Grounded web search**: DuckDuckGo (`ddgs`), parallel page fetch (`httpx`, `8 s` timeout, `1 MB` cap), extraction (`trafilatura`, `1500` chars), snippet fallback, and inline `[1]` citations
- **Follow-up query rewriting & token-budgeted history**: keeps system prompt + drops oldest turns within `num_ctx = 4096`
- **10-minute LRU search cache** & graceful offline error handling
- **Cross-platform paths & legacy migration**: stores config/data/logs under `platformdirs` (`friday`) and migrates legacy `assistant` folders once without deleting or overwriting existing files

---

## Setup & Reinstall

### macOS (`zsh` / `bash`)
```bash
cd assistant
python3.11 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
```

### Windows (`PowerShell`)
```powershell
cd assistant
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
```

Pull the default small model in Ollama:
```bash
ollama pull llama3.2:3b
```

---

## Usage

```bash
friday chat
```

*(Temporary deprecated alias: `assistant chat` prints a deprecation warning and forwards to `friday chat`.)*

---

## Configuration

Default settings live in [config/default.toml](config/default.toml). You can override settings in your OS user config directory (`friday/config.toml` via `platformdirs`), for example:

```toml
[persona]
name = "Friday"

[plugins.llm.ollama]
model = "llama3.2:3b"
keep_alive = "2m"
```

---

## Running Tests

```bash
pytest
```
