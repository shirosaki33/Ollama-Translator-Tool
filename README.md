# Translator tool with Ollama

A Windows desktop tool (Python + Tkinter) that translates a game's text with **local Ollama models** and puts the translation back into the game files. The text is unpacked from the game, translated line by line, reviewed, and written back, with no size limit on the translated text.

Game support is modular (`app/games/<game>/`). The first module is **Star Wars: The Old Republic (SWTOR)**; the tool starts with no game selected and activates the module you pick in the list.

> **Warning.** Changing a game's files can break its terms of service and may get an account banned. Use it at your own risk, and only with a game you own. This project is not affiliated with EA/BioWare or Lucasfilm. It contains no game text or game files. Never share your `launcher.settings`.

## Requirements
- Windows, Python 3.9+ (tick "Add Python to PATH" when installing)
- [Ollama](https://ollama.com) with at least one model installed (for example `ollama pull qwen3:14b`)
- `zstandard` (the launcher installs it for you the first time)

## Starting
Double-click `Translator tool.bat` (or run `python start.py`). Your work goes into a `data` folder created next to the tool. It is git-ignored; keep a backup of it.

## How to use (SWTOR)
1. **Select game from list** and choose Star Wars: The Old Republic. Point the tool at the game folder (the one that contains `Assets`).
2. Pick **Translate to** (any language; Brazilian Portuguese has a ready glossary). The **Repack to** language is detected from the game folder: the tool writes the translation over the text file of the language you have installed (English, French or German).
3. Choose the **Ollama address** (default `127.0.0.1:11434`) and the **Model**, then click **Refresh list**. Extra PCs running Ollama on your network can be added and enabled at any time to split the work.
4. Choose which parts to translate (conversations, quests, codex, items, abilities, NPCs, achievements, general).
5. Click **Backup original** (copies the game text file to `.backup`; it is renewed automatically after a game update), then **Unpack game text**.
6. Click **Translate**. Progress is saved continuously; stop and resume whenever you want. Lines that fail validation (changed tags/placeholders, empty, wrong length) are retried and listed in `data\<game>\dados\ollama_falhas.txt`.
7. **Review** (optional). Modes: *Full review* re-reads every translation with the model; *Glossary fix* changes only glossary terms and keeps the rest of the sentence; *Glossary check only* lists problems and changes nothing. *Use Think* is available for models that support reasoning.
8. **Edit translations** opens an editor for manual fixes; **Edit glossary...** edits the glossary of the current target language (`app/games/swtor/glossarios/<Language>.txt`, one `English = Translation` per line, created automatically for new languages).
9. Close the game, its launcher and Steam, then click **Repack**. Start the game and check the result. **Restore original** puts the original file back.

### Other buttons
- **Check game update**: after the game is updated by its launcher/Steam, brings the new text in, keeps your translations (matched by the English text) and translates only what is new.
- **Export translation (.zip)**: builds a zip with only the translated game file, ready to extract into the game folder; it does not touch the game.
- **Modify translation zip...**: loads such a zip back into the tool so you can keep editing without starting over.
- Ollama models are unloaded from memory when a task ends and when the window is closed.

## Adding a game
Create `app/games/<name>/` with `modulo.py`, a core (`nucleo.py`) and a UI panel (`ui.py`), following the SWTOR module.

## License
GPL-3.0, see [LICENSE](LICENSE).
