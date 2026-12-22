# -*- coding: utf-8 -*-
"""SWTOR Ponte - modulo do jogo Star Wars: The Old Republic (nucleo: leitura/escrita de .tor (MYP), tabelas de texto (STB),
backup, exportacao de textos e reinjecao de traducao."""
import os, sys, struct, zlib, hashlib, json, gzip, re, shutil, time, collections

# este arquivo fica em <Translator tool>/app/games/swtor/
TOOL = os.path.abspath(os.environ.get('TRANSLATOR_TOOL') or os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))))
AQUI = os.path.join(TOOL, 'data', 'swtor')        # pasta de dados DESTE jogo (dados, texto_original, texto_traduzido, ...)
RAIZ = os.path.dirname(TOOL)                      # pasta do jogo (a que contem Assets)
ASSETS = os.path.join(RAIZ, 'Assets')
DADOS = os.path.join(AQUI, 'dados')
ORIG = os.path.join(AQUI, 'texto_original')
TRAD = os.path.join(AQUI, 'texto_traduzido')
CURTO = os.path.join(AQUI, 'texto_curto')          # versoes encurtadas (usadas so quando a normal nao cabe)
TORS = ['swtor_en-us_global_1.tor']               # arquivos que contem os textos
MANIFESTO = os.path.join(DADOS, 'manifesto.json.gz')
ESTADO = os.path.join(DADOS, 'estado.json')

CAT_NOMES = collections.OrderedDict([
    ('conversas', 'Conversations and cutscene subtitles'),
    ('missoes', 'Missions'),
    ('itens', 'Items'),
    ('habilidades', 'Abilities, effects and buffs'),
    ('codex', 'Codex'),
    ('conquistas', 'Achievements'),
    ('npcs', 'NPC names'),
    ('geral', 'Interface and other'),
])
CAT_POR_HASH = {
    '32ef86d8fb5dcb98': 'itens', 'd09743078ed12356': 'missoes',
    '8154956d54305b3b': 'habilidades', 'e4889ee010a7098c': 'codex',
    '8bbe195845f4b329': 'conquistas', 'b2a267310ddc0c21': 'npcs',
}
RE_MARC = re.compile(r'<<[^<>]*>>')
RE_CHAVE = re.compile(r'^U(\d+)\t(.*)$')


class PonteErro(Exception):
    pass


# ---------------------------------------------------------------- utilidades
def _zstd():
    try:
        import zstandard
        return zstandard
    except ImportError:
        raise PonteErro("Module 'zstandard' is missing. Run: pip install zstandard")


def sha256_arquivo(caminho):
    h = hashlib.sha256()
    with open(caminho, 'rb') as f:
        for b in iter(lambda: f.read(1 << 20), b''):
            h.update(b)
    return h.hexdigest()


M32 = 0xFFFFFFFF
def _rot(x, k): return ((x << k) | (x >> (32 - k))) & M32
def _mix(a, b, c):
    a = (a - c) & M32; a ^= _rot(c, 4);  c = (c + b) & M32
    b = (b - a) & M32; b ^= _rot(a, 6);  a = (a + c) & M32
    c = (c - b) & M32; c ^= _rot(b, 8);  b = (b + a) & M32
    a = (a - c) & M32; a ^= _rot(c, 16); c = (c + b) & M32
    b = (b - a) & M32; b ^= _rot(a, 19); a = (a + c) & M32
    c = (c - b) & M32; c ^= _rot(b, 4);  b = (b + a) & M32
    return a, b, c
def _final(a, b, c):
    c ^= b; c = (c - _rot(b, 14)) & M32
    a ^= c; a = (a - _rot(c, 11)) & M32
    b ^= a; b = (b - _rot(a, 25)) & M32
    c ^= b; c = (c - _rot(b, 16)) & M32
    a ^= c; a = (a - _rot(c, 4)) & M32
    b ^= a; b = (b - _rot(a, 14)) & M32
    c ^= b; c = (c - _rot(b, 24)) & M32
    return a, b, c
def jenkins(data):
    """Hash lookup3 (hashlittle). Confere com o campo 'crc' da tabela MYP."""
    n = len(data)
    a = b = c = (0xDEADBEEF + n) & M32
    i = 0
    while n - i > 12:
        a = (a + int.from_bytes(data[i:i + 4], 'little')) & M32
        b = (b + int.from_bytes(data[i + 4:i + 8], 'little')) & M32
        c = (c + int.from_bytes(data[i + 8:i + 12], 'little')) & M32
        a, b, c = _mix(a, b, c); i += 12
    if n - i > 0:
        t = data[i:] + b'\0' * (12 - (n - i))
        a = (a + int.from_bytes(t[0:4], 'little')) & M32
        b = (b + int.from_bytes(t[4:8], 'little')) & M32
        c = (c + int.from_bytes(t[8:12], 'little')) & M32
        a, b, c = _final(a, b, c)
    return c


# ---------------------------------------------------------------- MYP (.tor)
def ler_tabela(f):
    f.seek(0)
    magic, ver, bom, toff, cap, cnt = struct.unpack('<4sIIQII', f.read(28))
    if magic != b'MYP\0':
        raise PonteErro('Not a valid .tor file (MYP).')
    slots = []
    off = toff
    while off:
        f.seek(off)
        n, nxt = struct.unpack('<IQ', f.read(12))
        buf = f.read(34 * n)
        for i in range(n):
            o, hl, cs, us, h, crc, comp = struct.unpack_from('<QIIIQIH', buf, 34 * i)
            if o:
                slots.append(dict(pos=off + 12 + 34 * i, o=o, hl=hl, cs=cs, us=us, h=h, crc=crc, comp=comp))
        off = nxt
    return slots


def ler_dados(f, s):
    f.seek(s['o'] + s['hl'])
    raw = f.read(s['cs'])
    if s['comp'] == 0:
        return raw
    try:
        return _zstd().ZstdDecompressor().decompressobj().decompress(raw)
    except Exception:
        return zlib.decompress(raw)


# ---------------------------------------------------------------- STB (tabela de textos)
def parse_stb(d):
    """Retorna (cab7, metas[14 bytes], textos[bytes]) ou None se nao for STB valida."""
    if len(d) < 7 or d[0] != 1 or d[1:3] != b'\0\0':
        return None
    n = struct.unpack_from('<I', d, 3)[0]
    ini = 7 + 26 * n
    if n == 0 or ini > len(d):
        return None
    metas, txts = [], []
    for i in range(n):
        base = 7 + 26 * i
        ln, off, ln2 = struct.unpack_from('<III', d, base + 14)
        if ln != ln2 or off + ln > len(d) or (ln and off < ini):
            return None
        t = d[off:off + ln]
        try:
            t.decode('utf-8')
        except UnicodeDecodeError:
            return None
        metas.append(d[base:base + 14])
        txts.append(t)
    return d[:7], metas, txts


