# -*- coding: utf-8 -*-
"""SWTOR Ponte - ATUALIZACAO. Quando o jogo atualiza o arquivo de textos:
  COMPARAR: le o arquivo novo do jogo, compara com a versao anterior (texto_original) e cria a pasta
            texto_update com o que e novo/alterado/removido. Nao mexe em mais nada.
  APLICAR : instala a versao nova mantendo tudo o que ja foi traduzido (a traducao e ligada ao texto em ingles).
            Depois, rode o 4_TRADUZIR_OLLAMA: so os textos novos aparecem como pendentes.
Sem argumentos abre a tela; --comparar / --aplicar rodam no terminal."""
import os, sys, re, gzip, json, shutil, time, argparse, threading, queue, collections
import ponte_core as core

UPD = os.path.join(core.AQUI, 'texto_update')
FEITOS = os.path.join(core.DADOS, 'ollama_feitos.txt')
REVISADOS = os.path.join(core.DADOS, 'ollama_revisados.txt')


def _set(caminho):
    s = set()
    if os.path.isfile(caminho):
        with open(caminho, 'r', encoding='ascii', errors='ignore') as f:
            for ln in f:
                if ln.strip().isdigit(): s.add(int(ln.strip()))
    return s


def extrair(caminho, cats=None, so_com_letras=True, log=print):
    """Mesma logica do UNPACK, mas num arquivo .tor qualquer -> (textos, uid_cat, tabelas)."""
    core._zstd()
    cats = set(cats or core.CAT_NOMES.keys())
    uid_de, textos, uid_cat, tabelas = {}, [], [], []
    manter_cats = core.manter_nomes()
    with open(caminho, 'rb') as f:
        slots = core.ler_tabela(f)
        for s in slots:
            d = core.ler_dados(f, s)
            p = core.parse_stb(d)
            if p is None: continue
            cab7, metas, txts = p
            hx = '%016x' % s['h']
            cat = core.classificar(hx, metas)
            uids = []
            marc = core.marcar_nomes(cat, metas, txts) if cat in manter_cats else None
            for j_, t in enumerate(txts):
                u = -1
                if cat in cats and t and not (marc and marc[j_]):
                    tx = t.decode('utf-8')
                    if (not so_com_letras) or any(c.isalpha() for c in tx):
                        u = uid_de.get(tx)
                        if u is None:
                            u = len(textos); uid_de[tx] = u; textos.append(tx); uid_cat.append(cat)
                uids.append(u)
            tabelas.append(dict(hash=hx, n=len(metas), sig=core.assinatura(metas), cat=cat, uids=uids))
    return textos, uid_cat, tabelas


def antigo(log=print):
    if not os.path.isfile(core.MANIFESTO) or not os.path.isdir(core.ORIG):
        raise core.PonteErro('No previously extracted version (texto_original / manifest). Run UNPACK first.')
    with gzip.open(core.MANIFESTO, 'rt', encoding='utf-8') as f:
        man = json.load(f)
    en = core.ler_traducoes(core.ORIG, lambda *a: None)            # uid -> ingles (texto cru)
    pt = core.ler_traducoes(core.TRAD, lambda *a: None) if os.path.isdir(core.TRAD) else {}
    memoria = {}                                                    # ingles -> traducao
    for u, p in pt.items():
        if u in en and p and p != en[u]: memoria[en[u]] = p
    return man, en, pt, memoria


def _ja_traduzido(tor):
    """True se o .tor e um arquivo feito por esta ferramenta (o Repack acrescenta tabelas repetidas; o do jogo nunca tem)."""
    with open(tor, 'rb') as f: hs = [s['h'] for s in core.ler_tabela(f)]
    return len(set(hs)) != len(hs)


