# Friday

Friday is a lightweight, local AI assistant for your terminal.
It supports conversational chat with history and grounded web search.
All inference runs locally on your machine using Ollama.

---

## Requirements

- Python 3.11 or newer
- Ollama installed locally
- 8 GB RAM minimum (16 GB recommended)
- Internet connection (only required when a query triggers web search)

---

## Install

### macOS

1. Install Python 3.11+ (from [python.org](https://www.python.org/downloads/) or Homebrew):

```bash
brew install python@3.11
```

2. Install Ollama (from [ollama.com/download](https://ollama.com/download) or Homebrew), start it, and pull the default model:

```bash
brew install ollama
ollama serve
```

In a new terminal window, pull the 3B Q4 model:

```bash
ollama pull llama3.2:3b
```

3. Create and activate a virtual environment, then install Friday:

```bash
cd assistant
python3.11 -m venv .venv
source .venv/bin/activate
pip install -e .
```

### Windows

1. Install Python 3.11+ from [python.org](https://www.python.org/downloads/) (check **Add python.exe to PATH** during installation).

2. Install Ollama from [ollama.com/download](https://ollama.com/download), open it, and pull the default model in PowerShell:

```powershell
ollama pull llama3.2:3b
```

3. If PowerShell blocks activation scripts, allow local scripts for your user once:

```powershell
Set-ExecutionPolicy -ExecutionPolicy RemoteSigned -Scope CurrentUser
```

4. Create and activate a virtual environment, then install Friday:

```powershell
cd assistant
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e .
```

---

## Run

Start an interactive CLI chat session:

```bash
friday chat
```

Launch the native floating desktop character and chat panel (requires `pip install -e ".[desktop]"`):

```bash
friday desktop
```

Restart the running desktop app in a single command (stops any existing instance and relaunches):

```bash
friday restart
```

Inspect all expressive character poses in a debug gallery window:

```bash
friday desktop --poses
```

Optional login autostart (off by default):

```bash
friday desktop --install-autostart
friday desktop --remove-autostart
```

Start CLI chat with per-reply timing, tokens per second, RAM usage, and error details:

```bash
friday chat --debug
```

Check Friday and Ollama resource usage once:

```bash
friday stats
```

### Desktop Controls

- **Left-click character:** Open or close the compact `300x380` chat panel (resizable `260x300`..`480x640`, or double-click header for Mini mode `300x48`).
- **Drag character:** Move anywhere on screen (position is remembered per monitor).
- **Double-click character:** Start a new chat.
- **Right-click character:** Open menu (`New chat`, `Search on/off`, `Always on top`, `Hide`, `Quit`).
- **Tray / menu-bar icon:** `Show / Hide`, `New chat`, `Quit`.
- **Keyboard in panel:** `Enter` to send, `Shift+Enter` for a new line, `Esc` to close.

*(Note: `assistant chat` and `friday ui` are deprecated aliases.)*

---

## Configuration

Default settings are stored in [config/default.toml](config/default.toml).
To customize Friday, create a `config.toml` file in your OS user configuration folder:

- **macOS:** `~/Library/Application Support/friday/config.toml`
- **Windows:** `%LOCALAPPDATA%\friday\config.toml`

You can print the exact path on your machine with:

```bash
python -c "from friday.platform.paths import get_app_paths; print(get_app_paths().user_config_file)"
```

On first run, if an older `assistant` config or data folder exists, Friday copies its files once without deleting the old folder or overwriting existing files.

### Key Options

Example `config.toml` overrides:

```toml
[persona]
name = "Friday"
address_names = ["boss", "sir", "tans"]
address_mode = "random_no_repeat"
address_frequency = "often"

[llm]
keep_alive = "2m"
num_ctx = 4096

[plugins.llm.ollama]
model = "llama3.2:3b"
host = "http://localhost:11434"
temperature = 0.7

[search]
provider = "ddg"
max_results = 3
page_chars = 1500
timeout = 8.0
cache_ttl = 600

[router]
use_llm_fallback = false

[desktop]
character_size = 96
always_on_top = true
start_position = "bottom-right"
sleep_after_seconds = 120
reduce_motion = "auto"
theme = "system"
greet_on_start = true
autostart = false

[desktop.character]
expressions = true
hands = true
cursor_follow = true
gesture_while_talking = true
mouth_sync = true
reduce_motion = false

[desktop.panel]
width = 300
height = 380
font_size = 12
scale = 1.0
mini_mode = false
auto_mini = false
opacity = 1.0

[stats]
enabled = true
interval_seconds = 2
history_samples = 60
high_memory_percent = 90

[wellness]
enabled = true
active_start = "09:00"
active_end = "22:00"
quiet_start = "22:30"
quiet_end = "08:30"
water_goal = 8
jitter_minutes = 5
snooze_minutes = 10
os_notifications = true
sound = false
eye_rest = false
daily_summary = true

[memory]
enabled = true
max_retrieved = 3
token_budget = 250
extract_on_exit = true
min_score = 0.3

[tasks]
enabled = true
default_list = "Inbox"
remind_before_minutes = 0

[briefing]
enabled = true
city = ""
units = "metric"
news_topics = ["technology", "world"]
use_llm_polish = false
auto_show = false
```

- `model` — Ollama model tag (default `llama3.2:3b`, suited for 8 GB RAM).
- `keep_alive` — How long Ollama keeps the model in memory after a reply (default `"2m"`).
- `num_ctx` — Context window size in tokens (default `4096`).
- `search.*` — Controls DuckDuckGo result count (`max_results`), page text limit (`page_chars`), HTTP timeout (`timeout`), and cache lifetime in seconds (`cache_ttl`).
- `router.use_llm_fallback` — Keeps routing fast and rule-based when `false` (default).
- `wellness.*` — Local hydration & break reminders using one single-shot timer (no LLM calls, no background service). Customize tips optionally in `<data_dir>/tips_user.json`. Right-click Friday -> **Wellness** to log water, view the 7-day chart, pause/DND, or chat commands like `"Remind me to stretch every 45 minutes"` and `"Pause reminders for 2 hours"`.
- `memory.*` — Local SQLite + FTS5 long-term memory stored in `<data_dir>/friday_memory.db` (zero embeddings, zero background service). Explicit commands (`"remember that ..."`, `"forget ..."`, `"what do you remember about me?"`) are rule-based with no LLM call; exit extraction runs one JSON extraction pass when a non-trivial session exits; secrets (passwords, API keys, card numbers, IDs) are blocked and unsolicited health/financial details are filtered out. Click the bookmark **Memory** icon or right-click panel -> **Memory** to search, add, edit, export JSON, toggle, or delete all memories.
- `tasks.*` — Local SQLite tasks and FTS5-indexed notes stored in `<data_dir>/friday_tasks.db` (`default_list = "Inbox"`, `remind_before_minutes = 0`). Natural rule-based chat commands (`"add milk to my list"`, `"todo: call the bank tomorrow 5 pm"`, `"note: ... #tag"`, `"show my tasks"`, `"what's due today"`, `"mark 3 done"`, `"delete task 2"`, `"search notes for bank"`) require zero LLM calls, due tasks schedule via the existing single reminders scheduler (no second timer), and notes only enter the LLM prompt when explicitly asked (`"summarize my notes about X"`). Use the checklist icon or greeting chip to manage, check off, snooze, search, or export Markdown/JSON.
- `briefing.*` — On-demand daily briefing (`city`, `units`, `news_topics`, `use_llm_polish = false`, `auto_show = false`) combining Open-Meteo weather (geocode cached once, no IP lookup), DuckDuckGo news headlines (`ddgs.news`), due tasks/reminders, and a daily wellness tip cached per day and per 30-min section in `<data_dir>/briefing_cache.json`. Supports chat commands (`"briefing"`, `"weather"`, `"weather in <city>"`, `"news"`, `"headlines about <topic>"`), offline stale fallback, **Refresh**, and **Skip today**.

---

## Resource Usage

### Expected RAM and CPU

| Component | Idle RAM | Active RAM | Idle CPU | Active CPU |
| :--- | :--- | :--- | :--- | :--- |
| Friday CLI (`python`) | ~35–50 MB | ~50–120 MB | ~0% | Low (network/parsing) |
| Friday Desktop (before Character-2 / Panel-Compact) | ~80–130 MB (< 150 MB) | ~100–145 MB (< 150 MB) | < 1% (no idle timers) | Low (<= 30 FPS active only) |
| Friday Desktop (Character-2 + Compact Panel 300x380 / Mini 300x48) | ~79–130 MB (< 150 MB) | ~98–142 MB (< 150 MB) | < 1% (single-shot blink/glance/sleep only) | < 8% of 1 core (<= 30 FPS active gestures) |
| Friday Desktop + Wellness (10 reminders) | ~82–132 MB (< 150 MB) | ~102–145 MB (< 150 MB) | ~0% (1 single-shot QTimer) | Low (card popup / SQLite on action) |
| Friday Desktop + Memory (10,000 SQLite FTS5 rows) | ~82–132 MB (2.21 MB DB) | ~102–145 MB | ~0% (closed until queried) | 0.17 ms median FTS5 query |
| Friday Desktop + Tasks/Notes (500 tasks + 200 notes) | 158.8 MB RSS offscreen Qt (132.0 KB DB) | ~160 MB | 0.01% (single scheduler timer) | 1.21 ms SQLite + FTS5 query |
| Friday Desktop + Daily Briefing (on-demand) | 124.2 MB | 124.8 MB (fetch+render) | 0.00% (no background timers) | 5.92% during 41 ms fetch |
| Friday Core + FocusGuard + Skills + ReminderState (idle) | 14.7 MB | — | 0.1% (zero polling) | Low (on-demand only) |
| Friday Desktop (stats card open, 2s sample) | ~85–135 MB (< 150 MB) | ~105–145 MB (< 150 MB) | < 1% (1 psutil pass / 2s) | Low |
| Ollama (`llama3.2:3b` Q4) | 0 MB (after `keep_alive`) | ~2.0–2.5 GB | ~0% | High during token generation |

### How to Measure

Check both Friday and Ollama in one command:

```bash
friday stats
```

Check loaded Ollama models directly:

```bash
ollama ps
```

**macOS:**

```bash
top -pid $(pgrep -f "friday")
```

Or open **Activity Monitor** and filter for `friday` and `ollama`.

**Windows (PowerShell):**

```powershell
Get-Process | Where-Object { $_.ProcessName -match "python|friday|ollama" } | Select-Object ProcessName, Id, CPU, @{Name="RAM_MB";Expression={[math]::Round($_.WorkingSet64 / 1MB, 1)}}
```

### Tips to Reduce RAM

- Lower `keep_alive` in `[llm]` (e.g., `keep_alive = "30s"` or `"0"`) so Ollama unloads model weights sooner.
- Lower `num_ctx` in `[llm]` (e.g., `num_ctx = 2048`) to shrink KV-cache memory usage.
- Use a smaller quantized model in `[plugins.llm.ollama]` (e.g., `llama3.2:1b`).

---

## Running the Tests

Install dev dependencies and run `pytest`:

### macOS

```bash
cd assistant
source .venv/bin/activate
pip install -e ".[desktop,dev]"
QT_QPA_PLATFORM=offscreen pytest
```

### Windows (PowerShell)

```powershell
cd assistant
.\.venv\Scripts\Activate.ps1
pip install -e ".[desktop,dev]"
$env:QT_QPA_PLATFORM="offscreen"
pytest
```

---

## Troubleshooting

**Ollama not running**
- Symptom: `friday stats` prints `Ollama: not reachable` or replies fail.
- Fix: Start Ollama (`ollama serve` on macOS, or launch the Ollama desktop app on Windows and macOS).

**Model not pulled**
- Symptom: Ollama returns a model-not-found error during chat.
- Fix: Pull the configured model:
  ```bash
  ollama pull llama3.2:3b
  ```

**`friday: command not found`**
- Symptom: Shell cannot find `friday`.
- Fix: Ensure your virtual environment is activated (`source .venv/bin/activate` on macOS, `.\.venv\Scripts\Activate.ps1` on Windows) and `pip install -e .` completed without errors.

**Web search failing**
- Symptom: Search prints `Web search failed` and falls back to local model knowledge.
- Fix: Check your internet connection. Run `friday chat --debug` to print the exact exception type and message. DuckDuckGo rate limits and timeouts are retried once automatically.

**PowerShell script blocked on Windows**
- Symptom: `Activate.ps1 cannot be loaded because running scripts is disabled on this system`.
- Fix: Run once in PowerShell:
  ```powershell
  Set-ExecutionPolicy -ExecutionPolicy RemoteSigned -Scope CurrentUser
  ```

---

## Packaging & Distribution

Build standalone desktop packages (no Python install required on target machines):

**macOS (`.app` + `.dmg`)**
```bash
cd assistant
pip install pyinstaller
chmod +x packaging/macos/build.sh
./packaging/macos/build.sh
```
- **Unsigned Gatekeeper note:** If macOS blocks the unsigned `.app`, right-click `Friday.app` in Applications and choose **Open** -> **Open** once. Optional `codesign` & `xcrun notarytool` commands are printed by `build.sh`.

**Windows (`Friday.exe` + Inno Setup installer)**
```powershell
cd assistant
pip install pyinstaller
.\packaging\windows\build.ps1
```
- **Unsigned SmartScreen note:** On first launch of an unsigned build, click **More info** -> **Run anyway**.

### Uninstall & Data Locations
- **macOS:** Drag `Friday.app` from `/Applications` to Trash, and optionally remove:
  - Config: `~/Library/Application Support/friday/`
  - Data & Logs: `~/Library/Application Support/friday/` (`friday_memory.db`, `friday_tasks.db`, `friday_wellness.db`, `logs/`)
  - Autostart: `~/Library/LaunchAgents/com.friday.assistant.plist`
- **Windows:** Run **Uninstall Friday** from the Start Menu (or Settings -> Apps), which removes `%LOCALAPPDATA%\Programs\Friday` and the `HKCU\Software\Microsoft\Windows\CurrentVersion\Run\Friday` autostart entry. Optionally delete `%LOCALAPPDATA%\friday\`.

---

## Project Structure

```text
assistant/
├── config/                   # Default TOML configuration shipped with Friday
├── src/friday/               # Main Python package source code
│   ├── cli/                  # Typer CLI commands (`friday chat`, `friday stats`, `friday desktop`)
│   ├── core/                 # Config, logging, registry, router, cache, stats, reminders, lifecycle
│   ├── desktop/              # Native PySide6 floating character, panel, bubble, tray, animator
│   ├── interfaces/           # Abstract plugin interfaces (LLM, Search, Tool)
│   ├── platform/             # OS-specific paths, migration, and process helpers
│   └── plugins/              # Concrete LLM and search plugin implementations
├── tests/                    # Automated pytest unit and integration tests
├── pyproject.toml            # Package metadata, dependencies, and CLI entry points
└── README.md                 # Project setup, usage, and documentation
```

---

## Roadmap

- **Phase 1: Chat + Web Search** — Done (streaming Ollama chat, history trimming, DuckDuckGo search, citations, resource monitoring).
- **Phase 2: Memory** — Planned (persistent local SQLite memory store and recall).
- **Phase 3: Tools** — Planned (sandboxed local tools behind the `Tool` interface).
- **Phase 4: Agent & Packaging** — Planned (multi-step tool use and standalone distribution).

Voice (STT/TTS) and an always-on background service are not planned.
