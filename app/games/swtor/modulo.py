# -*- coding: utf-8 -*-
"""Modulo do jogo: Star Wars: The Old Republic.

Todo modulo de jogo e uma pasta em app/games/<id>/ com um modulo.py que expoe:
  ID, NOME      identificador e nome mostrado na tela
  montar_painel(tk, ttk, topo, base, salvo, ordem, pad)
                O painel de opcoes do jogo na interface (abaixo do seletor de jogo)
  CONFIG_ARQ    nome do arquivo de configuracao da interface (na pasta da ferramenta)
  core          o "nucleo do jogo": um modulo com a mesma interface de app/games/swtor/nucleo.py:
                  constantes  TOOL, AQUI (pasta de dados do jogo), ORIG, TRAD, CURTO, DADOS, MANIFESTO, CAT_NOMES, TORS, RE_MARC, PonteErro
                  textos      esc, unesc, ler_traducoes, ler_curtas
                  jogo        resolver_raiz, definir_raiz (pasta do jogo ou .exe), garantir_backup, desempacotar, empacotar, restaurar, caminho_tor
                  (as funcoes de baixo nivel do formato dos arquivos ficam dentro do modulo)
A interface (ponte_ollama.py) e o editor so falam com o jogo por esse "core"."""
from . import nucleo as core
from .ui import montar_painel      # painel da interface (partes a traduzir, botoes, Repack to ...)

ID = 'swtor'
NOME = 'Star Wars: The Old Republic'
CONFIG_ARQ = 'ollama_config.json'      # fica em data/swtor/