def verificar_jogo(prog=lambda x: None):
    """Olha se o jogo foi atualizado, sem mudar nada e sem modelo. -> None (nada a fazer) ou dict(novos, removidos)."""
    nome = core.TORS[0]; tor = core.caminho_tor(nome)
    if not (os.path.isfile(tor) and os.path.isfile(core.MANIFESTO) and os.path.isdir(core.ORIG)): return None
    st = core._estado().get(nome, {})
    if not st.get('backup_sha256'): return None
    prog(0.1)
    if not st.get('texto_desatualizado') and core.sha256_arquivo(tor) in (st.get('backup_sha256'), st.get('saida_sha256')): return None
    if _ja_traduzido(tor): return None
    prog(0.3)
    novo = set(extrair(tor)[0]); prog(0.75); velho = set(core.ler_traducoes(core.ORIG, lambda *a: None).values())
    return dict(novos=len(novo - velho), removidos=len(velho - novo))


def _arquivo_novo(nome='swtor_en-us_global_1.tor'):
    tor = core.caminho_tor(nome)
    if not os.path.isfile(tor): raise core.PonteErro('Game file not found: %s' % tor)
    st = core._estado().get(nome, {})
    sha = core.sha256_arquivo(tor)
    if sha in {st.get('backup_sha256'), st.get('saida_sha256')} and not (sha == st.get('backup_sha256') and st.get('texto_desatualizado')):
        raise core.PonteErro('No update detected: the game file is the same one the Bridge already knows (original or REPACK output). If the game updates and replaces the file, run again.')
    if _ja_traduzido(tor):       # nunca tomar um arquivo traduzido como se fosse o original novo
        raise core.PonteErro('No update detected: the game file is a translated one (made by this tool), not a new version from the game.')
    return nome, tor, sha


def _dividir(lista_uids, cat, f_linha, pasta, prefixo):
    idx, i, nomes = 0, 0, []
    while i < len(lista_uids):
        idx += 1; nome = '%s_%s_%04d.txt' % (prefixo, cat, idx); n = ch = 0
        with open(os.path.join(pasta, nome), 'w', encoding='utf-8', newline='\n') as f:
            while i < len(lista_uids) and n < 1000 and (n == 0 or ch < 40000):
                ln = f_linha(lista_uids[i]); f.write(ln); n += 1; ch += len(ln); i += 1
        nomes.append(nome)
    return nomes


