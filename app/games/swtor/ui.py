# -*- coding: utf-8 -*-
"""Painel do SWTOR na interface: tudo que fica abaixo da lista de PCs/jogo e e especifico deste jogo
(partes a traduzir, pendencias, botoes de acao, 'Repack to' e os botoes de arquivos do jogo).
A interface chama montar_painel() e liga os comandos nos botoes devolvidos."""
import collections

ROT_CAT = dict(conversas='Dialogues', missoes='Missions', itens='Items', habilidades='Abilities', codex='Codex',
               conquistas='Achievements', geral='General / UI', npcs='NPCs')


def montar_painel(tk, ttk, topo, base, salvo, ordem, pad):
    """topo: frame abaixo do seletor de jogo. base: frame embaixo da caixa de informacao.
    Retorna dict(vars=..., widgets=...) com o que a interface precisa."""
    v = dict(
        repack_para=tk.StringVar(value=salvo.get('repack_para', 'en-us')),
        ingles_resto=tk.BooleanVar(value=bool(salvo.get('ingles_resto', False))),
        cats_sel=collections.OrderedDict((c_, tk.BooleanVar(value=(c_ in salvo.get('cats', ['conversas']))))
                                         for c_ in ordem if c_ != 'todos'),
    )
    w = {}
    # partes a traduzir
    fp = ttk.Frame(topo); fp.pack(fill='x', **pad)
    ttk.Label(fp, text='Parts to translate:').grid(row=0, column=0, sticky='nw', pady=3)
    fc = ttk.Frame(fp); fc.grid(row=0, column=1, sticky='w', padx=6, pady=3)
    for i_, (c_, var_) in enumerate(v['cats_sel'].items()):
        ttk.Checkbutton(fc, text=ROT_CAT.get(c_, c_), variable=var_).grid(row=i_ // 4, column=i_ % 4, sticky='w', padx=(0, 14))
    # nomes originais (so a descricao e traduzida) (so a descricao e traduzida)
    from . import nucleo as core0
    fn_ = ttk.Frame(topo); fn_.pack(fill='x', **pad)
    ttk.Label(fn_, text='Keep original names:').pack(side='left')
    ativos_ = core0.manter_nomes(); nome_vars = {}
    def gravar_nomes(*_):
        core0.salvar_manter_nomes([c_ for c_, vr_ in nome_vars.items() if vr_.get()])
    for c_, rot_ in core0.CATS_COM_NOME:
        nome_vars[c_] = tk.BooleanVar(value=(c_ in ativos_)); nome_vars[c_].trace_add('write', gravar_nomes)
        ttk.Checkbutton(fn_, text=rot_, variable=nome_vars[c_]).pack(side='left', padx=8)
    ttk.Label(fn_, text='(names stay as in the game, only descriptions are translated; applied at Unpack, Check game update and Repack)').pack(side='left', padx=6)
    if salvo.get('_extras'): salvo['_extras'](topo)       # opcoes comuns a todos os modulos (glossario automatico, consistencia)
    # pendencias e botoes de acao
    w['lpend'] = ttk.Label(topo, text='Pending: ...'); w['lpend'].pack(anchor='w', **pad)
    fb = ttk.Frame(topo); fb.pack(fill='x', **pad)
    def botao(texto, col, lin=0):
        b = ttk.Button(fb, text=texto); b.grid(row=lin, column=col, padx=3, pady=3, sticky='ew'); return b
    for col in range(3): fb.columnconfigure(col, weight=1, uniform='botoes')
    w['bt_ini'] = botao('Start / Continue', 0)
    w['bt_par'] = botao('Stop', 1); w['bt_par'].state(['disabled'])
    w['bt_all'] = botao('Check game update', 2)
    w['bt_rev'] = botao('Review...', 0, 1)
    w['bt_edt'] = botao('Edit translations...', 1, 1)
    w['bt_pausa'] = botao('Pause review', 2, 1); w['bt_pausa'].state(['disabled'])      # pausa/retoma o Review (feito em ponte_ollama)
    # Repack to: escolhido sozinho a partir dos arquivos de texto que existem na pasta do jogo
    from . import nucleo as core_
    fr_ = ttk.Frame(topo); fr_.pack(fill='x', **pad)
    ttk.Label(fr_, text='Repack to:').pack(side='left')
    fr_idi = ttk.Frame(fr_); fr_idi.pack(side='left', padx=8)
    nomes_ = dict(core_.IDIOMAS_JOGO)
    def atualizar_idioma():
        for w_ in fr_idi.winfo_children(): w_.destroy()
        inst = core_.idiomas_instalados()
        if not inst:
            ttk.Label(fr_idi, text='No game text file found in the game folder').pack(side='left'); return
        if v['repack_para'].get() not in inst: v['repack_para'].set(inst[0])
        if len(inst) == 1:
            ttk.Label(fr_idi, text='%s game files (%s) - detected in the game folder' % (nomes_[inst[0]], inst[0])).pack(side='left')
        else:
            for c_ in inst:
                ttk.Radiobutton(fr_idi, text='%s game files (%s)' % (nomes_[c_], c_), variable=v['repack_para'], value=c_).pack(side='left', padx=10)
    w['atualizar_idioma'] = atualizar_idioma
    atualizar_idioma()
    # botoes dos arquivos do jogo (embaixo da caixa de informacao)
    for col in range(6): base.columnconfigure(col, weight=1)
    def botao_jogo(texto, col):
        b = ttk.Button(base, text=texto); b.grid(row=0, column=col, padx=3, sticky='ew'); return b
    w['bt_bak'] = botao_jogo('Backup original', 0)
    w['bt_unp'] = botao_jogo('Unpack game text', 1)
    w['bt_res'] = botao_jogo('Restore original', 2)
    w['bt_rep'] = botao_jogo('Repack game files (translated)', 3)
    w['bt_btr'] = botao_jogo('Export translation (.zip)', 4)
    w['bt_mod'] = botao_jogo('Modify translation zip...', 5)
    return dict(vars=v, widgets=w)
