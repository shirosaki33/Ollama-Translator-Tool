# -*- coding: utf-8 -*-
"""Nucleo do modulo "Bulk text files": traducao bruta de uma pasta com varios arquivos de texto (.txt, .md, .srt, .csv ...).
Mesma interface do nucleo do SWTOR para a parte que a interface usa (ORIG, TRAD, DADOS, esc/unesc, ler_traducoes ...).
  desempacotar() = importar a pasta: cada linha (ou celula de CSV/TSV) com letras vira uma linha 'U<id>' em texto_original
  empacotar()    = escrever a pasta traduzida em data/bulk/saida/<nome da pasta>"""
import os, re, json, gzip, csv, io, zlib, shutil, collections

TOOL = os.path.abspath(os.environ.get('TRANSLATOR_TOOL') or os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))))
AQUI = os.path.join(TOOL, 'data', 'bulk')
RAIZ = ''                                            # pasta de ENTRADA (os arquivos a traduzir)
DADOS = os.path.join(AQUI, 'dados')
ORIG = os.path.join(AQUI, 'texto_original')
TRAD = os.path.join(AQUI, 'texto_traduzido')
CURTO = os.path.join(AQUI, 'texto_curto')
SAIDA = os.path.join(AQUI, 'saida')
MANIFESTO = os.path.join(DADOS, 'manifesto.json.gz')
ESTADO = os.path.join(DADOS, 'estado.json')
TORS = []
CAT_NOMES = collections.OrderedDict([('texto', 'Text files')])
RE_MARC = re.compile(r'<<[^<>]*>>')
RE_CHAVE = re.compile(r'^U(\d+)\t(.*)$')
RE_LETRAS = re.compile(r'[^\W\d_]{2,}')
EXT_LINHAS = ('.txt', '.md', '.srt', '.vtt', '.log', '.ini', '.cfg', '.lrc', '.ass', '.ssa', '.rst', '.text')
EXT_TABELA = ('.csv', '.tsv')
EXTENSOES = EXT_LINHAS + EXT_TABELA
MAX_ARQ = 20 * 2**20                                  # arquivos maiores que isso sao ignorados (modulo de teste)
LINHAS_POR_ARQ = 1000
CHARS_POR_ARQ = 40000


class PonteErro(Exception):
    pass


def esc(s):
    return s.replace('\\', '\\\\').replace('\t', '\\t').replace('\r', '\\r').replace('\n', '\\n')

_MAPA = {'n': '\n', 't': '\t', 'r': '\r', '\\': '\\'}
def unesc(s):
    return re.sub(r'\\(.)', lambda m: _MAPA.get(m.group(1), m.group(0)), s)


def resolver_raiz(caminho):
    p = os.path.abspath(caminho) if caminho else ''
    if p and os.path.isfile(p):
        p = os.path.dirname(p)
    if not p or not os.path.isdir(p):
        raise PonteErro('Folder not found: %s' % caminho)
    return p


def definir_raiz(caminho):
    global RAIZ
    RAIZ = resolver_raiz(caminho)
    return RAIZ


def caminho_tor(nome, assets=None):
    return os.path.join(RAIZ, nome)


# ---------------------------------------------------------------- traducoes (mesmo formato do SWTOR)
def ler_traducoes(pasta, log=print):
    trad = {}
    arqs = []
    for raiz, _, nomes in os.walk(pasta):
        for n in nomes:
            if n.lower().endswith(('.txt', '.tsv')) and not n.startswith('_'):
                arqs.append(os.path.join(raiz, n))
    arqs.sort()
    for a in arqs:
        with open(a, 'r', encoding='utf-8-sig', errors='replace', newline='') as f:
            for ln in f:
                m = RE_CHAVE.match(ln.rstrip('\r\n'))
                if m:
                    trad[int(m.group(1))] = unesc(m.group(2))
    return trad


def ler_curtas():
    return ler_traducoes(CURTO, lambda *a: None) if os.path.isdir(CURTO) else {}