def comparar(log=print, prog=lambda x: None):
    nome, tor, sha = _arquivo_novo()
    log('Reading the NEW game file ...'); prog(0.05)
    nt, ncat, ntab = extrair(tor, log=log)
    prog(0.5)
    man, en, pt, memoria = antigo(log)
    old_set = set(en.values()); new_set = set(nt)
    novos = [u for u, t in enumerate(nt) if t not in old_set]
    removidos = [t for t in old_set if t not in new_set]
    # alterados: mesma tabela e mesma posicao, texto diferente
    old_pos = {}
    for tm in man['tors']:
        for tb in tm['tabelas']:
            for i, u in enumerate(tb['uids']):
                if u >= 0 and u in en: old_pos[(tb['hash'], tb['n'], i)] = en[u]
    novos_set = set(novos); pares = {}
    for tb in ntab:
        for i, u in enumerate(tb['uids']):
            if u in novos_set and u not in pares:
                o = old_pos.get((tb['hash'], tb['n'], i))
                if o is not None and o != nt[u] and o not in new_set: pares[u] = o
    # escreve texto_update
    os.makedirs(UPD, exist_ok=True)
    for x in os.listdir(UPD):
        if re.match(r'^(novos_.*\.txt|alterados\.txt|removidos\.txt|RELATORIO\.txt)$', x):
            os.remove(os.path.join(UPD, x))
    por_cat = collections.OrderedDict((c, []) for c in core.CAT_NOMES)
    for u in novos: por_cat[ncat[u]].append(u)
    arq = []
    for c, lst in por_cat.items():
        if lst: arq += _dividir(lst, c, lambda u: 'U%07d\t%s\n' % (u, core.esc(nt[u])), UPD, 'novos')
    with open(os.path.join(UPD, 'alterados.txt'), 'w', encoding='utf-8', newline='\n') as f:
        f.write('# Textos que MUDARAM de uma versao para outra (mesma posicao). O codigo U e o da versao NOVA.\n\n')
        for u, o in pares.items():
            f.write('U%07d [%s]\n  ANTES EN: %s\n  ANTES PT: %s\n  AGORA EN: %s\n\n' % (
                u, ncat[u], core.esc(o), core.esc(memoria.get(o, '(sem traducao)')), core.esc(nt[u])))
    sem_uso = [(t, memoria[t]) for t in removidos if t in memoria]
    with open(os.path.join(UPD, 'removidos.txt'), 'w', encoding='utf-8', newline='\n') as f:
        f.write('# Textos que sairam do jogo e tinham traducao (ficam guardados aqui, nada e perdido).\n')
        for t, p in sem_uso: f.write('%s\t%s\n' % (core.esc(t), core.esc(p)))
    reaprov = sum(1 for t in new_set if t in memoria)
    with open(os.path.join(UPD, 'RELATORIO.txt'), 'w', encoding='utf-8', newline='\n') as f:
        f.write('COMPARACAO COM A VERSAO ANTERIOR  (%s)\n\n' % time.strftime('%Y-%m-%d %H:%M'))
        f.write('Textos unicos na versao anterior : %d\nTextos unicos na versao nova     : %d\n' % (len(old_set), len(new_set)))
        f.write('NOVOS (precisam de traducao)    : %d  (%d caracteres)\n' % (len(novos), sum(len(nt[u]) for u in novos)))
        f.write('  destes, ALTERADOS (editaram um texto que ja existia): %d\n' % len(pares))
        f.write('REMOVIDOS do jogo                : %d  (com traducao guardada: %d)\n' % (len(removidos), len(sem_uso)))
        f.write('Traducoes que continuam valendo  : %d\n\nNOVOS POR CATEGORIA\n' % reaprov)
        for c, lst in por_cat.items():
            if lst: f.write('  %-12s %d\n' % (core.CAT_NOMES[c], len(lst)))
        f.write('\nArquivos: novos_*.txt (so o que e novo), alterados.txt (antes/depois), removidos.txt.\n'
                'Para instalar a versao nova mantendo o traduzido: botao "Aplicar atualizacao".\n')
    prog(1.0)
    log('Comparison ready in: %s' % UPD)
    log('New: %d | changed: %d | removed: %d | translations kept: %d' % (len(novos), len(pares), len(removidos), reaprov))
    return dict(novos=len(novos), alterados=len(pares), removidos=len(removidos), mantidas=reaprov,
                _nt=nt, _ncat=ncat, _ntab=ntab, _memoria=memoria, _en=en, _pt=pt, _man=man, _sha=sha, _tor=tor, _nome=nome)


def _remapear_listas(en, uid_novo, arq_de):
    """Os codigos U mudam a cada versao do jogo: passa para os novos tambem as listas auxiliares (editadas por voce, lidas pelo
    Leitor, marcadas ...). Sem isso apontariam para OUTRAS frases. O que so vale para uma tarefa em andamento e apagado
    (a pasta dados inteira ja foi copiada para _versao_anterior)."""
    novo = lambda u: uid_novo.get(en[u]) if u in en else None
    cam = lambda n: os.path.join(core.DADOS, n)
    for n in ('editados_manual.txt', 'banco_importados.txt', 'leitor_lidas.txt', 'ollama_revisao_falhas.txt', 'ollama_digitacao_refeitos.txt'):
        if not os.path.isfile(cam(n)): continue
        with open(cam(n), 'r', encoding='ascii', errors='ignore') as f: cab = f.readline().strip()
        us = sorted({x for x in map(novo, _set(cam(n))) if x is not None})
        with open(cam(n), 'w', encoding='ascii') as f:
            f.write((cab + '\n' if cab.startswith('#') else '') + ''.join('%d\n' % u for u in us))
    for n in ('revisao_marcadas.txt', 'revisao_marcadas_motivos.txt'):
        if not os.path.isfile(cam(n)): continue
        out = []
        with open(cam(n), 'r', encoding='utf-8', errors='replace') as f:
            for l in f.read().split('\n'):
                p = l.split('\t', 2)
                u = novo(int(p[1])) if len(p) == 3 and p[1].isdigit() else None
                if u is not None and u in arq_de: out.append('%s\t%d\t%s\n' % (arq_de[u], u, p[2]))
        with open(cam(n), 'w', encoding='utf-8', newline='\n') as f: f.write(''.join(out))
    for n in ('revisao_marcadas_ativas.txt', 'ollama_gloss_feitos.txt', 'ollama_refazer_feitos.txt', 'ollama_falhas.txt'):
        try: os.remove(cam(n))
        except OSError: pass


