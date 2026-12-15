# -*- coding: utf-8 -*-
"""Lista os modulos de jogo (pasta app/games/<id>/modulo.py) e diz qual esta ativo.
O jogo ativo fica em data/active_game.txt (padrao: swtor). Para adicionar um jogo, crie app/games/<id>/ com um modulo.py
(veja app/games/swtor/modulo.py) e ele aparece na lista da tela."""
import os, sys, importlib

APP = os.path.dirname(os.path.abspath(__file__))
TOOL = os.path.abspath(os.environ.get('TRANSLATOR_TOOL') or os.path.dirname(APP))
ARQ_ATIVO = os.path.join(TOOL, 'data', 'active_game.txt')
PADRAO = 'swtor'


def ids():
    pasta = os.path.join(APP, 'games')
    try:
        return sorted(d for d in os.listdir(pasta)
                      if not d.startswith(('_', '.')) and os.path.isfile(os.path.join(pasta, d, 'modulo.py')))
    except OSError:
        return [PADRAO]


def carregar(jid):
    if APP not in sys.path:
        sys.path.insert(0, APP)
    return importlib.import_module('games.%s.modulo' % jid)


def ativo_id():
    try:
        with open(ARQ_ATIVO, 'r', encoding='utf-8') as f:
            j = f.read().strip()
        if j in ids():
            return j
    except OSError:
        pass
    return PADRAO


def ativo():
    return carregar(ativo_id())


def definir(jid):
    os.makedirs(os.path.dirname(ARQ_ATIVO), exist_ok=True)
    with open(ARQ_ATIVO, 'w', encoding='utf-8') as f:
        f.write(jid)


def lista():
    """[(id, nome)] de todos os modulos que carregam sem erro."""
    r = []
    for j in ids():
        try:
            r.append((j, carregar(j).NOME))
        except Exception:
            pass
    return r or [(PADRAO, 'Star Wars: The Old Republic')]
