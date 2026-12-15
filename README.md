# Translator tool with Ollama

A Windows desktop tool (Python + Tkinter) that translates text with **local [Ollama](https://ollama.com) models**. It unpacks the text, translates it line by line, lets you review and edit the result, and writes it back. You can add extra PCs on your network running Ollama to split the work.

Everything game-specific lives in a **module** (`app/games/<module>/`); the tool starts with no module selected and you pick one from the list.

| Module | What it does | Guide |
|---|---|---|
| Star Wars: The Old Republic | Translates the game's text files and writes them back into the game | [guide/swtor.md](guide/swtor.md) |
| Bulk text files (raw test) | Translates a folder of `.txt` / `.csv` / `.srt` ... files and writes a translated copy | [guide/bulk.md](guide/bulk.md) |

## Features
- Local Ollama models, with optional extra PCs that can be switched on or off while a task runs
- Validation of every translated line (placeholders and tags, line breaks, empty or cut-off text) with automatic retries
- Review pass with the model (full review or glossary-only fix), optional *Think* mode
- Manual editor and a glossary per target language
- Models are unloaded from memory when a task ends and when the window is closed

## Requirements
- Windows, Python 3.9+ (tick "Add Python to PATH" when installing)
- Ollama with at least one model installed (for example `ollama pull qwen3:14b`)
- `zstandard` (the launcher installs it for you the first time)

## Starting
Double-click `Translator tool.bat` (or run `python start.py`). Your work goes into a `data` folder next to the tool (git-ignored; keep a backup of it).

## Notes
Changing a game's files can break its terms of service and may get an account banned; use the game modules at your own risk and only with games you own. This project is not affiliated with any game publisher and contains no game text or game files.

## Adding a module
Create `app/games/<name>/` with `modulo.py`, a core (`nucleo.py`) and a UI panel (`ui.py`), following the existing modules.

## License
GPL-3.0, see [LICENSE](LICENSE).