REALINHAR = os.path.join(core.DADOS, 'realinhar.json')        # existe = a traducao ainda usa a numeracao de uma versao anterior


def falta_realinhar():
    return os.path.isfile(REALINHAR)


def _copiar_atual():
    """Copia traducao + progresso para texto_update/_antes_de_realinhar_<data>. -> pasta"""
    dest = os.path.join(UPD, '_antes_de_realinhar_' + time.strftime('%Y%m%d_%H%M%S'))
    for pasta in (core.TRAD, core.DADOS):
        if os.path.isdir(pasta): shutil.copytree(pasta, os.path.join(dest, os.path.basename(pasta)))
    return dest


def preparar_realinhamento(antigo_, log=print):
    """Chamado pelo Unpack antes de trocar o texto_original: guarda a numeracao antiga e uma copia de tudo."""
    if falta_realinhar(): return              # ja havia um pendente (parou no meio): a numeracao guardada la e a que vale
    dest = _copiar_atual()
    os.makedirs(core.DADOS, exist_ok=True)
    arq = os.path.join(core.DADOS, 'realinhar_antigo.json.gz')
    with gzip.open(arq, 'wt', encoding='utf-8') as f: json.dump({str(u): t for u, t in antigo_.items()}, f)
    with open(REALINHAR, 'w', encoding='utf-8') as f: json.dump(dict(numeracao=os.path.basename(arq), copia=dest), f)
    log('The line codes changed: the translation will be re-aligned (safety copy in %s).' % dest)


