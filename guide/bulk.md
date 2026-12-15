# Module: Bulk text files (raw test)

A simple module for testing: it translates **every text file in a folder** and writes a translated copy. Your original files are never touched.

## Supported files
`.txt .md .srt .vtt .log .ini .cfg .lrc .ass .ssa .rst .text` are translated line by line; `.csv` and `.tsv` are translated cell by cell. Subfolders are included. Files bigger than 20 MB are skipped.

Only lines or cells that contain letters are translated. Numbers, timestamps (such as the lines of an `.srt`), blank lines and URLs stay as they are, and each line keeps its indentation. Encoding: UTF-8 (with or without BOM) or Windows-1252 on input; the output is always UTF-8. Line endings (`\n` or `\r\n`) are kept.

## Steps
1. In the game list choose **Bulk text files (raw test)** (the tool restarts to switch module) and type or browse the **Input folder**.
2. Pick **Translate to**, the **Ollama address** and the **Model**, then **Refresh list** (same options as the other modules; a glossary per target language is available in **Edit translations...**).
3. Click **Import folder**. The text lines are stored in `data\bulk\texto_original` and `data\bulk\texto_traduzido`. Importing again after you change the folder keeps the translations of lines that did not change.
4. Click **Start / Continue** to translate. Use **Review...** and **Edit translations...** as in the other modules.
5. Click **Write translated files**. The translated copy is written to `data\bulk\saida\<folder name>`; **Open output folder** opens it. Lines not translated yet stay as in the original.
