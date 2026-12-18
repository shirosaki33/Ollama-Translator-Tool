# -*- coding: utf-8 -*-
"""Painel do modulo Bulk text files: pasta de entrada -> importar -> traduzir -> escrever a pasta traduzida."""
import os, collections


def montar_painel(tk, ttk, topo, base, salvo, ordem, pad):
    from . import nucleo as core_
    v = dict(repack_para=tk.StringVar(value='-'), ingles_resto=tk.BooleanVar(value=False),
             cats_sel=collections.OrderedDict([('texto', tk.BooleanVar(value=True))]))
    w = {}
    ttk.Label(topo, justify='left', text='Translates every text file of the folder above (%s).\n'
              'Each non-empty line (or CSV/TSV cell) with letters is translated; numbers, timestamps and blank lines stay as they are.\n'
              'Output goes to data\\bulk\\saida\\<folder name>; your original files are never touched.' % ' '.join(core_.EXTENSOES)
              ).pack(anchor='w', **pad)
    if salvo.get('_extras'): salvo['_extras'](topo)       # opcoes comuns a todos os modulos (glossario automatico, consistencia)
    w['lpend'] = ttk.Label(topo, text='Pending: ...'); w['lpend'].pack(anchor='w', **pad)
    fb = ttk.Frame(topo); fb.pack(fill='x', **pad)
    def botao(texto, col, lin=0):
        b = ttk.Button(fb, text=texto); b.grid(row=lin, column=col, padx=3, pady=3, sticky='ew'); return b
    for col in range(3): fb.columnconfigure(col, weight=1, uniform='botoes')
    w['bt_ini'] = botao('Start / Continue', 0)
    w['bt_par'] = botao('Stop', 1); w['bt_par'].state(['disabled'])
    w['bt_rev'] = botao('Review...', 0, 1)
    w['bt_edt'] = botao('Edit translations...', 2, 1)
    w['bt_pausa'] = botao('Pause review', 1, 1); w['bt_pausa'].state(['disabled'])      # pausa/retoma o Review (feito em ponte_ollama)
    w['atualizar_idioma'] = lambda: None
    for col in range(3): base.columnconfigure(col, weight=1)
    def botao_jogo(texto, col):
        b = ttk.Button(base, text=texto); b.grid(row=0, column=col, padx=3, sticky='ew'); return b
    w['bt_unp'] = botao_jogo('Import folder', 0)
    w['bt_rep'] = botao_jogo('Write translated files', 1)
    w['bt_btr'] = botao_jogo('Open output folder', 2)
    for k in ('bt_all', 'bt_bak', 'bt_res', 'bt_mod'):      # botoes do SWTOR que este modulo nao usa (ficam escondidos)
        w[k] = ttk.Button(base, text=k)

    def importar(c):
        c['passo']('Import folder', lambda p: core_.desempacotar(log=c['log'], prog=p))

    def escrever(c):
        c['passo']('Write translated files', lambda p: core_.empacotar(log=c['log'], prog=p))

    def abrir(c):
        pasta = core_.SAIDA
        if not os.path.isdir(pasta):
            c['messagebox'].showinfo('Open output folder', 'Nothing written yet. Click "Write translated files" first.'); return
        try: os.startfile(pasta)
        except AttributeError: c['log']('Output folder: %s' % pasta)

    return dict(vars=v, widgets=w, comandos=dict(bt_unp=importar, bt_rep=escrever, bt_btr=abrir),
                rotulo_raiz='Input folder (text files):', sem_exe=True)