def realinhar_pendente(log=print, prog=lambda x: None):
    """Leva traducao e progresso da numeracao antiga para a do texto_original atual, frase por frase (pelo texto em ingles)."""
    if not falta_realinhar(): return None
    with open(REALINHAR, 'r', encoding='utf-8') as f: inf = json.load(f)
    log('Re-aligning the translation with the current game text ...'); prog(0.05)
    if inf.get('numeracao'):
        with gzip.open(os.path.join(core.DADOS, inf['numeracao']), 'rt', encoding='utf-8') as f:
            en = {int(u): t for u, t in json.load(f).items()}
    else:                                       # numeracao refeita a partir do .backup antigo do jogo
        cam = core.caminho_tor(inf['backup_antigo'])
        if not os.path.isfile(cam): raise core.PonteErro('Old game backup not found: %s' % cam)
        en = dict(enumerate(extrair(cam)[0]))
    prog(0.2)
    novo_en = core.ler_traducoes(core.ORIG, lambda *a: None)
    pt = core.ler_traducoes(core.TRAD, lambda *a: None)
    if not novo_en or not pt: raise core.PonteErro('Nothing to re-align (texto_original or texto_traduzido is empty).')
    # prova de que a traducao esta mesmo na numeracao antiga: nomes, numeros e marcadores batem mais com a frase antiga
    pistas = lambda t: set(re.findall(r"<<[^>]*>>|\d+|\b[A-Z][\w'-]{3,}", t))
    velho = atual = 0
    for u, p in pt.items():
        a, b = en.get(u), novo_en.get(u)
        if a is None or b is None or a == b or p in (a, b): continue
        x, y, z = pistas(p), pistas(a), pistas(b)
        if y == z: continue
        sa, sb = len(x & y) / max(1, len(x | y)), len(x & z) / max(1, len(x | z))
        velho += sa > sb; atual += sb > sa
    log('Check: %d line(s) match the OLD numbering, %d the current one.' % (velho, atual))
    if atual > velho:
        raise core.PonteErro('The translation already looks aligned with the current text; nothing was changed. Details: %s' % REALINHAR)
    if not inf.get('copia'):
        inf['copia'] = _copiar_atual()
        with open(REALINHAR, 'w', encoding='utf-8') as f: json.dump(inf, f)
        log('Safety copy: %s' % inf['copia'])
    prog(0.4)
    memoria = {en[u]: p for u, p in pt.items() if u in en and p and p != en[u]}
    corr = 0                                    # correcoes pontuais enviadas junto: {ingles: [traducao esperada, traducao nova]}
    for t, (antes, depois) in (inf.get('correcoes') or {}).items():
        if memoria.get(t) == antes: memoria[t] = depois; corr += 1
    if corr: log('Corrections applied to %d line(s).' % corr)
    uid_novo = {t: u for u, t in novo_en.items()}
    ids = lambda c: sorted({uid_novo[en[u]] for u in _set(c) if u in en and en[u] in uid_novo and (en[u] in memoria or pt.get(u, en[u]) == en[u])})
    feitos_, revs_ = ids(FEITOS), ids(REVISADOS)
    # monta a pasta nova ao lado e so entao troca
    tmp = core.TRAD + '_novo'
    if os.path.isdir(tmp): shutil.rmtree(tmp)
    os.makedirs(tmp); arq_de = {}; usados = 0
    nomes = sorted(n for n in os.listdir(core.ORIG) if n.lower().endswith('.txt') and not n.startswith('_'))
    for k, n in enumerate(nomes):
        us = sorted(core.ler_traducoes_arquivo(os.path.join(core.ORIG, n)).items())
        for u, _t in us: arq_de[u] = n
        if any(t in memoria for _u, t in us):
            usados += sum(t in memoria for _u, t in us)
            with open(os.path.join(tmp, n), 'w', encoding='utf-8', newline='\n') as f:
                f.writelines('U%07d\t%s\n' % (u, core.esc(memoria.get(t, t))) for u, t in us)
        if k % 50 == 0: prog(0.4 + 0.5 * k / max(1, len(nomes)))
    if usados != sum(t in uid_novo for t in memoria):
        raise core.PonteErro('Re-alignment check failed (%d lines written, %d expected). Nothing was changed.' % (usados, sum(t in uid_novo for t in memoria)))
    velha = core.TRAD + '_velho'
    if os.path.isdir(velha): shutil.rmtree(velha)
    os.replace(core.TRAD, velha)
    try: os.replace(tmp, core.TRAD)
    except OSError:
        os.replace(velha, core.TRAD); raise core.PonteErro('Could not swap the folder (a file is open somewhere). Close other programs using it and try again. Nothing was changed.')
    try:
        for caminho, lista in ((FEITOS, feitos_), (REVISADOS, revs_)):
            with open(caminho + '.tmp', 'w', encoding='ascii') as f: f.write(''.join('%d\n' % u for u in lista))
            os.replace(caminho + '.tmp', caminho)
        _remapear_listas(en, uid_novo, arq_de)
    except BaseException:                       # nao deixa metade nova, metade velha
        shutil.rmtree(core.TRAD, ignore_errors=True); os.replace(velha, core.TRAD)
        for n in os.listdir(os.path.join(inf['copia'], os.path.basename(core.DADOS))):
            if n != os.path.basename(REALINHAR) and n.endswith('.txt'):
                shutil.copy2(os.path.join(inf['copia'], os.path.basename(core.DADOS), n), os.path.join(core.DADOS, n))
        raise
    os.remove(REALINHAR)
    if inf.get('numeracao'):
        try: os.remove(os.path.join(core.DADOS, inf['numeracao']))
        except OSError: pass
    shutil.rmtree(velha, ignore_errors=True)
    prog(1.0)
    log('Re-aligned: %d translated line(s) in the right place, %d no longer exist in the game (kept in the safety copy: %s).'
        % (usados, len(memoria) - usados, inf['copia']))
    return dict(linhas=usados, fora=len(memoria) - usados, feitos=len(feitos_), revisados=len(revs_))