def montar_stb(cab7, metas, txts):
    n = len(metas)
    off = 7 + 26 * n
    recs = bytearray()
    corpo = bytearray()
    for m, t in zip(metas, txts):
        recs += m + struct.pack('<III', len(t), off, len(t))
        corpo += t
        off += len(t)
    return bytes(cab7) + bytes(recs) + bytes(corpo)


def assinatura(metas):
    return '%08x' % (zlib.crc32(b''.join(metas)) & M32)


def classificar(hash_hex, metas):
    if hash_hex in CAT_POR_HASH:
        return CAT_POR_HASH[hash_hex]
    ids = collections.Counter(struct.unpack_from('<I', m, 4)[0] for m in metas)
    if ids and ids.most_common(1)[0][0] == 17:
        return 'conversas'
    return 'geral'


# ---------------------------------------------------------------- manter nomes em ingles
MANTER_ARQ = os.path.join(DADOS, 'manter_nomes.json')
MANTER_PADRAO = ['habilidades']
CATS_COM_NOME = [('habilidades', 'Abilities')]       # as outras categorias (itens, conquistas, codex, geral) nao funcionaram bem em jogo: so Habilidades


def manter_nomes():
    """Categorias em que o NOME (campo 0 de cada entrada) fica no original; so a descricao e traduzida."""
    try:
        with open(MANTER_ARQ, 'r', encoding='utf-8') as f:
            return set(json.load(f)) & {c_ for c_, _ in CATS_COM_NOME}
    except Exception:
        return set(MANTER_PADRAO)


def salvar_manter_nomes(cats):
    os.makedirs(DADOS, exist_ok=True)
    with open(MANTER_ARQ, 'w', encoding='utf-8') as f:
        json.dump(sorted(cats), f)


def eh_nome(meta):
    """O 1o campo (2 bytes) de cada entrada: 0 = nome, 1 = descricao, outros = textos extras."""
    return struct.unpack_from('<H', meta, 0)[0] == 0


def marcar_nomes(cat, metas, txts):
    """Lista de bool (um por entrada): True = e um NOME/rotulo (fica no original quando 'Keep original names' esta ligado).
    Tabelas de registro (itens, habilidades ...): campo 0. Em 'geral' ha tambem tabelas de lista de textos da interface
    (cada entrada tem um indice proprio no campo): ali nome = rotulo curto (ate 3 palavras, sem pontuacao de frase)."""
    campos = [struct.unpack_from('<H', m, 0)[0] for m in metas]
    razao = len(set(campos)) / len(campos) if campos else 0
    lista = cat == 'geral' and len(campos) >= 5 and razao > 0.5
    # tabela "plana" com um id proprio por texto (ex.: itens do Cartel Market, titulos): nomes podem ser mais longos
    plana = lista and razao > 0.9 and len(campos) >= 50
    mx_c, mx_p = (70, 9) if plana else (30, 3)
    r = []
    for c, t in zip(campos, txts):
        if lista:
            s = t.decode('utf-8', 'replace').strip()
            r.append(bool(s) and len(s) <= mx_c and len(s.split()) <= mx_p and not s.endswith(('.', '!', '?', ':', ';'))
                     and not (plana and ('. ' in s or '! ' in s or '? ' in s)))
        else:
            r.append(c == 0)
    return r


# ---------------------------------------------------------------- escape de linhas
def esc(s):
    return s.replace('\\', '\\\\').replace('\t', '\\t').replace('\r', '\\r').replace('\n', '\\n')

_MAPA = {'n': '\n', 't': '\t', 'r': '\r', '\\': '\\'}
def unesc(s):
    return re.sub(r'\\(.)', lambda m: _MAPA.get(m.group(1), m.group(0)), s)


# ---------------------------------------------------------------- estado / backup
def _estado():
    try:
        with open(ESTADO, 'r', encoding='utf-8') as f:
            return json.load(f)
    except Exception:
        return {}

def _salvar_estado(e):
    os.makedirs(DADOS, exist_ok=True)
    with open(ESTADO, 'w', encoding='utf-8') as f:
        json.dump(e, f, indent=1)

def resolver_raiz(caminho):
    """Aceita a pasta do jogo ou um .exe dele (swtor.exe, launcher.exe...). Retorna a pasta que contem Assets, ou None."""
    p = os.path.abspath(caminho) if caminho else ''
    if p and os.path.isfile(p):
        p = os.path.dirname(p)
    for _ in range(6):
        if p and os.path.isdir(os.path.join(p, 'Assets')):
            return p
        n = os.path.dirname(p)
        if n == p:
            break
        p = n
    return None


def definir_raiz(caminho):
    """Usa outra pasta de jogo (a que contem Assets). Retorna a pasta resolvida."""
    global RAIZ, ASSETS
    r = resolver_raiz(caminho)
    if not r:
        raise PonteErro('Game folder not found: no "Assets" folder in or above %s' % caminho)
    RAIZ = r
    ASSETS = os.path.join(r, 'Assets')
    return r


def caminho_tor(nome, assets=None):
    return os.path.join(assets or ASSETS, nome)


IDIOMAS_JOGO = (('en-us', 'English'), ('fr-fr', 'French'), ('de-de', 'German'))


def idiomas_instalados(assets=None):
    """Idiomas de texto presentes na pasta Assets do jogo (arquivo .tor existente), na ordem en-us, fr-fr, de-de.
    Se nenhum .tor existir, usa os que tem .backup."""
    for sufixo in ('', '.backup'):
        r = [c for c, _n in IDIOMAS_JOGO if os.path.isfile(caminho_tor(TORS[0].replace('en-us', c), assets) + sufixo)]
        if r: return r
    return []