# ---------------------------------------------------------------- leitura dos arquivos de entrada
def _ler_texto(caminho):
    """-> (texto, tem_bom, quebra) ; utf-8 (com/sem BOM) ou, se nao for, cp1252."""
    with open(caminho, 'rb') as f:
        b = f.read()
    bom = b.startswith(b'\xef\xbb\xbf')
    try:
        t = b.decode('utf-8-sig')
    except UnicodeDecodeError:
        t = b.decode('cp1252', errors='replace'); bom = False
    nl = '\r\n' if '\r\n' in t else '\n'
    return t, bom, nl


def _arquivos(raiz):
    r = []
    for d, ds, ns in os.walk(raiz):
        ds[:] = sorted(x for x in ds if not x.startswith('.'))
        for n in sorted(ns):
            if n.lower().endswith(EXTENSOES):
                r.append(os.path.relpath(os.path.join(d, n), raiz))
    return r


def _traduzivel(t):
    return bool(RE_LETRAS.search(t)) and not re.match(r'^\s*(?:https?://|www\.)\S+\s*$', t)


class _Ids:
    """uid estavel: depende de (arquivo, texto, n-esima ocorrencia do mesmo texto no arquivo)."""
    def __init__(self):
        self.usados = {}; self.ocorr = collections.Counter()

    def novo(self, rel, texto):
        self.ocorr[(rel, texto)] += 1
        chave = '%s\0%s\0%d' % (rel, texto, self.ocorr[(rel, texto)])
        u = zlib.crc32(chave.encode('utf-8')) % 900000000 + 1000000
        while u in self.usados and self.usados[u] != chave:
            u += 1
        self.usados[u] = chave
        return u