def aplicar(log=print, prog=lambda x: None):
    r = comparar(log, lambda x: prog(x * 0.3))
    nt, ncat, ntab, memoria, en, man = r['_nt'], r['_ncat'], r['_ntab'], r['_memoria'], r['_en'], r['_man']
    nome, tor, sha = r['_nome'], r['_tor'], r['_sha']
    ts = time.strftime('%Y%m%d_%H%M%S')
    # 1) guarda a versao anterior
    ant = os.path.join(UPD, '_versao_anterior_' + ts)
    log('Saving the previous version to %s ...' % ant)
    for pasta in (core.ORIG, core.TRAD, core.DADOS):
        if os.path.isdir(pasta): shutil.copytree(pasta, os.path.join(ant, os.path.basename(pasta)))
    prog(0.4)
    # 2) novo .backup (o antigo e renomeado, nunca apagado)
    bak = tor + '.backup'; tmp = bak + '.novo'
    if not (os.path.isfile(bak) and core.sha256_arquivo(bak) == sha):        # 'Backup original' pode ja ter renovado o .backup
        shutil.copyfile(tor, tmp)
        if os.path.getsize(tmp) != os.path.getsize(tor):
            os.remove(tmp); raise core.PonteErro('Failed to copy the new backup (size differs).')
        if os.path.isfile(bak): os.replace(bak, bak + '.antiga_' + ts)
        os.replace(tmp, bak)
    # 3) feitos/revisados remapeados para os novos codigos
    uid_novo = {t: u for u, t in enumerate(nt)}
    f_old, r_old = _set(FEITOS), _set(REVISADOS)
    pt_ = r['_pt']           # nome mantido igual ao ingles e ja feito tambem continua feito (nao volta para a fila)
    f_new = sorted({uid_novo[en[u]] for u in f_old if u in en and en[u] in uid_novo and (en[u] in memoria or pt_.get(u) == en[u])})
    r_new = sorted({uid_novo[en[u]] for u in r_old if u in en and en[u] in uid_novo and en[u] in memoria})
    # 4) escreve texto_original novo
    modo_um = os.path.isfile(os.path.join(core.ORIG, 'todos_os_textos.txt'))
    for pasta in (core.ORIG, core.TRAD):
        os.makedirs(pasta, exist_ok=True)
        for x in os.listdir(pasta):
            if x.lower().endswith('.txt'): os.remove(os.path.join(pasta, x))
    def linha_en(u): return 'U%07d\t%s\n' % (u, core.esc(nt[u]))
    def linha_pt(u): return 'U%07d\t%s\n' % (u, core.esc(memoria.get(nt[u], nt[u])))
    arquivos = []
    if modo_um:
        arquivos.append(('todos_os_textos.txt', list(range(len(nt)))))
    else:
        por_cat = collections.OrderedDict((c, []) for c in core.CAT_NOMES)
        for u, c in enumerate(ncat): por_cat[c].append(u)
        for c, lst in por_cat.items():
            idx, i = 0, 0
            while i < len(lst):
                idx += 1; nm = '%s_%04d.txt' % (c, idx); n = ch = 0; grupo = []
                while i < len(lst) and n < 1000 and (n == 0 or ch < 40000):
                    ch += len(linha_en(lst[i])); grupo.append(lst[i]); n += 1; i += 1
                arquivos.append((nm, grupo))
    copiados = 0
    for nm, grupo in arquivos:
        with open(os.path.join(core.ORIG, nm), 'w', encoding='utf-8', newline='\n') as f:
            f.writelines(linha_en(u) for u in grupo)
        if any(nt[u] in memoria for u in grupo):        # so cria a copia traduzida se houver o que manter
            with open(os.path.join(core.TRAD, nm), 'w', encoding='utf-8', newline='\n') as f:
                f.writelines(linha_pt(u) for u in grupo)
            copiados += 1
    prog(0.8)
    # 5) manifesto, estado, feitos
    novo_man = dict(versao=1, n_uid=len(nt), tors=[dict(nome=nome, backup_tamanho=os.path.getsize(bak), tabelas=ntab)])
    with gzip.open(core.MANIFESTO, 'wt', encoding='utf-8') as f: json.dump(novo_man, f)
    st = core._estado(); st.setdefault(nome, {})['backup_sha256'] = sha; st[nome].pop('saida_sha256', None); st[nome].pop('texto_desatualizado', None)
    core._salvar_estado(st)
    for caminho, lista in ((FEITOS, f_new), (REVISADOS, r_new)):
        with open(caminho, 'w', encoding='ascii') as f: f.write(''.join('%d\n' % u for u in lista))
    _remapear_listas(en, uid_novo, {u: nm for nm, grupo in arquivos for u in grupo})
    prog(1.0)
    log('Update applied. Translations kept: %d | translated files rebuilt: %d | new to translate: %d'
        % (r['mantidas'], copiados, r['novos']))
    log('Previous version saved in %s (the old .backup is now .backup.antiga_%s).' % (ant, ts))
    log('Next step: 4_TRADUZIR_OLLAMA (only new texts show as pending) and then 2_REPACK.')
    return r


