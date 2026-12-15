# -*- coding: utf-8 -*-
"""Atalho de compatibilidade: 'import ponte_core as core' entrega o nucleo do jogo ATIVO (veja ponte_jogos.py).
Os scripts (.bat de scripts, ponte_unpack, ponte_repack, ponte_update, editor) continuam funcionando sem mudanca."""
import sys
sys.path.insert(0, __import__('os').path.dirname(__import__('os').path.abspath(__file__)))
import ponte_jogos
sys.modules[__name__] = ponte_jogos.ativo().core