def garantir_backup(nome, assets=None, log=print, atualizar=False):
    """Cria <arquivo>.backup na mesma pasta, se ainda nao existir.
    atualizar=True (botao "Backup original"): se o arquivo do jogo e de OUTRA versao (o jogo foi atualizado), o .backup
    antigo e renomeado (.backup.antiga_<data>, nunca apagado) e um novo e criado. O arquivo ja traduzido por esta
    ferramenta (hash conhecido) nunca vira backup."""
    tor = caminho_tor(nome, assets)
    bak = tor + '.backup'
    if not os.path.isfile(tor) and not os.path.isfile(bak):
        raise PonteErro('File not found: %s' % tor)
    st = _estado()
    st.setdefault(nome, {})
    if os.path.isfile(bak) and os.path.isfile(tor) and atualizar:
        sha_bak = st[nome].get('backup_sha256')
        if not sha_bak:
            sha_bak = sha256_arquivo(bak); st[nome]['backup_sha256'] = sha_bak; _salvar_estado(st)
        sha_tor = sha256_arquivo(tor)
        if sha_tor == sha_bak:
            log('Backup is up to date (same file as the game): %s' % bak)
        elif sha_tor == st[nome].get('saida_sha256'):
            log('The game file is the translated one made by this tool: the original backup is kept (%s).' % bak)
        elif not st[nome].get('saida_sha256') and os.path.getsize(tor) > os.path.getsize(bak):
            log('WARNING: the game file differs from the backup but looks like a translated file (bigger) with no record: '
                'backup NOT replaced. Use "Restore original" first, then "Backup original" again.')
        else:
            ts = time.strftime('%Y%m%d_%H%M%S')
            log('The game file is a DIFFERENT version from the backup (game update?). Renewing the backup ...')
            novo = bak + '.novo'
            shutil.copyfile(tor, novo)
            if os.path.getsize(novo) != os.path.getsize(tor):
                os.remove(novo); raise PonteErro('Failed to copy the new backup (size differs).')
            os.replace(bak, bak + '.antiga_' + ts)
            os.replace(novo, bak)
            st[nome]['backup_sha256'] = sha_tor; st[nome].pop('saida_sha256', None)
            st[nome]['texto_desatualizado'] = True          # texto_original ainda e da versao velha: 'Check game update' precisa rodar
            _salvar_estado(st)
            log('New backup created (%d MB). The old one is now %s.antiga_%s' % (os.path.getsize(bak) // 2**20, os.path.basename(bak), ts))
            log('The unpacked text in "data" still comes from the OLD version: run "Check game update" to bring the new text in (your translations are kept).')
        return bak
    if os.path.isfile(bak):
        log('Backup already exists: %s' % bak)
    else:
        log('Creating backup: %s ...' % bak)
        tmp = bak + '.parcial'
        shutil.copyfile(tor, tmp)
        if os.path.getsize(tmp) != os.path.getsize(tor):
            os.remove(tmp)
            raise PonteErro('Failed to copy the backup (size differs).')
        os.replace(tmp, bak)
        log('Backup created (%d MB).' % (os.path.getsize(bak) // 2**20))
    if 'backup_sha256' not in st[nome]:
        st[nome]['backup_sha256'] = sha256_arquivo(bak)
        _salvar_estado(st)
    return bak


# ---------------------------------------------------------------- UNPACK
def desempacotar(modo='split', max_textos=1000, max_chars=40000, cats=None,
                 so_com_letras=True, assets=None, log=print, prog=lambda x: None):
    """Extrai os textos do backup para texto_original. modo: 'um' ou 'split'."""
    cats = set(cats or CAT_NOMES.keys())
    _zstd()
    uid_de = {}
    manter_cats = manter_nomes()
    textos, uid_cat = [], []
    tors_man = []
    total_tabs = 0
    for k, nome in enumerate(TORS):
        bak = garantir_backup(nome, assets, log)
        log('Reading %s ...' % os.path.basename(bak))
        tabelas = []
        with open(bak, 'rb') as f:
            slots = ler_tabela(f)
            for i, s in enumerate(slots):
                if i % 200 == 0:
                    prog((k + i / max(1, len(slots))) / len(TORS) * 0.8)
                d = ler_dados(f, s)
                p = parse_stb(d)
                if p is None:
                    continue
                cab7, metas, txts = p
                hx = '%016x' % s['h']
                cat = classificar(hx, metas)
                uids = []
                marc = marcar_nomes(cat, metas, txts) if cat in manter_cats else None
                for j_, t in enumerate(txts):
                    u = -1
                    if cat in cats and t and not (marc and marc[j_]):
                        tx = t.decode('utf-8')
                        if (not so_com_letras) or any(c.isalpha() for c in tx):
                            u = uid_de.get(tx)
                            if u is None:
                                u = len(textos)
                                uid_de[tx] = u
                                textos.append(tx)
                                uid_cat.append(cat)
                    uids.append(u)
                tabelas.append(dict(hash=hx, n=len(metas), sig=assinatura(metas), cat=cat, uids=uids))
        tors_man.append(dict(nome=nome, backup_tamanho=os.path.getsize(bak), tabelas=tabelas))
        total_tabs += len(tabelas)
        log('  %d text tables found.' % len(tabelas))
    log('Unique texts to translate: %d (%d characters).' % (len(textos), sum(len(t) for t in textos)))

    # os codigos U dependem da versao do jogo: guarda a numeracao de agora para realinhar a traducao depois de extrair
    antigo = ler_traducoes(ORIG, lambda *a: None) if (cats == set(CAT_NOMES) and so_com_letras and os.path.isdir(ORIG) and os.path.isdir(TRAD)
                                                      and any(n.lower().endswith('.txt') for n in os.listdir(TRAD))) else {}
    if antigo and all(u < len(textos) and textos[u] == t for u, t in antigo.items()): antigo = {}
    if antigo:              # copia de seguranca ANTES de mudar qualquer coisa; so apagada a marca quando tudo terminar
        import ponte_update
        ponte_update.preparar_realinhamento(antigo, log)
    # escreve arquivos
    os.makedirs(ORIG, exist_ok=True)
    os.makedirs(TRAD, exist_ok=True)
    for nome in os.listdir(ORIG):
        if nome.lower().endswith('.txt'):
            os.remove(os.path.join(ORIG, nome))
    def linha(u): return 'U%07d\t%s\n' % (u, esc(textos[u]))
    arquivos = []
    if modo == 'um':
        nome = 'todos_os_textos.txt'
        with open(os.path.join(ORIG, nome), 'w', encoding='utf-8', newline='\n') as f:
            for u in range(len(textos)):
                f.write(linha(u))
        arquivos.append(nome)
    else:
        por_cat = collections.OrderedDict((c, []) for c in CAT_NOMES)
        for u, c in enumerate(uid_cat):
            por_cat[c].append(u)
        for c, lst in por_cat.items():
            if not lst:
                continue
            idx, i = 0, 0
            while i < len(lst):
                idx += 1
                nome = '%s_%04d.txt' % (c, idx)
                n = ch = 0
                with open(os.path.join(ORIG, nome), 'w', encoding='utf-8', newline='\n') as f:
                    while i < len(lst) and n < max_textos and (n == 0 or ch < max_chars):
                        ln = linha(lst[i])
                        f.write(ln); n += 1; ch += len(ln); i += 1
                arquivos.append(nome)
    prog(0.95)
    os.makedirs(DADOS, exist_ok=True)
    with gzip.open(MANIFESTO, 'wt', encoding='utf-8') as f:
        json.dump(dict(versao=1, n_uid=len(textos), tors=tors_man), f)
    st = _estado()
    if any(isinstance(v, dict) and v.pop('texto_desatualizado', None) for v in st.values()): _salvar_estado(st)
    if antigo: ponte_update.realinhar_pendente(log)
    log('Done: %d file(s) in %s' % (len(arquivos), ORIG))
    log('Translate and save the files (same format) in: %s' % TRAD)
    prog(1.0)
    return dict(arquivos=len(arquivos), textos=len(textos), tabelas=total_tabs)


def ler_traducoes_arquivo(caminho):
    """{uid: texto cru} de um arquivo so (uma linha por texto)."""
    d = {}
    with open(caminho, 'r', encoding='utf-8-sig', errors='replace', newline='') as f:
        for ln in f:
            m = RE_CHAVE.match(ln.rstrip('\r\n'))
            if m: d[int(m.group(1))] = unesc(m.group(2))
    return d


def ler_traducoes(pasta, log=print):
    trad = {}
    arqs = []
    for raiz, _, nomes in os.walk(pasta):
        for n in nomes:
            if n.lower().endswith(('.txt', '.tsv')) and not n.startswith('_'):
                arqs.append(os.path.join(raiz, n))
    arqs.sort()
    for a in arqs:
        atual = None
        buf = []
        def fecha():
            if atual is not None:
                trad[atual] = unesc(''.join(buf))
        with open(a, 'r', encoding='utf-8-sig', errors='replace', newline='') as f:
            for ln in f:
                ln = ln.rstrip('\r\n')
                m = RE_CHAVE.match(ln)
                if m:
                    fecha()
                    atual = int(m.group(1)); buf = [m.group(2)]
                elif atual is not None and ln != '':
                    buf.append('\\n' + ln)       # quebra de linha real no meio do texto
            fecha()
    log('Translations read: %d texts in %d file(s).' % (len(trad), len(arqs)))
    return trad


# ---------------------------------------------------------------- REPACK
# O jogo confere uma assinatura do indice do arquivo (ft.sig) e ela cobre o tamanho COMPRIMIDO de cada
# bloco. Por isso cada tabela e regravada no mesmo lugar, com o tamanho comprimido exatamente igual ao
# original (o que sobra e preenchido com um quadro "skippable" do zstd). O tamanho descomprimido,
# o conteudo, o crc e a posicao podem mudar sem problema.

_ECO = re.compile(r'^\s*(?:\d+\s*)?(?:\t|<TAB>)\s*')


def ler_curtas():
    d = ler_traducoes(CURTO, lambda *a: None) if os.path.isdir(CURTO) else {}
    for u, t in list(d.items()):
        while True:                                   # tira um eco 'N<TAB>' que o modelo copiou para dentro do texto
            n = _ECO.sub('', t, count=1)
            if n == t: break
            t = n
        d[u] = t
    return d


def comprimido_com(comp, cab7, metas, txts, aplicar):
    """Tamanho comprimido da tabela com as linhas de 'aplicar' {indice: bytes} trocadas."""
    novos = list(txts)
    for j, b in aplicar.items():
        novos[j] = b
    return len(comp.compress(montar_stb(cab7, metas, novos)))


def _pad_ok(sobra):
    return sobra == 0 or sobra >= 8


def _preencher(cz, alvo):
    sobra = alvo - len(cz)
    if sobra == 0:
        return cz
    return cz + struct.pack('<II', 0x184D2A50, sobra - 8) + b'\0' * (sobra - 8)


def _encaixar_tabela(comp, cab7, metas, txts, cand, cs_alvo):
    """cand: lista [(indice, bytes_novos)] ordenada da maior para a menor penalidade.
    Devolve (bloco_comprimido_ja_preenchido, tamanho_descomprimido, aplicadas) ou None se nem o original cabe."""
    def monta(k):
        novos = list(txts)
        for j, b in cand[k:]:
            novos[j] = b
        return montar_stb(cab7, metas, novos)
    def tenta(k):
        un = monta(k)
        cz = comp.compress(un)
        return (cz, len(un)) if len(cz) <= cs_alvo else None
    n = len(cand)
    r = tenta(0)
    if r is not None:
        k = 0
    else:
      if tenta(n) is not None:
        lo, hi = 0, n              # menor k que cabe (k=n: nada traduzido)
        while lo < hi:
            mid = (lo + hi) // 2
            if tenta(mid) is not None:
                hi = mid
            else:
                lo = mid + 1
        k = lo
      else:
        # o original recomprimido ja passa do limite: so cabe se linhas MAIS CURTAS compensarem
        enc = [i for i, (j, b) in enumerate(cand) if len(b) < len(txts[j])]
        if not enc:
            return None
        base_idx = sorted(range(n), key=lambda i: len(cand[i][1]) - len(txts[cand[i][0]]))
        def tenta_set(m):          # aplica as m linhas de menor crescimento
            ids = set(base_idx[:m])
            novos = list(txts)
            for i in ids:
                j, b = cand[i]; novos[j] = b
            un = montar_stb(cab7, metas, novos); cz = comp.compress(un)
            return (cz, len(un)) if len(cz) <= cs_alvo else None
        lo, hi = len(enc), 0
        if tenta_set(len(enc)) is None:
            return None
        lo, hi = len(enc), n
        while lo < hi:
            mid = (lo + hi + 1) // 2
            if tenta_set(mid) is not None:
                lo = mid
            else:
                hi = mid - 1
        m = lo
        while m >= len(enc):
            r = tenta_set(m)
            if r is not None and _pad_ok(cs_alvo - len(r[0])):
                return _preencher(r[0], cs_alvo), r[1], m
            m -= 1
        return None
    while k <= n:
        r = tenta(k)
        if r is not None and _pad_ok(cs_alvo - len(r[0])):
            return _preencher(r[0], cs_alvo), r[1], n - k
        k += 1
    return None


def _chave(metas):
    """Chave de uma tabela independente do idioma: ids na ordem, sem repetir (o frances traz linhas extras de genero)."""
    vistos, o = set(), []
    for m in metas:
        k = bytes(m[:8])
        if k not in vistos:
            vistos.add(k); o.append(k)
    return tuple(o)


def _ck(m):
    return bytes(m[:8]) + bytes(m[9:10])


def _mapa_idioma(bak_en, bak_x, hashes_en, log=print, ultimo=False):
    """Casa as tabelas do arquivo de outro idioma com as do ingles.
    -> {hash_en: dict(sx=slot, txt_en=[bytes], idx={id8: indice_en}, aprox=bool)}
    1o casamento exato (mesmos ids, sem repetir); depois aproximado (>=85% dos ids, so tabelas com 10+ linhas,
    melhor candidato claramente melhor que o segundo)."""
    with open(bak_en, 'rb') as fe, open(bak_x, 'rb') as fx:
        se = {s_['h']: s_ for s_ in ler_tabela(fe)}
        chaves, en_info = {}, {}
        for h in hashes_en:
            s_ = se.get(h)
            if s_ is None:
                continue
            p = parse_stb(ler_dados(fe, s_))
            if p is None:
                continue
            idx = {}
            for i, m in enumerate(p[1]):
                idx.setdefault(bytes(m[:8]), i)
            info = dict(txt_en=p[2], idx=idx, aprox=False)
            chaves[_chave(p[1])] = (h, info)
            en_info[h] = (info, set(_ck(m) for m in p[1]), len(p[1]))
        log('Matching tables of the other language (%d wanted) ...' % len(chaves))
        out, fr = {}, []
        slots_x = ler_tabela(fx)
        if ultimo:                                        # duplicatas (arquivo ja traduzido): so a entrada mais nova de cada hash
            slots_x = list({s_['h']: s_ for s_ in slots_x}.values())
        for sx in slots_x:
            try:
                p = parse_stb(ler_dados(fx, sx))
            except Exception:
                continue
            if p is None:
                continue
            ent = chaves.get(_chave(p[1]))
            if ent is not None and (ent[0] not in out or ultimo):   # ultimo: entrada duplicada (a mais nova) vale
                out[ent[0]] = dict(ent[1], sx=sx)
            else:
                fr.append((sx, set(_ck(m) for m in p[1]), len(p[1]), {bytes(m[:8]) for m in p[1]}))
        usados = set()
        for h, (info, sk, n) in en_info.items():
            if h in out or n < 10:
                continue
            melhor, segundo, bx = 0.0, 0.0, None
            for sx, sf, nf, _ids in fr:
                if nf < n * 0.9 or nf > n * 4 or id(sx) in usados:
                    continue
                inter = len(sk & sf)
                if inter < 0.85 * len(sk):
                    continue
                j = inter / len(sk | sf)
                if j > melhor:
                    segundo, melhor, bx = melhor, j, sx
                elif j > segundo:
                    segundo = j
            if bx is not None and melhor >= 0.85 and melhor - segundo >= 0.05:
                out[h] = dict(info, sx=bx, aprox=True)
                usados.add(id(bx))
        # 2a passada: tabelas que no outro idioma tem menos linhas (ex.: codex e conquistas do alemao): a tabela de la
        # e quase um SUBCONJUNTO da inglesa (>=90% dos ids dela existem em ingles e cobrem >=50% da inglesa)
        for h, (info, sk, n) in en_info.items():
            if h in out or n < 10:
                continue
            ids_en = set(info['idx'])
            cands = []
            for sx, sf, nf, ids_f in fr:
                if id(sx) in usados or not ids_f:
                    continue
                inter = len(ids_en & ids_f)
                if inter >= 0.5 * len(ids_en) and inter >= 0.9 * len(ids_f):
                    cands.append((inter, sx))
            cands.sort(key=lambda c: -c[0])
            if cands and (len(cands) == 1 or cands[1][0] < 0.5 * cands[0][0]):
                out[h] = dict(info, sx=cands[0][1], aprox=True)
                usados.add(id(cands[0][1]))
        return out


def _gravar_anexos(tmp, bak, anex, log=print):
    """Grava cada tabela nova no FIM do arquivo e registra uma entrada DUPLICADA (mesmo hash) na tabela MYP,
    deixando as entradas originais intactas (teste N/O no jogo: funciona, sem limite de tamanho)."""
    if not anex:
        return
    with open(tmp, 'r+b') as f:
        _, _, _, toff, cap, cnt = struct.unpack('<4sIIQII', f.read(28))
        ult, off = None, toff
        while off:                                       # acha o ultimo bloco da tabela
            f.seek(off); n, nxt = struct.unpack('<IQ', f.read(12))
            ult = (off, n, nxt); off = nxt
        f.seek(0, 2)
        ents = []
        for s, corpo, us in anex:
            with open(bak, 'rb') as fo:
                fo.seek(s['o']); hd = fo.read(s['hl'])
            o = f.tell(); f.write(hd + corpo)
            ents.append(struct.pack('<QIIIQIH', o, s['hl'], len(corpo), us, s['h'], s['crc'], s['comp']))
        k = 0
        prev = ult[0]
        while k < len(ents):                              # blocos novos encadeados, 1000 entradas cada
            f.seek(0, 2); ini = f.tell()
            lote = ents[k:k + 1000]; k += len(lote)
            f.write(struct.pack('<IQ', 1000, 0))
            f.write(b''.join(lote) + b'\0' * (34 * (1000 - len(lote))))
            f.seek(prev + 4); f.write(struct.pack('<Q', ini))
            prev = ini
    # confere: originais intactas, duplicadas coerentes
    with open(tmp, 'rb') as fv, open(bak, 'rb') as fo:
        sv = ler_tabela(fv); so = ler_tabela(fo)
        if len(sv) != len(so) + len(anex):
            raise PonteErro('Verification failed: the number of entries is wrong.')
        for a_, b_ in zip(sv, so):
            if (a_['h'], a_['o'], a_['cs'], a_['us'], a_['hl'], a_['crc'], a_['comp']) != (b_['h'], b_['o'], b_['cs'], b_['us'], b_['hl'], b_['crc'], b_['comp']):
                raise PonteErro('Verification failed: an original entry changed (%016x).' % a_['h'])
        for a_ in sv[len(so):]:
            d = ler_dados(fv, a_)
            if len(d) != a_['us'] or (a_['comp'] == 1 and parse_stb(d) is None):
                raise PonteErro('Verification failed: new table %016x is invalid.' % a_['h'])
    log('Appended %d tables as duplicate entries (no size limit).' % len(anex))


def empacotar(pasta_trad=None, validar=True, forcar=False, assets=None, log=print, prog=lambda x: None, cats=None, idioma='en-us', ingles_resto=None, anexar=True, saida_dir=None):
    """Aplica as traducoes sobre o BACKUP e instala o resultado no lugar do .tor do jogo.
    cats: categorias a aplicar (None = todas). Cada tabela e regravada no lugar, com o mesmo tamanho comprimido.
    saida_dir: se informado, o arquivo pronto e gravado ali (nome do jogo) e o jogo NAO e alterado (usado pelo export em zip)."""
    if saida_dir: anexar = True; forcar = True
    zs = _zstd()
    manter_cats = manter_nomes()
    pasta_trad = pasta_trad or TRAD
    ingles_resto = bool(ingles_resto) and idioma != 'en-us'   # opcional: no arquivo de outro idioma, o que nao foi traduzido volta para o ingles
    cats = set(cats) if cats else set(CAT_NOMES.keys())
    anexar = bool(anexar)   # novo metodo: entrada duplicada no fim do arquivo, sem limite de tamanho (vale para qualquer idioma)
    if not os.path.isfile(MANIFESTO):
        raise PonteErro('Manifest not found. Run UNPACK first.')
    with gzip.open(MANIFESTO, 'rt', encoding='utf-8') as f:
        man = json.load(f)
    trad = ler_traducoes(pasta_trad, log)
    if not trad:
        raise PonteErro('No translation found in %s' % pasta_trad)
    st = _estado()
    avisos = []
    resumo = dict(aplicados=0, rejeitados=0, tabelas=0, tabelas_cheias=0, tabelas_parciais=0,
                  tabelas_intactas=0, linhas_candidatas=0)
    por_cat = {}
    comp = zs.ZstdCompressor(level=(12 if anexar else 22), write_checksum=False)
    curtas = {} if anexar else ler_curtas()
    if curtas:
        log('Shortened versions available: %d (used only where the normal translation does not fit).' % len(curtas))
    for k, tm in enumerate(man['tors']):
        nome_en = tm['nome']
        outro = idioma != 'en-us'
        nome = nome_en.replace('en-us', idioma) if outro else nome_en
        tor = caminho_tor(nome, assets)
        bak = tor + '.backup'
        bak_en = caminho_tor(nome_en, assets) + '.backup'
        if outro:
            if not os.path.isfile(tor) and not os.path.isfile(bak):
                raise PonteErro('Game file not found: %s (is the game set to this language and downloaded?)' % tor)
            garantir_backup(nome, assets, log)
            st = _estado()
            if not os.path.isfile(bak_en):
                raise PonteErro('English backup not found: %s' % bak_en)
        if not os.path.isfile(bak):
            raise PonteErro('Backup not found: %s' % bak)
        if not outro and os.path.getsize(bak) != tm['backup_tamanho']:
            raise PonteErro('The backup changed since UNPACK. Run UNPACK again.')
        if os.path.isfile(tor) and not forcar:
            atual = sha256_arquivo(tor)
            conhecidos = {st.get(nome, {}).get('backup_sha256'), st.get(nome, {}).get('saida_sha256')}
            if atual not in conhecidos:
                raise PonteErro('The game file changed since the backup (game update?). To keep the patch, delete the .backup files and the "dados" folder and run UNPACK again. To ignore this warning, use "forcar".')
        log('Building %s (categories: %s) ...' % (nome, ', '.join(c for c in CAT_NOMES if c in cats)))
        tmp = (os.path.join(saida_dir, nome) if saida_dir else tor) + '.ponte_tmp'
        shutil.copyfile(bak, tmp)
        try:
            feitas = []
            anex = []
            mapa = None
            if outro:
                hs = {int(t_['hash'], 16) for t_ in tm['tabelas']
                      if ingles_resto or (t_.get('cat') in cats and any(u_ >= 0 and u_ in trad for u_ in t_['uids']))}
                mapa = _mapa_idioma(bak_en, bak, hs, log)
                log('Tables found in this language: %d of %d.' % (len(mapa), len(hs)))
            with open(bak, 'rb') as fo, open(tmp, 'r+b') as fn:
                slots = {s['h']: s for s in ler_tabela(fo)}
                tabs = tm['tabelas']
                for i, t in enumerate(tabs):
                    if i % 20 == 0:
                        prog(0.05 + 0.85 * (k + i / max(1, len(tabs))) / len(man['tors']))
                    usa_trad = t.get('cat') in cats and any(u >= 0 and u in trad for u in t['uids'])
                    if not usa_trad and not (outro and ingles_resto):
                        continue
                    ent = None
                    if outro:
                        ent = mapa.get(int(t['hash'], 16))
                        if ent is None:
                            resumo['tabelas_intactas'] += 1
                            avisos.append('table %s (%s): no counterpart in this language, left as is' % (t['hash'], t['cat']))
                            continue
                        s = ent['sx']
                    else:
                        s = slots.get(int(t['hash'], 16))
                        if s is None:
                            raise PonteErro('Table %s does not exist in the backup.' % t['hash'])
                    if s['comp'] != 1 and not anexar:
                        # bloco guardado sem compressao: nao da para mudar o tamanho, fica como esta
                        resumo['tabelas_intactas'] += 1
                        avisos.append('table %s (%s): stored uncompressed, left untouched' % (t['hash'], t['cat']))
                        continue
                    p = parse_stb(ler_dados(fo, s))
                    if p is None or (not outro and (len(p[1]) != t['n'] or assinatura(p[1]) != t['sig'])):
                        raise PonteErro('Table %s does not match the manifest. Run UNPACK again.' % t['hash'])
                    cab7, metas, txts = p
                    marc_ = marcar_nomes(t['cat'], metas, txts) if t['cat'] in manter_cats else None
                    cand = []
                    for j in range(len(metas)):
                        if outro:
                            je = ent['idx'].get(bytes(metas[j][:8]))
                            if je is None:
                                continue
                            u = t['uids'][je]
                            orig = ent['txt_en'][je].decode('utf-8')
                        else:
                            u = t['uids'][j]
                            orig = txts[j].decode('utf-8')
                        if u < 0:
                            continue
                        pular_nome = bool(marc_ and marc_[j])      # nome fica no original
                        if usa_trad and u in trad and not pular_nome:
                            novo = trad[u]
                        elif outro and ingles_resto:
                            novo = orig                      # sem traducao: texto em ingles no lugar do idioma do arquivo
                        else:
                            continue
                        if not outro and novo == orig:
                            continue
                        if outro and novo.encode('utf-8') == txts[j]:
                            continue
                        if outro and ent['aprox']:
                            # tabela casada por aproximacao: confere se a linha do idioma e compativel com a inglesa
                            a_, b_ = len(txts[j]), max(1, len(orig.encode('utf-8')))
                            if collections.Counter(RE_MARC.findall(txts[j].decode('utf-8', 'replace'))) != collections.Counter(RE_MARC.findall(orig)) \
                                    or not (0.25 <= a_ / b_ <= 4.0):
                                resumo['rejeitados'] += 1
                                continue
                        if not novo.strip() and not (usa_trad and u in trad):
                            continue                       # preenchimento com ingles vazio: mantem o texto do arquivo
                        if not novo.strip():
                            resumo['rejeitados'] += 1
                            avisos.append('U%07d: empty translation, original kept' % u)
                            continue
                        if validar and collections.Counter(RE_MARC.findall(orig)) != collections.Counter(RE_MARC.findall(novo)):
                            resumo['rejeitados'] += 1
                            avisos.append('U%07d: <<...>> placeholders differ, original kept | %s' % (u, esc(orig)[:80]))
                            continue
                        cand.append((j, novo.encode('utf-8'), u))
                    if not cand:
                        continue
                    if anexar:
                        novos_t = list(txts)
                        for j_, b_, _u in cand:
                            novos_t[j_] = b_
                        raw_ = montar_stb(cab7, metas, novos_t)
                        corpo_ = comp.compress(raw_) if s['comp'] == 1 else raw_
                        anex.append((s, corpo_, len(raw_)))
                        ca = por_cat.setdefault(t['cat'], dict(tabelas=0, cheias=0, parciais=0, intactas=0, linhas=0, aplicadas=0))
                        ca['tabelas'] += 1; ca['linhas'] += len(cand); ca['cheias'] += 1; ca['aplicadas'] += len(cand)
                        resumo['linhas_candidatas'] += len(cand); resumo['aplicados'] += len(cand)
                        resumo['tabelas'] += 1; resumo['tabelas_cheias'] += 1
                        continue
                    # reverte primeiro as linhas que mais crescem (menos linhas perdidas para caber)
                    cand.sort(key=lambda c: -(len(c[1]) - len(txts[c[0]])))
                    cand3 = cand
                    cand = [(j_, b_) for j_, b_, _u in cand3]
                    ca = por_cat.setdefault(t['cat'], dict(tabelas=0, cheias=0, parciais=0, intactas=0, linhas=0, aplicadas=0))
                    ca['tabelas'] += 1; ca['linhas'] += len(cand)
                    resumo['linhas_candidatas'] += len(cand)
                    r = _encaixar_tabela(comp, cab7, metas, txts, cand, s['cs'])
                    if curtas and (r is None or r[2] < len(cand)) and any(u_ in curtas for _j, _b, u_ in cand3):
                        cc = []
                        for j_, b_, u_ in cand3:
                            sb_ = curtas[u_].encode('utf-8') if u_ in curtas else b_
                            cc.append((j_, sb_ if len(sb_) < len(b_) else b_))
                        cc.sort(key=lambda c: -(len(c[1]) - len(txts[c[0]])))
                        r2 = _encaixar_tabela(comp, cab7, metas, txts, cc, s['cs'])
                        if r2 is not None and (r is None or r2[2] > r[2]):
                            r = r2
                    if r is None or r[2] == 0:
                        resumo['tabelas_intactas'] += 1; ca['intactas'] += 1
                        avisos.append('table %s (%s): does not fit in the original size, left as is' % (t['hash'], t['cat']))
                        continue
                    bloco, us, aplic = r
                    fn.seek(s['o'] + s['hl']); fn.write(bloco)
                    fn.seek(s['pos'] + 16); fn.write(struct.pack('<I', us))
                    feitas.append((s['h'], us, aplic, aplic == len(cand)))
                    resumo['aplicados'] += aplic; ca['aplicadas'] += aplic
                    resumo['tabelas'] += 1
                    if aplic == len(cand):
                        resumo['tabelas_cheias'] += 1; ca['cheias'] += 1
                    else:
                        resumo['tabelas_parciais'] += 1; ca['parciais'] += 1
                        resumo['rejeitados'] += len(cand) - aplic
            if anexar:
                _gravar_anexos(tmp, bak, anex, log)
                if saida_dir:
                    os.replace(tmp, os.path.join(saida_dir, nome))
                    continue
                try:
                    os.replace(tmp, tor)
                except PermissionError:
                    raise PonteErro('Could not replace the game file. Close the game, the launcher and Steam and try again.')
                st.setdefault(nome, {})['saida_sha256'] = sha256_arquivo(tor)
                _salvar_estado(st)
                continue
            log('Verifying ...')
            if os.path.getsize(tmp) != os.path.getsize(bak):
                raise PonteErro('Verification failed: the file size changed.')
            def conferir():
                ruins = []
                with open(tmp, 'rb') as fv, open(bak, 'rb') as fo2:
                    sv = ler_tabela(fv); so = ler_tabela(fo2)
                    if len(sv) != len(so):
                        raise PonteErro('Verification failed: the number of entries changed.')
                    mod = {x[0] for x in feitas}
                    for a_, b_ in zip(sv, so):
                        if a_['h'] != b_['h'] or a_['o'] != b_['o'] or a_['cs'] != b_['cs'] or a_['hl'] != b_['hl'] or a_['crc'] != b_['crc']:
                            raise PonteErro('Verification failed: the index of table %016x changed.' % a_['h'])
                        if a_['h'] in mod:
                            try:
                                ok_ = parse_stb(ler_dados(fv, a_)) is not None and len(ler_dados(fv, a_)) == a_['us']
                            except Exception:
                                ok_ = False
                            if not ok_:
                                ruins.append((a_, b_))
                return ruins
            ruins = conferir()
            if ruins:
                # rede de seguranca: tabela que nao confere volta ao conteudo original
                log('%d table(s) failed the check and were put back to the original.' % len(ruins))
                with open(tmp, 'r+b') as fn2, open(bak, 'rb') as fo3:
                    for a_, b_ in ruins:
                        fo3.seek(b_['o'] + b_['hl']); orig_bytes = fo3.read(b_['cs'])
                        fn2.seek(a_['o'] + a_['hl']); fn2.write(orig_bytes)
                        fn2.seek(a_['pos'] + 16); fn2.write(struct.pack('<I', b_['us']))
                        avisos.append('table %016x: failed the check, original restored' % a_['h'])
                        for x in feitas:
                            if x[0] == a_['h']:
                                resumo['aplicados'] -= x[2]
                                if x[3]: resumo['tabelas_cheias'] -= 1
                                else: resumo['tabelas_parciais'] -= 1
                        resumo['tabelas'] -= 1; resumo['tabelas_intactas'] += 1
                if conferir():
                    raise PonteErro('Verification failed even after restoring the failing tables.')
            try:
                os.replace(tmp, tor)
            except PermissionError:
                raise PonteErro('Could not replace the game file. Close the game, the launcher and Steam and try again.')
            st.setdefault(nome, {})['saida_sha256'] = sha256_arquivo(tor)
            _salvar_estado(st)
        finally:
            if os.path.isfile(tmp):
                try: os.remove(tmp)
                except OSError: pass
    rel = os.path.join(AQUI, 'repack_relatorio.txt')
    with open(rel, 'w', encoding='utf-8') as f:
        f.write('Texts applied: %d of %d candidates\nTables rewritten: %d (full: %d, partial: %d), left as is: %d\n\n' %
                (resumo['aplicados'], resumo['linhas_candidatas'], resumo['tabelas'], resumo['tabelas_cheias'],
                 resumo['tabelas_parciais'], resumo['tabelas_intactas']))
        for c, v in por_cat.items():
            f.write('%s: tables %d (full %d, partial %d, intact %d), texts %d of %d\n' %
                    (c, v['tabelas'], v['cheias'], v['parciais'], v['intactas'], v['aplicadas'], v['linhas']))
        f.write('\n' + '\n'.join(avisos[:5000]))
    log('Done: %d of %d texts applied in %d tables (%d full, %d partial, %d left as is). See repack_relatorio.txt.' %
        (resumo['aplicados'], resumo['linhas_candidatas'], resumo['tabelas'], resumo['tabelas_cheias'],
         resumo['tabelas_parciais'], resumo['tabelas_intactas']))
    prog(1.0)
    return resumo


def restaurar(assets=None, log=print, idioma='en-us'):
    st = _estado()
    for nome in [n_.replace('en-us', idioma) for n_ in TORS]:
        tor = caminho_tor(nome, assets)
        bak = tor + '.backup'
        if not os.path.isfile(bak):
            if idioma != 'en-us':
                log('No backup yet for %s (file was never changed): nothing to restore.' % nome)
                continue
            raise PonteErro('Backup not found: %s' % bak)
        tmp = tor + '.ponte_tmp'
        shutil.copyfile(bak, tmp)
        try:
            os.replace(tmp, tor)
        except PermissionError:
            os.remove(tmp)
            raise PonteErro('Close the game, the launcher and Steam and try again.')
        st.setdefault(nome, {}).pop('saida_sha256', None)
        log('Restored: %s' % nome)
    _salvar_estado(st)



# ------------------------------------------------------------------ pacote .zip da traducao
def exportar_zip(destino, idioma='en-us', cats=None, ingles_resto=None, log=print, prog=lambda x: None):
    """Gera um .zip para extrair na pasta do jogo: so o arquivo de texto ja traduzido (Assets\\swtor_<idioma>_global_1.tor).
    Funciona sem a ferramenta. O arquivo do jogo NAO e alterado. Para continuar editando, use importar_zip."""
    import tempfile, zipfile
    n_trad = [n for n in os.listdir(TRAD) if n.lower().endswith('.txt')] if os.path.isdir(TRAD) else []
    if not n_trad:
        raise PonteErro('Nothing to export: there are no translated files yet.')
    pasta_tmp = tempfile.mkdtemp(prefix='export_', dir=os.path.dirname(os.path.abspath(destino)) or None)
    try:
        log('Building the translated game file (%s) ...' % idioma)
        empacotar(log=log, prog=lambda x: prog(x * 0.8), cats=cats, idioma=idioma, ingles_resto=ingles_resto, saida_dir=pasta_tmp)
        nomes = [n.replace('en-us', idioma) for n in TORS]
        tmp_zip = destino + '.tmp'
        with zipfile.ZipFile(tmp_zip, 'w', zipfile.ZIP_DEFLATED, compresslevel=6) as z:
            for n in nomes:
                z.write(os.path.join(pasta_tmp, n), 'Assets/' + n)
        os.replace(tmp_zip, destino)
    finally:
        shutil.rmtree(pasta_tmp, ignore_errors=True)
        if os.path.isfile(destino + '.tmp'):
            try: os.remove(destino + '.tmp')
            except OSError: pass
    prog(1.0)
    log('Translation package saved: %s (%.1f MB). Extract it into the game folder (overwrite) to use it.' % (destino, os.path.getsize(destino) / 1e6))
    return destino


def importar_zip(caminho, log=print, prog=lambda x: None):
    """Le o arquivo de texto traduzido de dentro de um .zip gerado por exportar_zip e desempacota a traducao de volta
    para texto_traduzido (+ progresso), como se tivesse sido feita aqui. Precisa do texto original ja extraido
    (Unpack game text). O glossario nao faz parte do pacote."""
    import tempfile, zipfile
    if not zipfile.is_zipfile(caminho): raise PonteErro('This file is not a zip.')
    if not (os.path.isfile(MANIFESTO) and os.path.isdir(ORIG) and any(n.lower().endswith('.txt') for n in os.listdir(ORIG))):
        raise PonteErro('The original text is not unpacked yet. Run "Backup original" and "Unpack game text" first (with the ORIGINAL game file), then load the zip.')
    with gzip.open(MANIFESTO, 'rt', encoding='utf-8') as f:
        man = json.load(f)
    tm = man['tors'][0]
    tmp = tempfile.mkdtemp(prefix='import_', dir=AQUI)
    try:
        with zipfile.ZipFile(caminho) as z:
            cand = [n for n in z.namelist() if re.search(r'(^|/)swtor_[a-z]{2}-[a-z]{2}_global_1\.tor$', n)]
            if not cand: raise PonteErro('This zip has no game text file (swtor_<language>_global_1.tor).')
            membro = cand[0]
            idioma = re.search(r'swtor_([a-z]{2}-[a-z]{2})_global_1', membro).group(1)
            arq = os.path.join(tmp, 'texto.tor')
            log('Reading %s from the zip ...' % membro)
            with z.open(membro) as a, open(arq, 'wb') as b: shutil.copyfileobj(a, b)
        prog(0.15)
        orig = ler_traducoes(ORIG, lambda *a: None)
        novos = {}                                        # uid -> traducao
        with open(arq, 'rb') as fx:
            if idioma == 'en-us':
                slots = {}
                for s_ in ler_tabela(fx): slots[s_['h']] = s_                    # duplicata mais nova vale
                mapa = None
            else:
                bak_en = caminho_tor(TORS[0]) + '.backup'
                if not os.path.isfile(bak_en): raise PonteErro('English backup not found: %s' % bak_en)
                hs = {int(t_['hash'], 16) for t_ in tm['tabelas']}
                mapa = _mapa_idioma(bak_en, arq, hs, log, ultimo=True)
            achadas = 0
            for i, t in enumerate(tm['tabelas']):
                if i % 200 == 0: prog(0.15 + 0.6 * i / max(1, len(tm['tabelas'])))
                h = int(t['hash'], 16)
                if mapa is None:
                    s_ = slots.get(h)
                    if s_ is None: continue
                    p = parse_stb(ler_dados(fx, s_))
                    if p is None or len(p[1]) != t['n']: continue
                    for j, txt in enumerate(p[2]):
                        u = t['uids'][j]
                        if u >= 0 and u not in novos: novos[u] = txt.decode('utf-8', 'replace')
                else:
                    ent = mapa.get(h)
                    if ent is None: continue
                    p = parse_stb(ler_dados(fx, ent['sx']))
                    if p is None: continue
                    for j, m in enumerate(p[1]):
                        je = ent['idx'].get(bytes(m[:8]))
                        if je is None: continue
                        u = t['uids'][je]
                        if u >= 0 and u not in novos: novos[u] = p[2][j].decode('utf-8', 'replace')
                achadas += 1
        trad = {u: v for u, v in novos.items() if u in orig and v != orig[u]}
        if not trad:
            raise PonteErro('No translation found in this zip (every text equals the original). Is it the right game version?')
        log('Tables read: %d of %d | translated texts recovered: %d' % (achadas, len(tm['tabelas']), len(trad)))
        # reescreve texto_traduzido (mesmos arquivos de texto_original) e o progresso
        novo_trad = os.path.join(tmp, 'texto_traduzido'); os.makedirs(novo_trad)
        arquivos = sorted(n for n in os.listdir(ORIG) if n.lower().endswith('.txt') and not n.startswith('_'))
        for k, nm in enumerate(arquivos):
            with open(os.path.join(ORIG, nm), 'r', encoding='utf-8-sig', newline='') as f:
                linhas = f.read().split('\n')
            saida, mudou = [], False
            for ln in linhas:
                m_ = re.match(r'^U(\d+)\t', ln)
                if m_ and int(m_.group(1)) in trad:
                    saida.append('U%s\t%s' % (m_.group(1), esc(trad[int(m_.group(1))]))); mudou = True
                else:
                    saida.append(ln)
            if mudou:
                with open(os.path.join(novo_trad, nm), 'w', encoding='utf-8', newline='') as f: f.write('\n'.join(saida))
            if k % 100 == 0: prog(0.75 + 0.2 * k / max(1, len(arquivos)))
        if os.path.isdir(TRAD): shutil.rmtree(TRAD)
        shutil.move(novo_trad, TRAD)
        os.makedirs(DADOS, exist_ok=True)
        with open(os.path.join(DADOS, 'ollama_feitos.txt'), 'w', encoding='ascii') as f:
            f.write(''.join('%d\n' % u for u in sorted(trad)))
        for nm in ('ollama_revisados.txt', 'ollama_falhas.txt', 'revisao_marcadas.txt', 'revisao_marcadas_motivos.txt', 'revisao_marcadas_ativas.txt',
                   'leitor_lidas.txt', 'revisao_pausa.json'):          # marcas e leituras eram da traducao anterior
            p_ = os.path.join(DADOS, nm)
            if os.path.isfile(p_): os.remove(p_)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    prog(1.0)
    log('Translation unpacked from the zip (%s): %d texts in %d files. Click Start / Continue to see what is still pending.' %
        (idioma, len(trad), len(os.listdir(TRAD))))
    return dict(idioma=idioma, textos=len(trad))