def gui():
    import tkinter as tk
    from tkinter import ttk, messagebox
    root = tk.Tk(); root.title('Translator tool - Game update'); root.geometry('720x520')
    pad = dict(padx=12, pady=5)
    ttk.Label(root, justify='left', text=('When the game updates its texts:\n1) Compare: shows what is new/changed/removed (creates texto_update). Changes nothing else.\n2) Apply update: installs the new version keeping everything already translated.')).pack(anchor='w', **pad)
    fb = ttk.Frame(root); fb.pack(fill='x', **pad)
    b1 = ttk.Button(fb, text='Compare with previous version'); b1.pack(side='left', padx=3)
    b2 = ttk.Button(fb, text='Apply update'); b2.pack(side='left', padx=3)
    pb = ttk.Progressbar(root, maximum=100); pb.pack(fill='x', **pad)
    txt = tk.Text(root, state='disabled'); txt.pack(fill='both', expand=True, **pad)
    q = queue.Queue()
    def rodar(fn):
        for b in (b1, b2): b.state(['disabled'])
        def t():
            try: fn(lambda m: q.put(('log', m)), lambda x: q.put(('p', x)))
            except Exception as e: q.put(('erro', str(e)))
            q.put(('fim', None))
        threading.Thread(target=t, daemon=True).start()
    def aplicar_():
        if messagebox.askyesno('Apply update', 'Install the new version keeping the translation?\nThe previous version is saved in texto_update.'):
            rodar(lambda l, p: aplicar(l, p))
    b1.configure(command=lambda: rodar(lambda l, p: comparar(l, p)))
    b2.configure(command=aplicar_)
    def poll():
        try:
            while True:
                k, x = q.get_nowait()
                if k == 'log': txt.configure(state='normal'); txt.insert('end', x + '\n'); txt.see('end'); txt.configure(state='disabled')
                elif k == 'p': pb['value'] = x * 100
                elif k == 'erro': messagebox.showerror('SWTOR Ponte', x)
                elif k == 'fim':
                    for b in (b1, b2): b.state(['!disabled'])
        except queue.Empty: pass
        root.after(150, poll)
    poll(); root.mainloop()


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('--comparar', action='store_true'); ap.add_argument('--aplicar', action='store_true')
    a = ap.parse_args()
    try:
        if a.comparar: comparar(print)
        elif a.aplicar: aplicar(print)
        else: gui()
    except core.PonteErro as e:
        print('ERROR:', e); sys.exit(1)
