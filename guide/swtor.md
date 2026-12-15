# Module: Star Wars: The Old Republic

Translates the game's text with Ollama and writes it back into the game's text file (`Assets/swtor_<language>_global_1.tor`). The translated text can be longer than the original.

> **Warning.** Changing game files can break the game's terms of service and may get your account banned. Use at your own risk. Never share your `launcher.settings`. This project is not affiliated with EA/BioWare or Lucasfilm.

## Steps
1. In the game list choose **Star Wars: The Old Republic**. Point the tool at the game folder (the one that contains `Assets`).
2. Pick **Translate to** (any language; Brazilian Portuguese has a ready glossary). The **Repack to** language is detected from the game folder: the tool writes over the text file of the language you have installed (English, French or German).
3. Set the **Ollama address** (default `127.0.0.1:11434`) and the **Model**, then click **Refresh list**. Extra PCs running Ollama can be added and enabled at any time to split the work.
4. Choose the parts to translate: dialogues, missions, items, abilities, codex, achievements, general / UI, NPCs.
   **Keep names in English** (abilities, items, achievements, codex): only the descriptions are translated and the names stay as in the game. It is applied at Unpack, Check game update and Repack, so it also works on text you already translated.
5. Click **Backup original** (copies the game text file to `.backup`; it is renewed automatically after a game update), then **Unpack game text**.
6. Click **Start / Continue**. Progress is saved continuously; stop and resume whenever you want. Lines that fail validation are retried and listed in `data\swtor\dados\ollama_falhas.txt`.
7. **Review...** (optional):
   - *Full review*: the model re-reads every translation and improves the whole sentence.
   - *Glossary fix*: the model only corrects glossary terms and keeps the rest of the sentence.
   - *Glossary check only*: lists the lines that break the glossary and changes nothing.
8. **Edit translations...** opens the editor for manual fixes; **Edit glossary...** edits the glossary of the current target language (`app/games/swtor/glossarios/<Language>.txt`, one `English = Translation` per line; created automatically for new languages).
9. Close the game, its launcher and Steam, then click **Repack game files (translated)**. Start the game and check. **Restore original** puts the original file back.

## Other buttons
- **Check game update**: after the game is updated by its launcher or Steam, brings the new text in, keeps your translations (matched by the English text) and translates only what is new. Run **Backup original** first.
- **Export translation (.zip)**: builds a zip with only the translated game file, ready to extract into the game folder. It does not touch the game.
- **Modify translation zip...**: loads such a zip back into the tool so you can keep editing without starting over.
