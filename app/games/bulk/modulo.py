# -*- coding: utf-8 -*-
"""Modulo: Bulk text files (traducao bruta de uma pasta com .txt/.csv/.srt ... - modulo de teste).
Mesma estrutura do modulo do SWTOR (veja app/games/swtor/modulo.py); extras opcionais usados so por este modulo:
  PROMPT, GENERICO   texto do prompt do modelo (nao e um jogo)
  o painel devolve 'comandos' (acoes dos botoes), 'rotulo_raiz' e 'sem_exe'."""
from . import nucleo as core
from .ui import montar_painel

ID = 'bulk'
NOME = 'Bulk text files (raw test)'
CONFIG_ARQ = 'ollama_config.json'      # fica em data/bulk/
PROMPT = 'a collection of plain text files (documents, subtitles, tables, notes)'
GENERICO = True