def desempacotar(log=print, prog=lambda x: None, **_kw):
    """Importa a pasta de entrada: gera texto_original (+ texto_traduzido reaproveitando o que ja estava traduzido)."""
    if not RAIZ or not os.path.isdir(RAIZ):
        raise PonteErro('Choose the input folder first.')
    arqs = _arquivos(RAIZ)
    if not arqs:
        raise PonteErro('No text files (%s) found in %s' % (' '.join(EXTENSOES), RAIZ))
    antigas = ler_traducoes(TRAD, lambda *a: None) if os.path.isdir(TRAD) else {}
    ids = _Ids()
    man = dict(versao=1, raiz=os.path.basename(RAIZ.rstrip('\\/')) or 'input', arquivos=[])
    textos = []                                       # (uid, esc)
    for k, rel in enumerate(arqs):
        prog(k / len(arqs))
        cam = os.path.join(RAIZ, rel)
        if os.path.getsize(cam) > MAX_ARQ:
            log('Skipped (bigger than %d MB): %s' % (MAX_ARQ // 2**20, rel)); continue
        t, bom, nl = _ler_texto(cam)
        ent = dict(rel=rel, bom=bom, nl=nl)
        if rel.lower().endswith(EXT_TABELA):
            delim = '\t' if rel.lower().endswith('.tsv') else _delim(t)
            linhas = []
            for row in csv.reader(io.StringIO(t, newline=''), delimiter=delim):
                cel = []
                for c in row:
                    if _traduzivel(c):
                        u = ids.novo(rel, c); textos.append((u, esc(c))); cel.append(u)
                    else:
                        cel.append(c)
                linhas.append(cel)
            ent.update(tipo='tabela', delim=delim, linhas=linhas)
        else:
            linhas = []
            for ln in re.split(r'\r\n|\n', t):
                core_ = ln.strip()
                if core_ and _traduzivel(core_):
                    u = ids.novo(rel, core_); textos.append((u, esc(core_)))
                    i = len(ln) - len(ln.lstrip()); f = len(ln.rstrip())
                    linhas.append([u, ln[:i], ln[f:]])
                else:
                    linhas.append(ln)
            ent.update(tipo='linhas', linhas=linhas)
        man['arquivos'].append(ent)
    prog(1.0)
    os.makedirs(DADOS, exist_ok=True)
    with gzip.open(MANIFESTO, 'wt', encoding='utf-8') as f:
        json.dump(man, f, ensure_ascii=False)
    # texto_original (e texto_traduzido com o que ja existia traduzido)
    for d in (ORIG, TRAD):
        if os.path.isdir(d):
            for n in os.listdir(d):
                if n.lower().endswith('.txt') and n.startswith('texto_'): os.remove(os.path.join(d, n))
        os.makedirs(d, exist_ok=True)
    grupos, atual, chars = [], [], 0
    for u, e in textos:
        if atual and (len(atual) >= LINHAS_POR_ARQ or chars + len(e) > CHARS_POR_ARQ):
            grupos.append(atual); atual, chars = [], 0
        atual.append((u, e)); chars += len(e)
    if atual: grupos.append(atual)
    reaprov = 0
    for i, g in enumerate(grupos, 1):
        nome = 'texto_%04d.txt' % i
        with open(os.path.join(ORIG, nome), 'w', encoding='utf-8', newline='\n') as f:
            f.write(''.join('U%07d\t%s\n' % (u, e) for u, e in g))
        with open(os.path.join(TRAD, nome), 'w', encoding='utf-8', newline='\n') as f:
            for u, e in g:
                if u in antigas: reaprov += 1
                f.write('U%07d\t%s\n' % (u, esc(antigas[u]) if u in antigas else e))
    log('Imported %d file(s): %d text lines in %d work file(s) (texto_0001.txt ...).' % (len(man['arquivos']), len(textos), len(grupos)))
    if reaprov:
        log('%d line(s) kept the translation that already existed.' % reaprov)
    return len(textos)


def _delim(t):
    primeira = t.split('\n', 1)[0]
    return max((',', ';', '\t', '|'), key=lambda d: primeira.count(d)) if primeira else ','


def empacotar(log=print, prog=lambda x: None, **_kw):
    """Escreve a pasta traduzida em data/bulk/saida/<nome>. Linhas sem traducao ficam como no original."""
    if not os.path.isfile(MANIFESTO):
        raise PonteErro('Nothing imported yet. Click "Import folder" first.')
    with gzip.open(MANIFESTO, 'rt', encoding='utf-8') as f:
        man = json.load(f)
    trad = ler_traducoes(TRAD, lambda *a: None)
    orig = ler_traducoes(ORIG, lambda *a: None)
    saida = os.path.join(SAIDA, man['raiz'])
    if os.path.isdir(saida): shutil.rmtree(saida)
    os.makedirs(saida, exist_ok=True)
    tot = feitas = 0

    def tr(u):
        nonlocal tot, feitas
        tot += 1
        t = trad.get(u)
        if t is None: return orig.get(u, '')
        if t != orig.get(u): feitas += 1
        return t.replace('\r', ' ').replace('\n', ' ')

    n = len(man['arquivos'])
    for k, ent in enumerate(man['arquivos']):
        prog(k / max(1, n))
        dest = os.path.join(saida, ent['rel'])
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        nl = ent['nl']
        if ent['tipo'] == 'tabela':
            buf = io.StringIO(newline='')
            w = csv.writer(buf, delimiter=ent['delim'], lineterminator=nl)
            for row in ent['linhas']:
                w.writerow([tr(c) if isinstance(c, int) else c for c in row])
            txt = buf.getvalue()
        else:
            txt = nl.join((l[1] + tr(l[0]) + l[2]) if isinstance(l, list) else l for l in ent['linhas'])
        with open(dest, 'w', encoding='utf-8-sig' if ent['bom'] else 'utf-8', newline='') as f:
            f.write(txt)
    prog(1.0)
    log('Wrote %d file(s) to %s' % (n, saida))
    log('%d of %d text lines are translated (the rest stays as in the original).' % (feitas, tot))
    return saida
