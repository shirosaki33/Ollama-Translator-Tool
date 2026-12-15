# -*- coding: utf-8 -*-
"""Translator tool - starts the translation interface. Run 'Translator tool.bat' or: python start.py"""
import os, sys, runpy

TOOL = os.path.dirname(os.path.abspath(__file__))
os.environ['TRANSLATOR_TOOL'] = TOOL
APP = os.path.join(TOOL, 'app')
sys.path.insert(0, APP)

if __name__ == '__main__':
    sys.argv[0] = os.path.join(APP, 'ponte_ollama.py')
    runpy.run_path(sys.argv[0], run_name='__main__')
