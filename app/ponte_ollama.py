# -*- coding: utf-8 -*-
"""SWTOR Ponte - traducao automatica com Ollama.
Traduz, NO LUGAR, os arquivos da pasta texto_traduzido (copiando os que faltam de texto_original).
Pode ser parado e retomado. Sem argumentos abre a tela; com --cli roda no terminal."""
import os, sys, re, json, time, threading, queue, argparse, shutil, subprocess, collections
import urllib.request, urllib.error
from concurrent.futures import ThreadPoolExecutor, as_completed
import ponte_jogos
import ponte_core as core          # nucleo do jogo ativo (ver ponte_jogos.py)
JOGO = ponte_jogos.ativo()

FEITOS = os.path.join(core.DADOS, 'ollama_feitos.txt')
FALHAS = os.path.join(core.DADOS, 'ollama_falhas.txt')
REVISADOS = os.path.join(core.DADOS, 'ollama_revisados.txt')
GLOSS_FEITOS = os.path.join(core.DADOS, 'ollama_gloss_feitos.txt')    # Glossary fix: linhas ja feitas (para continuar depois de parar)
REV_REFAZER = os.path.join(core.DADOS, 'ollama_refazer_feitos.txt')    # 'Redo review': linhas ja refeitas (para continuar depois de parar)
PAUSA = os.path.join(core.DADOS, 'revisao_pausa.json')    # Review em pausa (ou interrompido sem querer): as opcoes para retomar do mesmo ponto
MARCAS = os.path.join(core.DADOS, 'revisao_marcadas.txt')   # linhas que o usuario marcou no log (link) para voltar ao texto anterior e serem revisadas de novo
REV_FALHAS = os.path.join(core.DADOS, 'ollama_revisao_falhas.txt')     # linhas que o modelo nao conseguiu revisar (sem resposta)
UNID_REV = 240      # linhas por unidade de trabalho da revisao: varios PCs podem trabalhar no MESMO arquivo
GLOSS_DIR = os.path.join(os.path.dirname(core.__file__), 'glossarios')   # um glossario por idioma de destino, junto do modulo do jogo
IDIOMA_ATUAL = ['Brazilian Portuguese']                                       # idioma escolhido em 'Translate to' (a interface atualiza)
LOGS = os.path.join(core.AQUI, 'logs_teste')
CONFIG = os.path.join(core.AQUI, getattr(JOGO, 'CONFIG_ARQ', 'ollama_config.json'))
CHARS_POR_LINHA = 120
ORDEM = ['conversas', 'missoes', 'geral', 'codex', 'conquistas', 'npcs', 'habilidades', 'itens', 'todos']
NOMES = dict(core.CAT_NOMES, todos='All texts (single file)')
RE_LIN = re.compile(r'^U(\d+)\t(.*)$')
RE_NUM = re.compile(r'^\s*(\d+)(?:\t|\s*<TAB>)(.*)$')
RE_ECO = re.compile(r'^\s*(?:\d+\s*)?(?:\t|<TAB>)\s*')


def limpar_eco(t):
    """Tira do inicio um eco do formato ('7<TAB>', '<TAB>' ou tab) que o modelo as vezes copia para dentro do texto."""
    while True:
        n = RE_ECO.sub('', t, count=1)
        if n == t: return t
        t = n

RE_THINK = re.compile(r'<think>.*?</think>', re.S)
RE_ARQ = re.compile(r'^([a-z]+)_\d+\.txt$')

_LANGS = """af:Afrikaans;sq:Albanian;am:Amharic;ar:Arabic;hy:Armenian;as:Assamese;ay:Aymara;az:Azerbaijani;eu:Basque;be:Belarusian;bn:Bengali;bs:Bosnian;br:Breton;bg:Bulgarian;my:Burmese;ca:Catalan;ceb:Cebuano;zh-CN:Chinese (Simplified);zh-TW:Chinese (Traditional);yue:Cantonese;co:Corsican;hr:Croatian;cs:Czech;da:Danish;nl:Dutch;en:English;eo:Esperanto;et:Estonian;fo:Faroese;fil:Filipino;fi:Finnish;fr-FR:French (France);fr-CA:French (Canada);fy:Frisian;gl:Galician;ka:Georgian;de:German;el:Greek;gn:Guarani;gu:Gujarati;ht:Haitian Creole;ha:Hausa;haw:Hawaiian;he:Hebrew;hi:Hindi;hmn:Hmong;hu:Hungarian;is:Icelandic;ig:Igbo;id:Indonesian;ga:Irish;it:Italian;ja:Japanese;jv:Javanese;kn:Kannada;kk:Kazakh;km:Khmer;rw:Kinyarwanda;ko:Korean;ku:Kurdish;ky:Kyrgyz;lo:Lao;la:Latin;lv:Latvian;ln:Lingala;lt:Lithuanian;lb:Luxembourgish;mk:Macedonian;mg:Malagasy;ms:Malay;ml:Malayalam;mt:Maltese;mi:Maori;mr:Marathi;mn:Mongolian;ne:Nepali;no:Norwegian;ny:Nyanja;or:Odia;om:Oromo;ps:Pashto;fa:Persian;pl:Polish;pt-BR:Portuguese (Brazil);pt-PT:Portuguese (Portugal);pa:Punjabi;qu:Quechua;ro:Romanian;ru:Russian;sm:Samoan;sa:Sanskrit;gd:Scottish Gaelic;sr:Serbian;st:Sesotho;sn:Shona;sd:Sindhi;si:Sinhala;sk:Slovak;sl:Slovenian;so:Somali;es-ES:Spanish (Spain);es-419:Spanish (Latin America);su:Sundanese;sw:Swahili;sv:Swedish;tg:Tajik;ta:Tamil;tt:Tatar;te:Telugu;th:Thai;bo:Tibetan;ti:Tigrinya;tr:Turkish;tk:Turkmen;uk:Ukrainian;ur:Urdu;ug:Uyghur;uz:Uzbek;vi:Vietnamese;cy:Welsh;wo:Wolof;xh:Xhosa;yi:Yiddish;yo:Yoruba;zu:Zulu"""
# nome mostrado na tela -> nome usado no pedido ao modelo
IDIOMAS = collections.OrderedDict()
for _par in sorted((x.split(':', 1) for x in _LANGS.split(';')), key=lambda x: x[1]):
    IDIOMAS['%s - %s' % (_par[1], _par[0])] = {'pt-BR': 'Brazilian Portuguese', 'pt-PT': 'European Portuguese',
                                              'es-419': 'Latin American Spanish'}.get(_par[0], _par[1])
_ANTIGOS = {'Português do Brasil': 'pt-BR', 'Português de Portugal': 'pt-PT', 'Español': 'es-ES', 'Français': 'fr-FR',
            'Deutsch': 'de', 'Italiano': 'it', 'Русский': 'ru', 'Polski': 'pl', 'Inglês': 'en'}


def rotulo_idioma(txt):
    """Aceita rotulo, sigla, nome em ingles ou o nome antigo salvo -> rotulo da lista (ou o proprio texto)."""
    t = txt.strip()
    t = _ANTIGOS.get(t, t)
    for rot, nome in IDIOMAS.items():
        if t.lower() in (rot.lower(), rot.rsplit(' - ', 1)[1].lower(), nome.lower()): return rot
    return t


def nome_idioma(txt):
    return IDIOMAS.get(rotulo_idioma(txt), txt.strip())


class Parar(Exception):
    pass


def http(url, caminho, corpo=None, timeout=600):
    dados = json.dumps(corpo).encode('utf-8') if corpo is not None else None
    req = urllib.request.Request(url.rstrip('/') + caminho, data=dados, headers={'Content-Type': 'application/json'})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode('utf-8'))
    except urllib.error.HTTPError as e:
        try: msg = e.read().decode('utf-8', 'replace')[:300]
        except Exception: msg = ''
        raise core.PonteErro('Ollama answered HTTP %s: %s' % (e.code, msg))
    except (urllib.error.URLError, TimeoutError, ConnectionError, OSError) as e:
        raise core.PonteErro('No connection to Ollama (%s)' % e)


def listar_modelos(url):
    r = http(url, '/api/tags', timeout=10)
    return sorted(m['name'] for m in r.get('models', []))


_CAPS = {}


def modelos_com_think(url, nomes):
    """-> (set dos modelos que suportam 'thinking', conhecido). Usa /api/show (campo capabilities). Se este Ollama
    nao informa capacidades, conhecido=False (a tela entao mostra todos os modelos)."""
    ok, conhecido = set(), True
    for n in nomes:
        k = (url, n)
        if k not in _CAPS:
            try:
                r = http(url, '/api/show', {'model': n}, timeout=15)
                _CAPS[k] = list(r['capabilities']) if isinstance(r.get('capabilities'), list) else None
            except core.PonteErro:
                _CAPS[k] = None
        if _CAPS[k] is None: conhecido = False
        elif 'thinking' in _CAPS[k]: ok.add(n)
    return ok, conhecido


NIVEIS_THINK = ('off', 'low', 'medium', 'high')
ORCAMENTO_THINK = {'low': 600, 'medium': 1600, 'high': 3500}      # tokens extras permitidos para pensar em cada chamada


def parse_urls(texto):
    """'192.168.0.5, http://127.0.0.1:11434' -> ['http://192.168.0.5:11434', 'http://127.0.0.1:11434']"""
    out = []
    for p in re.split(r'[,;\s]+', texto or ''):
        p = p.strip().rstrip('/')
        if not p: continue
        if '://' not in p: p = 'http://' + p
        if not re.search(r':\d+$', p): p += ':11434'
        if p not in out: out.append(p)
    return out or ['http://127.0.0.1:11434']


def eh_local(url):
    return re.match(r'^https?://(127\.0\.0\.1|localhost|\[::1\])(:\d+)?$', url) is not None


class Pool:
    """Reparte as requisicoes entre varios servidores Ollama: sempre o menos ocupado; servidor que cai fica 30 s de molho."""
    def __init__(self, urls):
        self.urls = list(urls); self.ocup = {u: 0 for u in urls}; self.morto = {}; self.lock = threading.Lock()

    def pegar(self):
        with self.lock:
            agora = time.time()
            vivos = [u for u in self.urls if self.morto.get(u, 0) <= agora] or self.urls
            u = min(vivos, key=lambda x: self.ocup[x]); self.ocup[u] += 1
            return u

    def soltar(self, u):
        with self.lock: self.ocup[u] = max(0, self.ocup[u] - 1)

    def caiu(self, u):
        with self.lock: self.morto[u] = time.time() + 30


def modelo_de(cfg, url):
    """Modelo deste servidor (cada PC escolhe o seu); sem escolha, o modelo geral."""
    return ((cfg.get('perfis') or {}).get(url) or {}).get('modelo') or cfg['modelo']


def preparar_servidores(cfg, log):
    """Confere cada servidor (liga o local se preciso), exige o modelo instalado e monta o Pool."""
    urls = cfg.get('urls') or [cfg['url']]
    cfg.setdefault('_think_ruim', {})
    bons = []
    for u in urls:
        try:
            if eh_local(u): garantir_servidor(u, log)
            ms = listar_modelos(u)
        except core.PonteErro as e:
            log('Server %s ignored: %s' % (u, e)); continue
        mod = modelo_de(cfg, u)
        if mod not in ms:
            log('Server %s ignored: model "%s" is not installed there (installed: %s).' % (u, mod, ', '.join(ms) or 'nenhum')); continue
        bons.append(u)
    if not bons:
        raise core.PonteErro('No usable Ollama server with the chosen model. See the message above.')
    cfg['_pool'] = Pool(bons)
    base = dict(ctx=cfg['ctx'], paralelo=cfg['paralelo'], lote_max=cfg['lote_max'])
    cfg['perfis'] = {u: dict(base, **(cfg.get('perfis') or {}).get(u, {})) for u in bons}
    for u in bons:
        p = cfg['perfis'][u]
        log('  %s: model %s | context %d | parallel %d | %d lines per batch%s' % (
            u, modelo_de(cfg, u), p['ctx'], p['paralelo'], p['lote_max'],
            (' | think %s (reviews only)' % p['think']) if cfg.get('think_rev') and p.get('think', 'off') != 'off' else ''))
    log('Servers in use: %s' % ', '.join(bons))
    return bons


def n_workers(cfg):
    return max(1, sum(max(1, p['paralelo']) for p in cfg['perfis'].values()))


_INICIADOS = []      # processos "ollama serve" que ESTA ferramenta iniciou


def liberar_modelos(cfg, log=print):
    """Tira da memoria (RAM/VRAM) os modelos carregados em cada PC usado, para o Ollama nao ficar segurando o computador."""
    urls = list(dict.fromkeys([u for u in [cfg.get('url')] + list(cfg.get('candidatos') or []) + list(cfg.get('urls') or []) if u]))
    for u in urls:
        try: ps = http(u, '/api/ps', timeout=2).get('models') or []
        except Exception: continue
        for m in ps:
            nome = m.get('model') or m.get('name')
            try: http(u, '/api/generate', {'model': nome, 'keep_alive': 0}, timeout=30)
            except Exception: pass
        if ps:
            try: log('%s: model unloaded from memory.' % u)
            except Exception: pass


def parar_servidores_proprios():
    for pr in _INICIADOS:
        try: pr.terminate()
        except Exception: pass
    _INICIADOS.clear()


def garantir_servidor(url, log):
    try:
        http(url, '/api/tags', timeout=3); return
    except core.PonteErro:
        pass
    exe = shutil.which('ollama')
    if not exe:
        raise core.PonteErro('Ollama is not responding at %s and the "ollama" command was not found. Open the Ollama app (or install it from ollama.com) and try again.' % url)
    log('Starting Ollama ...')
    flags = 0x08000000 if os.name == 'nt' else 0
    _INICIADOS.append(subprocess.Popen([exe, 'serve'], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=flags))
    for _ in range(40):
        time.sleep(1)
        try:
            http(url, '/api/tags', timeout=3); return
        except core.PonteErro:
            pass
    raise core.PonteErro('Could not start Ollama.')


# ------------------------------------------------------------------ arquivos
def categoria_de(nome):
    m = RE_ARQ.match(nome)
    return m.group(1) if m else 'todos'


def ler_arquivo(caminho):
    """-> lista de ('U', uid, texto_escapado) ou ('R', linha_crua)"""
    out = []
    with open(caminho, 'r', encoding='utf-8-sig', errors='replace', newline='') as f:
        for ln in f:
            ln = ln.rstrip('\r\n')
            m = RE_LIN.match(ln)
            out.append(('U', int(m.group(1)), m.group(2)) if m else ('R', ln))
    return out


def gravar_arquivo(caminho, linhas):
    tmp = caminho + '.tmp'
    with open(tmp, 'w', encoding='utf-8', newline='\n') as f:
        for l in linhas:
            f.write(('U%07d\t%s\n' % (l[1], l[2])) if l[0] == 'U' else (l[1] + '\n'))
    os.replace(tmp, caminho)


def carregar_feitos():
    s = set()
    if os.path.isfile(FEITOS):
        with open(FEITOS, 'r', encoding='ascii', errors='ignore') as f:
            for ln in f:
                ln = ln.strip()
                if ln.isdigit(): s.add(int(ln))
    return s


def preparar_pasta(pasta, log):
    os.makedirs(pasta, exist_ok=True)
    if not os.path.isdir(core.ORIG):
        raise core.PonteErro('Folder texto_original does not exist. Run "Unpack game text" first.')


def nomes_origem():
    return sorted(n for n in os.listdir(core.ORIG) if n.lower().endswith('.txt') and not n.startswith('_'))


def garantir_copia(nome, pasta):
    """Copia texto_original -> pasta so quando o arquivo vai ser usado."""
    d = os.path.join(pasta, nome)
    if not os.path.isfile(d):
        shutil.copy2(os.path.join(core.ORIG, nome), d)
    return d


def pendentes_do_arquivo(nome, pasta, feitos):
    cam = os.path.join(pasta, nome)
    linhas = ler_arquivo(cam if os.path.isfile(cam) else os.path.join(core.ORIG, nome))
    po = os.path.join(core.ORIG, nome)
    orig = {}
    if os.path.isfile(po):
        orig = {l[1]: l[2] for l in ler_arquivo(po) if l[0] == 'U'}
    pend = [i for i, l in enumerate(linhas)
            if l[0] == 'U' and l[1] not in feitos and l[2] != '' and l[2] == orig.get(l[1], l[2] + '\0')]
    return linhas, pend


def resumo_pendentes(pasta):
    feitos = carregar_feitos()
    res = collections.OrderedDict((c, [0, 0]) for c in ORDEM)
    if not os.path.isdir(core.ORIG): return res
    for nome in nomes_origem():
        c = categoria_de(nome)
        try:
            _, pend = pendentes_do_arquivo(nome, pasta, feitos)
        except OSError:
            continue
        res.setdefault(c, [0, 0])
        res[c][0] += 1; res[c][1] += len(pend)
    return res


# ------------------------------------------------------------------ glossario / prompt
def arq_glossario(idioma=None):
    nome = re.sub(r'[^A-Za-z0-9 _.-]+', '', idioma or IDIOMA_ATUAL[0]).strip() or 'default'
    return os.path.join(GLOSS_DIR, nome + '.txt')


def carregar_glossario(idioma=None):
    """Glossario do idioma de destino (linhas 'termo = traducao'). Se ainda nao existe, cria um arquivo novo e vazio."""
    cam = arq_glossario(idioma)
    if not os.path.isfile(cam):
        try:
            os.makedirs(GLOSS_DIR, exist_ok=True)
            with open(cam, 'w', encoding='utf-8', newline='\n') as f:
                f.write('# Glossary for %s. One term per line: English term = translation\n# Example:  Weekly = ...\n' % (idioma or IDIOMA_ATUAL[0]))
        except OSError:
            pass
    g = []
    if os.path.isfile(cam):
        with open(cam, 'r', encoding='utf-8-sig') as f:
            for ln in f:
                ln = ln.strip()
                if ln and not ln.startswith('#') and '=' in ln:
                    x, y = ln.split('=', 1)
                    if x.strip() and y.strip(): g.append((x.strip(), y.strip()))
    return g


def montar_system(cfg, trecho):
    low = trecho.lower()
    gl = [(a, b) for a, b in cfg['glossario'] if a.lower() in low][:40]
    s = (
        "You are a professional video game localizer. Translate from %s into %s the in-game text of "
        "Star Wars: The Old Republic (dialogue, quests, UI).\n"
        "INPUT: several lines; each line is a number, one tab character (invisible whitespace) and the text. OUTPUT: exactly the same "
        "number of lines, in the same order, each with the same layout: the number, one tab character, the translation. "
        "Nothing else: no comments, no markdown, no blank lines.\n"
        "RULES:\n"
        "- Each text is on ONE line. The two characters \\n are a literal line break marker: keep every \\n exactly where it is.\n"
        "- Keep placeholders such as <<1>> or <<2[%%d/%%d]>> and any <...> tags EXACTLY unchanged.\n"
        "- Keep proper names (characters, planets, ships, organizations) in the original unless the glossary says otherwise.\n"
        "- Natural, fluent wording that fits spoken dialogue and game UI; keep the tone (military, sinister, humorous).\n"
        "- If a text should stay unchanged (a name, a code), repeat it as is.\n"
        + ("- BE CONCISE: the translation must be no longer than the original text (fewer characters if possible). "
           "Use short natural wording and drop filler, but never lose meaning or facts.\n" if cfg.get('conciso') else "") +
        "EXAMPLE input:\n1\t<<1>>, report to the bridge.\\n\\nThe Empire is waiting.\n"
        "EXAMPLE output (structure only):\n1\t<<1>>, <translation of 'report to the bridge.'>\\n\\n<translation of 'The Empire is waiting.'>\n"
    ) % (cfg['origem'], cfg['idioma'])
    if gl:
        s += "GLOSSARY (use these translations):\n" + "\n".join("%s = %s" % x for x in gl) + "\n"
    au = termos_auto(cfg, trecho, {a.lower() for a, _ in gl})
    if au:
        s += ("CONSISTENCY (these terms were already handled this way elsewhere in the game; do the same here. A term marked 'keep as is' stays in the original language):\n"
              + "\n".join(_fmt_auto(x) for x in au) + "\n")
    return s + REGRA_NOMES


def limpar_resposta(r):
    r = RE_THINK.sub('', r)
    r = re.sub(r'^\s*```[a-z]*\s*$', '', r, flags=re.M)
    return r.strip('\n')


def interpretar(resp, n):
    out, cur = {}, None
    for ln in limpar_resposta(resp).split('\n'):
        ln = ln.rstrip('\r')
        m = RE_NUM.match(ln)
        if m and 1 <= int(m.group(1)) <= n:
            cur = int(m.group(1)); out[cur] = limpar_eco(m.group(2))
        elif cur is not None and ln.strip():
            out[cur] += '\\n' + ln.strip()
    return out


_FIM = '.!?\u2026"\'\u201d\u2019)]>'


def similaridade(a, b):
    """0..1. autojunk=False: sem isso o difflib ignora as letras comuns em textos de 200+ caracteres e uma frase longa
    com poucas palavras trocadas parece 'reescrita'. Textos enormes sao comparados por palavras (por letra seria lento)."""
    import difflib
    if max(len(a), len(b)) > 2000: a, b = re.findall(r'\w+|\W', a), re.findall(r'\w+|\W', b)
    return difflib.SequenceMatcher(None, a, b, autojunk=False).ratio()


def cortada(ref, nova):
    """True se 'ref' termina em pontuacao final e 'nova' nao (a frase foi cortada no meio)."""
    a, b = ref.rstrip(), nova.rstrip()
    return bool(a) and bool(b) and a[-1] in _FIM and b[-1] not in _FIM


def brusca(antes, depois):
    """True se a mudanca foi drastica: perdeu mais de 25% dos bytes ou das palavras, ou perdeu o final da frase."""
    if cortada(antes, depois): return True
    if len(depois.encode('utf-8')) < 0.75 * len(antes.encode('utf-8')): return True
    pa, pd = re.findall(r'\w+', antes), re.findall(r'\w+', depois)
    return bool(pa) and len(pd) < 0.75 * len(pa)


RE_LIXO = re.compile(r'(?i)\b(?:do|de)get\w*\b')      # palavras inventadas pelo modelo no lugar de "do/de" (ex.: "dogeto", "degeta")


RE_COD = re.compile(r'\b[A-Za-z]+(?:_[A-Za-z0-9]+)+\b')      # texto de codigo no lugar da traducao (ex.: get_item_name(...))


PE_SEMENTE = {'brazilian': ('# Wrong words: words the model invents or misspells. One per line; the Reader marks, and translation/review refuse, any line that\n'
                            '# uses one (unless the original has it too). A trailing * means "any word starting with this". Optional: word = what it should be.\n'
                            'doget*\ndeget*\niso = isso\n')}
_PE = dict(cam=None, mt=None, rx=None, sug={}, t=0.0)


def arq_palavras_erradas(idioma=None):
    nome = re.sub(r'[^A-Za-z0-9 _.-]+', '', idioma or IDIOMA_ATUAL[0]).strip() or 'default'
    return os.path.join(GLOSS_DIR, 'wrong words', nome + '.txt')


def palavras_erradas(idioma=None):
    """-> (regex ou None, {palavra: sugestao}) da lista de palavras erradas do idioma (recarrega quando o arquivo muda)."""
    cam = arq_palavras_erradas(idioma)
    if _PE['cam'] == cam and 0 <= time.time() - _PE['t'] < 1.0: return _PE['rx'], _PE['sug']      # chamada por linha: olha o disco no maximo 1x por segundo
    if not os.path.isfile(cam):
        sem = PE_SEMENTE['brazilian'] if str(idioma or IDIOMA_ATUAL[0]).lower().startswith(('brazilian', 'portuguese')) else None
        if sem:
            try:
                os.makedirs(os.path.dirname(cam), exist_ok=True)
                with open(cam, 'w', encoding='utf-8', newline='\n') as f: f.write(sem)
            except OSError:
                pass
    try: mt = os.path.getmtime(cam)
    except OSError: mt = None
    if _PE['cam'] == cam and _PE['mt'] == mt:
        _PE['t'] = time.time(); return _PE['rx'], _PE['sug']
    pad, sug = [], {}
    if mt is not None:
        try:
            with open(cam, 'r', encoding='utf-8-sig') as f:
                for ln in f:
                    ln = ln.strip()
                    if not ln or ln.startswith('#'): continue
                    w, _, sg = ln.partition('=')
                    w = w.strip().lower()
                    if not w: continue
                    pre = w.endswith('*'); w = w.rstrip('*')
                    if not w: continue
                    pad.append(re.escape(w) + (r'\w*' if pre else ''))
                    sug[w] = sg.strip()
        except OSError:
            pass
    rx = re.compile(r'(?<!\w)(?:' + '|'.join(pad) + r')(?!\w)', re.I | re.U) if pad else None
    _PE.update(cam=cam, mt=mt, rx=rx, sug=sug, t=time.time())
    return rx, sug


def palavra_errada(orig, nova, idioma=None):
    """-> (palavra, sugestao) se a traducao usa uma palavra da lista de palavras erradas que o original nao tem; senao None."""
    rx, sug = palavras_erradas(idioma)
    if not rx: return None
    achou = {m.group(0).lower() for m in rx.finditer(nova)} - {m.group(0).lower() for m in rx.finditer(orig)}
    if not achou: return None
    w = sorted(achou)[0]
    sg = next((v for k, v in sug.items() if v and (w == k or w.startswith(k))), '')
    return w, sg


def eh_lixo(orig, nova):
    """Motivo (str) se a traducao tem palavra inventada ("doget") ou texto de codigo que nao estava no original; senao None."""
    if palavra_errada(orig, nova): return 'garbled word made up by the model (e.g. "doget")'
    if nova.startswith('TAB') and not orig.upper().startswith('TAB'): return 'the model copied the separator ("TAB") into the text'
    if RE_LIXO.search(nova) and not RE_LIXO.search(orig): return 'garbled word made up by the model (e.g. "doget")'
    if len(RE_COD.findall(nova)) > len(RE_COD.findall(orig)): return 'code-like text (e.g. get_item_name(...)) instead of a translation'
    return None


RE_HTML = re.compile(r'</?[A-Za-z][^<>]{0,80}>')       # tags como <br>, <b>, </font>: tem de continuar iguais na traducao


def motivo_invalido(orig, nova):
    """None se a traducao serve; senao, o motivo da recusa."""
    if not nova.strip(): return 'empty translation'
    m_ = eh_lixo(orig, nova)
    if m_: return m_
    if '\t' in nova: return 'translation contains a TAB'
    if collections.Counter(core.RE_MARC.findall(orig)) != collections.Counter(core.RE_MARC.findall(nova)):
        return 'placeholders changed (<<1>>, tags etc.)'
    if collections.Counter(RE_HTML.findall(orig)) != collections.Counter(RE_HTML.findall(nova)):
        return 'HTML tags changed or lost (<br>, <b> ...)'
    if orig.count('\\n') != nova.count('\\n'):
        return 'line breaks: original %d, translation %d' % (orig.count('\\n'), nova.count('\\n'))
    if len(orig) >= 15 and not (0.25 * len(orig) <= len(nova) <= 4 * len(orig) + 40):
        return 'unexpected length: %d -> %d characters' % (len(orig), len(nova))
    return None


def valido(orig, nova):
    return motivo_invalido(orig, nova) is None


MOTIVOS = {}   # uid -> motivo da ultima recusa


SENT = ('\x01', '\x02', '\x03')


MARCAS_ATIVAS = os.path.join(core.DADOS, 'revisao_marcadas_ativas.txt')   # uids do Review 'so as marcadas' em andamento (para retomar)


def exemplo_marcavel(log, texto, arq, uid, antes):
    """Escreve um exemplo no log; na janela, ele ganha o link [mark: restore + review again] (a marca e guardada em MARCAS)."""
    if getattr(log, 'gui', False):
        antes = (antes or '').replace('\x01', ' ').replace('\x02', ' ').replace('\x03', ' ').replace('\t', ' ')
        texto += SENT[0] + SENT[1].join((arq, str(uid), antes)) + SENT[2]
    log(texto)


_MARCAS_IO = threading.RLock()      # Leitor, Editor e log mexem na mesma lista: um de cada vez


def _com_tentativas(fn, n=5):
    """Windows: um arquivo aberto por outra thread pode dar PermissionError por instantes; tenta de novo."""
    for i in range(n):
        try: return fn()
        except PermissionError:
            if i == n - 1: raise
            time.sleep(0.15)


def ler_marcas():
    """{(arquivo, uid): texto_anterior} das linhas marcadas (no log ou no Editor) para revisar de novo."""
    d = {}
    with _MARCAS_IO:
        try:
            with open(MARCAS, 'r', encoding='utf-8', errors='replace') as f:
                txt_ = f.read()
        except OSError:
            return d
    for l in txt_.split('\n'):
        p_ = l.split('\t', 2)
        if len(p_) == 3 and p_[1].isdigit(): d[(p_[0], int(p_[1]))] = p_[2]
    return d


def gravar_marcas(d):
    with _MARCAS_IO:
        if not d:
            for f_ in (MARCAS, MARCAS_MOTIVOS):
                try: _com_tentativas(lambda: os.remove(f_))
                except OSError: pass
            return
        os.makedirs(core.DADOS, exist_ok=True)
        mot = ler_motivos_marcas()                 # motivo de linha desmarcada nao pode valer para uma marca futura
        if any(k not in d for k in mot):
            def grava_mot():
                with open(MARCAS_MOTIVOS + '.tmp', 'w', encoding='utf-8', newline='\n') as f:
                    f.write(''.join('%s\t%d\t%s\n' % (n, u, t) for (n, u), t in sorted(mot.items()) if (n, u) in d))
                os.replace(MARCAS_MOTIVOS + '.tmp', MARCAS_MOTIVOS)
            _com_tentativas(grava_mot)
        tmp = MARCAS + '.tmp'
        def grava():
            with open(tmp, 'w', encoding='utf-8', newline='\n') as f:
                f.write(''.join('%s\t%d\t%s\n' % (n, u, t) for (n, u), t in sorted(d.items())))
            os.replace(tmp, MARCAS)
        _com_tentativas(grava)


def aplicar_marcas(cfg, log=print):
    """Linhas marcadas pelo usuario: volta ao texto de antes e tira de 'revisadas' para o proximo Review pegar de novo."""
    marcas = ler_marcas(); motivos = ler_motivos_marcas(); por = {}
    for (n, u), t in marcas.items():
        if categoria_de(n) in cfg['cats']: por.setdefault(n, {})[u] = t        # partes nao selecionadas continuam marcadas
    if not por: return 0
    tot = 0; uids = set()
    for n, d in por.items():
        cam = os.path.join(cfg['pasta'], n)
        if not os.path.isfile(cam): continue
        linhas = ler_arquivo(cam); mud = False
        for i, l in enumerate(linhas):
            if l[0] == 'U' and l[1] in d:
                uids.add(l[1])
                # marca do Leitor guarda o texto COM o erro: se a linha ja foi corrigida depois, nao volta ao texto ruim
                if (n, l[1]) in motivos or l[2] == d[l[1]]: continue
                linhas[i] = ('U', l[1], d[l[1]]); tot += 1; mud = True
        if mud: gravar_arquivo(cam, linhas)
    if uids:
        feitos_ = [x for x in carregar_set(REVISADOS) if x not in uids]
        with open(REVISADOS, 'w', encoding='ascii') as f: f.write(''.join('%d\n' % x for x in sorted(feitos_)))
    with open(MARCAS_ATIVAS, 'a', encoding='ascii') as f: f.write(''.join('%d\n' % x for x in sorted(uids)))
    with _MARCAS_IO: gravar_marcas({k: v for k, v in ler_marcas().items() if k not in marcas or k[0] not in por})
    log('Marked lines: %d line(s) are reviewed again now (%d of them restored to the previous text first).' % (len(uids), tot))
    return len(uids)


def desmarcar_corrigidas(pasta, idioma, log=print):
    """Tira a marca que o Leitor pos por palavra errada quando a linha ja nao usa nenhuma palavra da lista."""
    with _MARCAS_IO:
        m = ler_marcas(); mot = ler_motivos_marcas(); por = {}
        for (n, u) in m:
            w = mot.get((n, u), '')
            if 'lista de erradas' in w or 'wrong-words list' in w: por.setdefault(n, set()).add(u)
        tirar = set()
        for n, us in por.items():
            try:
                orig = {l[1]: l[2] for l in ler_arquivo(os.path.join(core.ORIG, n)) if l[0] == 'U'}
                tirar |= {(n, l[1]) for l in ler_arquivo(os.path.join(pasta, n))
                          if l[0] == 'U' and l[1] in us and not palavra_errada(orig.get(l[1], ''), l[2], idioma)}
            except OSError:
                continue
        if tirar:
            gravar_marcas({k: v for k, v in m.items() if k not in tirar})
            log('%d line(s) fixed: their "Marked for review" mark was removed.' % len(tirar))
    return len(tirar)


# Arquivos de traducao em uso pela traducao/Review: o Editor nao deixa editar esses ate a tarefa terminar ou ser pausada
_BLOQ = set(); _BLOQ_TUDO = [False]; _BLOQ_L = threading.Lock()


def bloquear(nomes):
    with _BLOQ_L: _BLOQ.update(nomes)


def liberar_tudo():
    with _BLOQ_L: _BLOQ.clear(); _BLOQ_TUDO[0] = False


def bloqueados():
    """(set de arquivos bloqueados, True se TUDO esta bloqueado: outra tarefa mexe nos arquivos todos)."""
    with _BLOQ_L: return set(_BLOQ), _BLOQ_TUDO[0]


def pausa_ler():
    try:
        with open(PAUSA, 'r', encoding='utf-8') as f: d = json.load(f)
        return d if isinstance(d, dict) and d.get('op') else None
    except Exception:
        return None


def pausa_gravar(op, estado='running'):
    try:
        os.makedirs(core.DADOS, exist_ok=True)
        with open(PAUSA, 'w', encoding='utf-8') as f:
            json.dump(dict(op=op, estado=estado, t=time.strftime('%Y-%m-%d %H:%M:%S')), f, indent=1)
    except OSError:
        pass


def pausa_limpar():
    try: os.remove(PAUSA)
    except OSError: pass


RE_PT = re.compile(r"[^\W\d_]{3,}", re.U)        # palavras (com acento) de 3+ letras


def vocab_traduzido(cfg):
    """Conta as palavras de tudo que ja foi traduzido (minusculas): serve para achar erros de digitacao do modelo."""
    feitos = carregar_feitos(); v = collections.Counter(); pasta = cfg['pasta']
    if not os.path.isdir(pasta): return v
    for n in os.listdir(pasta):
        if not n.lower().endswith('.txt') or n.startswith('_'): continue
        for l in ler_arquivo(os.path.join(pasta, n)):
            if l[0] == 'U' and l[1] in feitos: v.update(w.lower() for w in RE_PT.findall(l[2]))
    return v


def _delecoes(vocab, minimo=60):
    """{palavra_com_uma_letra_a_menos: palavra_frequente} das palavras muito usadas."""
    d = {}
    for w, k in vocab.items():
        if k >= minimo and len(w) >= 4:
            for i in range(len(w)): d.setdefault(w[:i] + w[i + 1:], w)
    return d


def erro_digitacao(antes, depois, vocab):
    """True se a revisao trocou uma palavra frequente por uma parecida que nunca aparece (ex.: Isso -> Iso)."""
    import difflib
    a = set(w.lower() for w in RE_PT.findall(antes)); b = [w.lower() for w in RE_PT.findall(depois)]
    novos = [w for w in b if w not in a and vocab.get(w, 0) <= 1]
    if not novos: return False
    perdidos = [w for w in a if w not in b and vocab.get(w, 0) >= 5]
    return any(difflib.SequenceMatcher(None, w, r).ratio() >= 0.75 for w in novos for r in perdidos)


LIXO_REFEITOS = os.path.join(core.DADOS, 'ollama_digitacao_refeitos.txt')      # suspeitas de digitacao ja refeitas uma vez (nao refaz para sempre)


def reenfileirar_lixo(cfg, log, refazer=True):
    """Acha traducoes ja gravadas com palavras inventadas (RE_LIXO) nas categorias escolhidas. refazer=True (Start): a linha
    volta ao texto original e sai de feitos/revisados, e assim conta como pendente. refazer=False (Review): so avisa.
    Tambem devolve ao progresso linhas traduzidas que tinham ficado fora dele (nem traducao nem Review as pegavam).
    O que o usuario editou a mao nunca e refeito. -> quantidade de linhas com lixo."""
    pasta = cfg['pasta']
    if not os.path.isdir(pasta): return 0
    feitos = carregar_feitos(); ruins = set(); perdidas = set(); dig_ = set()
    manuais = carregar_set(os.path.join(core.DADOS, 'editados_manual.txt')); ja_dig = carregar_set(LIXO_REFEITOS)
    vocab = cfg.get('vocab') or vocab_traduzido(cfg); cfg['vocab'] = vocab
    dele = _delecoes(vocab)
    for n in sorted(os.listdir(pasta)):
        if not n.lower().endswith('.txt') or n.startswith('_') or categoria_de(n) not in cfg['cats']: continue
        po_ = os.path.join(core.ORIG, n)
        orig = {x[1]: x[2] for x in ler_arquivo(po_) if x[0] == 'U'} if os.path.isfile(po_) else {}
        linhas = ler_arquivo(os.path.join(pasta, n)); volta = set()
        for l in linhas:
            if l[0] != 'U' or l[1] in manuais or l[2] == orig.get(l[1], l[2]): continue
            if l[1] not in feitos: perdidas.add(l[1])
            sus = RE_LIXO.search(l[2]) or RE_COD.search(l[2]) or l[2].startswith('TAB') or palavras_erradas(cfg.get('idioma'))[0] and palavras_erradas(cfg.get('idioma'))[0].search(l[2])
            dig = [w for w in set(x.lower() for x in RE_PT.findall(l[2])) if vocab.get(w, 0) <= 2 and w in dele]
            if sus or dig:
                o_ = orig[l[1]]
                if sus and eh_lixo(o_, l[2]): volta.add(l[1])
                elif dig and refazer and l[1] not in ja_dig:
                    po_w = set(x.lower() for x in RE_PT.findall(o_))
                    if any(w not in po_w for w in dig): volta.add(l[1]); dig_.add(l[1])
        if volta and refazer:
            gravar_arquivo(os.path.join(pasta, n), [('U', l[1], orig[l[1]]) if l[0] == 'U' and l[1] in volta else l for l in linhas])
        ruins |= volta
    perdidas -= ruins if refazer else set()
    if perdidas:
        os.makedirs(core.DADOS, exist_ok=True)
        with open(FEITOS, 'a', encoding='ascii') as f: f.write(''.join('%d\n' % x for x in sorted(perdidas)))
        log('%d translated line(s) were missing from the progress list (neither the translation nor the review saw them): recovered.' % len(perdidas))
    if not ruins: return 0
    if not refazer:
        log('%d line(s) have made-up words, code-like text or a copied "TAB". Use Review > Fix bad words, or Start / Continue to translate them again.' % len(ruins))
        return len(ruins)
    if dig_:
        with open(LIXO_REFEITOS, 'a', encoding='ascii') as f: f.write(''.join('%d\n' % x for x in sorted(dig_)))
    for arq in (FEITOS, REVISADOS):
        if not os.path.isfile(arq): continue
        manter = [x for x in carregar_set(arq) if x not in ruins]
        tmp = arq + '.tmp'
        with open(tmp, 'w', encoding='ascii') as f: f.write(''.join('%d\n' % x for x in sorted(manter)))
        os.replace(tmp, arq)
    log('Found %d translated line(s) with made-up words, code-like text, a copied "TAB" or a typo such as "Iso" (e.g. "doget", "get_item_name(...)"): sent back to the queue to be translated again.' % len(ruins))
    return len(ruins)


# ---------------------------------------------------------------- glossario automatico / consistencia
AUTO_GLOSS = os.path.join(core.DADOS, 'glossario_auto.txt')          # so para consulta: os termos que a ferramenta aprendeu
CONSIST_LOG = os.path.join(core.DADOS, 'consistencia_log.txt')
RE_PAL = re.compile(r"[A-Za-z][A-Za-z'\-]*")


def _pares_traduzidos(cfg, so_cats=False):
    """Gera (arquivo, linhas, orig{uid: texto}) dos arquivos de traducao que tem linhas ja feitas."""
    pasta = cfg['pasta']
    if not os.path.isdir(pasta): return
    for n in sorted(os.listdir(pasta)):
        if not n.lower().endswith('.txt') or n.startswith('_'): continue
        if so_cats and categoria_de(n) not in cfg['cats']: continue
        po_ = os.path.join(core.ORIG, n)
        if not os.path.isfile(po_): continue
        yield n, ler_arquivo(os.path.join(pasta, n)), {x[1]: x[2] for x in ler_arquivo(po_) if x[0] == 'U'}


AUTO_REFRESH = 300            # segundos entre reconstrucoes do glossario automatico durante o trabalho
_auto_lock = threading.Lock()


AUTO_MANUAL = os.path.join(core.DADOS, 'glossario_auto_manual.txt')       # termos que o usuario escreveu/mudou (vencem o aprendizado)
AUTO_IGNORAR = os.path.join(core.DADOS, 'glossario_auto_ignorar.txt')     # termos que o usuario apagou (nao aprende de novo)


def _ler_pares(caminho):
    d = {}
    try:
        with open(caminho, 'r', encoding='utf-8-sig') as f:
            for ln in f.read().split('\n'):
                ln = ln.split('\t#')[0].strip()
                if ln and not ln.startswith('#') and '=' in ln:
                    a, b = ln.split('=', 1)
                    if a.strip() and b.strip(): d[a.strip()] = b.strip()
    except OSError:
        pass
    return d


def ler_auto_manual(): return _ler_pares(AUTO_MANUAL)


def ler_auto_ignorar():
    try:
        with open(AUTO_IGNORAR, 'r', encoding='utf-8') as f: return {l.strip() for l in f if l.strip()}
    except OSError:
        return set()


def auto_texto():
    """Texto para a janela 'Auto glossary' (termo = traducao, um por linha)."""
    d = _ler_pares(AUTO_GLOSS)
    return ''.join('%s = %s\n' % (o, t) for o, t in sorted(d.items()))


def auto_salvar(texto):
    """Grava o que o usuario deixou na janela: linhas novas/alteradas viram 'manual'; linhas apagadas nao sao aprendidas de novo."""
    novo = {}
    for ln in texto.split('\n'):
        ln = ln.strip()
        if ln and not ln.startswith('#') and '=' in ln:
            a, b = ln.split('=', 1)
            if a.strip() and b.strip(): novo[a.strip()] = b.strip()
    antes = _ler_pares(AUTO_GLOSS); man = ler_auto_manual(); ign = ler_auto_ignorar()
    for o in antes:
        if o not in novo: ign.add(o); man.pop(o, None)
    for o, t in novo.items():
        if antes.get(o) != t or o in man: man[o] = t
        ign.discard(o)
    os.makedirs(core.DADOS, exist_ok=True)
    with open(AUTO_MANUAL, 'w', encoding='utf-8', newline='\n') as f: f.write(''.join('%s = %s\n' % x for x in sorted(man.items())))
    with open(AUTO_IGNORAR, 'w', encoding='utf-8', newline='\n') as f: f.write(''.join('%s\n' % x for x in sorted(ign)))
    return len(novo)


AUTO_ATIVO = False      # glossario automatico desligado por enquanto (20k+ termos pesavam demais); pare True para religar o codigo


def construir_glossario_auto(cfg, log=print):
    """Aprende, com o que ja foi traduzido, os termos curtos que sempre ficaram iguais (>= 3 vezes, >= 70% com a mesma traducao).
    So usa termos que vale a pena lembrar dentro de frases: expressoes com varias palavras Capitalizadas, ou nome proprio
    de uma palavra so com 6+ letras. -> dict(multi={primeira_palavra: [(termo, trad)]}, uma={palavra: trad}, n=int)"""
    if not AUTO_ATIVO: return dict(multi={}, uma={}, n=0)
    feitos = carregar_feitos(); cont = {}; corpo = []
    for n, linhas, orig in _pares_traduzidos(cfg):
        for l in linhas:
            if l[0] != 'U' or l[1] not in feitos: continue
            o = orig.get(l[1])
            if o and len(o) >= 12: corpo.append(o)
            if not o or '\\n' in o or '<' in o or len(o) > 40 or len(o) < 4: continue
            pal = o.split()
            if len(pal) > 4 or not any(c.isalpha() for c in o): continue
            if l[2] == o and (len(pal) < 2 or not all(w[:1].isupper() for w in pal if len(w) > 3)): continue    # mantido em ingles so conta para NOMES (varias palavras Capitalizadas)
            cont.setdefault(o, collections.Counter())[l[2]] += 1
    multi, uma, achados = {}, {}, []
    # nomes (varias palavras Capitalizadas) que aparecem 1-2 vezes como texto inteiro: entram se forem MENCIONADOS dentro de outra frase
    # (ex.: o item "Grand Crystals Pack" e a frase "Found in the Grand Crystals Pack."), com uma traducao so
    cand = {}
    for o, c in cont.items():
        pal = o.split()
        if sum(c.values()) < 3 and len(c) == 1 and len(pal) >= 2 and all(w[:1].isupper() for w in pal if len(w) > 3):
            m = RE_PAL.match(pal[0])
            if m: cand.setdefault(m.group(0), []).append(o)
    usado = set()
    if cand:
        for texto in corpo:
            for w in set(RE_PAL.findall(texto)):
                for o in cand.get(w, ()):
                    if o not in usado and o != texto and o in texto: usado.add(o)
    for o, c in cont.items():
        tot = sum(c.values()); t, k = c.most_common(1)[0]
        unico = tot < 3 and o in usado          # nome visto 1-2 vezes mas mencionado em outras frases: entra mesmo assim
        if not unico and (tot < 3 or k < 2 or k < 0.7 * tot): continue
        pal = o.split()
        if len(pal) >= 2:
            if not all(w[:1].isupper() for w in pal if len(w) > 3): continue
            m = RE_PAL.match(pal[0])
            if not m: continue
            multi.setdefault(m.group(0), []).append((o, t)); achados.append((o, t, k))
        elif len(o) >= 6 and o[:1].isupper() and o[1:].islower() and t != o:
            uma[o] = t; achados.append((o, t, k))
    ign, man = ler_auto_ignorar(), ler_auto_manual()          # o que o usuario apagou / escreveu na janela "Auto glossary" do Editor
    achados = [(o, t, k) for (o, t, k) in achados if o not in ign and o not in man] + [(o, t, 0) for o, t in man.items()]
    multi, uma = {}, {}
    for o, t, k in achados:
        pal = o.split()
        if len(pal) >= 2:
            m = RE_PAL.match(pal[0])
            if m: multi.setdefault(m.group(0), []).append((o, t))
        else:
            uma[o] = t
    try:
        os.makedirs(core.DADOS, exist_ok=True)
        with open(AUTO_GLOSS, 'w', encoding='utf-8', newline='\n') as f:
            f.write('# Learned automatically from the translations already done (used when "Auto glossary" is on).\n'
                    '# Edit it in Edit translations > Auto glossary...: your changes are kept (they are not overwritten).\n')
            for o, t, k in sorted(achados): f.write('%s = %s\t# %s\n' % (o, t, ('%d times' % k) if k else 'manual'))
    except OSError:
        pass
    cfg['auto_t'] = time.time()
    log('Auto glossary: %d term(s) learned from the translations already done (list in dados\\%s).' % (len(achados), os.path.basename(AUTO_GLOSS)))
    return dict(multi=multi, uma=uma, n=len(achados))


REGRA_NOMES = ("NAMES: an item, pack, creature, place or product name is either kept ENTIRELY in the original language or translated ENTIRELY. "
               "Never mix languages inside one name (for example never 'Companheiro Feral Grand'). If unsure, keep the whole name unchanged.\n")


def _fmt_auto(x):
    return '%s = %s (keep as is)' % (x[0], x[1]) if x[0] == x[1] else '%s = %s' % x


def nome_quebrado(cfg, orig, antes, depois):
    """True se a revisao desfez um nome ja consistente: a traducao de antes usava a forma do glossario automatico e a nova nao."""
    try:
        for o, t in termos_auto(cfg, orig):
            if o in orig and t in antes and t not in depois: return True
    except Exception:
        pass
    return False


def termos_auto(cfg, trecho, excluir=()):
    """Termos do glossario automatico que aparecem em trecho (maximo 25). Termos de uma palavra so contam no meio da frase."""
    au = cfg.get('auto')
    if au is not None and cfg.get('auto_gloss') and not cfg.get('gloss_fix') and time.time() - cfg.get('auto_t', 0) > AUTO_REFRESH and _auto_lock.acquire(False):
        try:        # o glossario aprende enquanto traduz: reconstroi de tempos em tempos com o que ja foi feito (uma thread por vez)
            novo = construir_glossario_auto(cfg, lambda *x: None)
            cfg['auto'] = au = novo
        except Exception:
            pass
        finally:
            _auto_lock.release()
    if not au or not au.get('n'): return []
    exc = set(excluir); achou = []
    pal = set(RE_PAL.findall(trecho))
    for w in pal:
        for o, t in au['multi'].get(w, ()):
            if o in trecho and o.lower() not in exc: achou.append((o, t))
        if w in au['uma'] and w.lower() not in exc and re.search(r"(?<=[a-z,;] )" + re.escape(w) + r"\b", trecho):
            achou.append((w, au['uma'][w]))
    achou.sort(key=lambda x: -len(x[0]))
    return achou[:25]


def consistencia(cfg, log=print):
    """Textos originais identicos passam a ter a MESMA traducao (a mais usada), sem usar modelo. Vale para textos curtos
    (ate 6 palavras, sem quebra de linha): em frases longas a mesma fala pode mudar com o genero de quem fala."""
    feitos = carregar_feitos(); grupos = {}; arq = {}
    for n, linhas, orig in _pares_traduzidos(cfg):
        arq[n] = (linhas, orig)
        for i, l in enumerate(linhas):
            if l[0] != 'U' or l[1] not in feitos: continue
            o = orig.get(l[1])
            if not o or '\\n' in o or len(o.split()) > 6 or not any(c.isalpha() for c in o): continue
            grupos.setdefault(o, []).append((n, i, l[2]))
    mudou = {}; total = 0; exemplos = []
    for o, oc in grupos.items():
        if len(oc) < 2: continue
        cont = collections.Counter(t for _n, _i, t in oc)
        trad = [(k, t) for t, k in cont.items() if t != o]
        if not trad: continue
        trad.sort(key=lambda x: (-x[0], x[1])); kc, canon = trad[0]
        if len(trad) > 1 and trad[1][0] == kc: continue            # empate entre traducoes: nao decide
        if motivo_invalido(o, canon): continue
        for n, i, t in oc:
            if t == canon or categoria_de(n) not in cfg['cats']: continue
            if t == o or cont[t] < kc:
                linhas = arq[n][0]; antes = linhas[i][2]
                linhas[i] = ('U', linhas[i][1], canon); mudou.setdefault(n, []).append((linhas[i][1], antes, canon)); total += 1
                if len(exemplos) < 8: exemplos.append((o, antes, canon))
    for n in mudou: gravar_arquivo(os.path.join(cfg['pasta'], n), arq[n][0])
    if total:
        os.makedirs(core.DADOS, exist_ok=True)
        with open(CONSIST_LOG, 'a', encoding='utf-8', newline='\n') as f:
            f.write('# %s\n' % time.strftime('%Y-%m-%d %H:%M:%S'))
            for n, lst in mudou.items():
                for u, a, b in lst: f.write('%s\tU%07d\t%s\t=>\t%s\n' % (n, u, a, b))
        for o, a, b in exemplos: log('  e.g.: %s\n    was: %s\n    now: %s' % (o, a, b))
    log('Consistency: %d line(s) changed in %d file(s)%s.' % (total, len(mudou), (' (before/after saved in dados\\%s)' % os.path.basename(CONSIST_LOG)) if total else ''))
    return total


def ler_falhas():
    """-> {uid: (arquivo, motivo)}, sem repetidas (vale o registro mais recente)."""
    d = {}
    if os.path.isfile(FALHAS):
        with open(FALHAS, 'r', encoding='utf-8', errors='replace') as f:
            for ln in f:
                p = ln.rstrip('\r\n').split('\t')
                if len(p) >= 2 and p[1][1:].isdigit():
                    d[int(p[1][1:])] = (p[0], p[2] if len(p) > 2 else 'reason not recorded')
    return d


def gravar_falhas(d):
    tmp = FALHAS + '.tmp'
    with open(tmp, 'w', encoding='utf-8', newline='\n') as f:
        for u, (n, m) in sorted(d.items()):
            f.write('%s\tU%07d\t%s\n' % (n, u, m))
    os.replace(tmp, FALHAS)


STATS = {}
_SL = threading.Lock()


def _stat(url, r):
    with _SL:
        s = STATS.setdefault(url, dict(calls=0, ev=0, dur=0, think=0))
        s['calls'] += 1; s['ev'] += r.get('eval_count') or 0; s['dur'] += r.get('eval_duration') or 0
        s['think'] += len((r.get('message') or {}).get('thinking') or '')


def chat(cfg, system, user, parar, extra=None):
    corpo = {'model': cfg['modelo'], 'stream': False, 'keep_alive': '10m',
             'messages': [{'role': 'system', 'content': system}, {'role': 'user', 'content': user}],
             'options': {'temperature': cfg['temp'], 'num_ctx': cfg['ctx'],
                         'num_predict': min(int(len(user) / 1.2) + 256, max(512, cfg['ctx'] - 300))}}
    if extra: corpo['options'].update(extra)
    ult = None
    pool = cfg.get('_pool')
    for tent in range(3 if not pool or len(pool.urls) < 2 else 3 * len(pool.urls)):
        if parar.is_set(): raise Parar()
        url = pool.pegar() if pool else cfg['url']
        ctx_u = (cfg.get('perfis') or {}).get(url, {}).get('ctx', cfg['ctx'])
        corpo['options']['num_ctx'] = ctx_u
        corpo['options']['num_predict'] = min(int(len(user) / 1.2) + 256, max(512, ctx_u - 300))
        corpo['model'] = modelo_de(cfg, url)
        corpo.pop('think', None)
        nivel = ((cfg.get('perfis') or {}).get(url) or {}).get('think', 'off') if cfg.get('think_rev') else 'off'
        if nivel in ORCAMENTO_THINK and not cfg.get('_think_ruim', {}).get(url):
            corpo['think'] = nivel
            corpo['options']['num_predict'] = min(int(len(user) / 1.2) + 256 + ORCAMENTO_THINK[nivel], max(512, ctx_u - 300))
        elif cfg.get('forcar_sem_think') or (cfg['sem_think'] and not cfg.get('_think_ruim', {}).get(url)):
            corpo['think'] = False
        try:
            try:
                r = http(url, '/api/chat', corpo, timeout=cfg['timeout'])
            except core.PonteErro as e:
                if 'think' in corpo and 'think' in str(e).lower():
                    ruim = cfg.setdefault('_think_ruim', {})
                    if corpo['think'] in ORCAMENTO_THINK:                 # tenta o formato simples (true) antes de desistir
                        corpo['think'] = True
                        try: r = http(url, '/api/chat', corpo, timeout=cfg['timeout'])
                        except core.PonteErro: ruim[url] = True; corpo.pop('think'); r = http(url, '/api/chat', corpo, timeout=cfg['timeout'])
                    else:
                        ruim[url] = True; corpo.pop('think'); r = http(url, '/api/chat', corpo, timeout=cfg['timeout'])
                else:
                    raise
            _stat(url, r)
            return r.get('message', {}).get('content', '')
        except core.PonteErro as e:
            ult = e
            if 'HTTP' in str(e) and 'think' not in str(e).lower() and 'No connection' not in str(e):
                raise
            if pool and 'No connection' in str(e): pool.caiu(url)
            time.sleep(1 if pool and len(pool.urls) > 1 else 5)
        finally:
            if pool: pool.soltar(url)
    raise ult


def montar_system_gloss(cfg, trecho):
    low = trecho.lower()
    gl = [(a, b) for a, b in (cfg.get('glossario') or []) if a.lower() in low][:40]
    return ("You fix ONLY glossary terms in game translations. You receive blocks with an ORIGINAL text in %s and a TRANSLATION in %s.\n"
            "For each block: if the ORIGINAL contains a glossary term and the TRANSLATION does not use the glossary form, replace ONLY that "
            "wrong word or phrase with the glossary form (adjusting gender/number agreement of the words right next to it if needed). "
            "Keep EVERY other word of the translation exactly as it is - do not rephrase, improve or re-translate anything else. "
            "If the translation already follows the glossary, do NOT rewrite it: write only the equals sign = as the translation.\n"
            "GLOSSARY (follow any note after ':'):\n%s\n"
            "A block may have a PROBLEM line naming the glossary term that is wrong in the translation: read the WHOLE sentence to understand it, "
            "then fix only that term.\n"
            "INPUT format, one block per number:\nNUMBER\nORIGINAL: ...\nTRANSLATION: ...\n(PROBLEM: ... only when known)\n"
            "OUTPUT: for each block exactly one line: the NUMBER, then one tab character (invisible whitespace), then the FINAL TRANSLATION (or only = when nothing changes). Nothing else.\n"
            "RULES: the two characters \\n are a literal line break marker, keep each one where it is. "
            "Keep placeholders such as <<1>> and any <...> tags and [bracketed tags] EXACTLY unchanged. Never add comments."
            ) % (cfg['origem'], cfg['idioma'], "\n".join("%s = %s" % x for x in gl)) + _bloco_auto_gloss(cfg, trecho, gl)


def montar_system_bad(cfg, trecho=''):
    return ("You fix ONLY wrong or misspelled words in game translations. You receive blocks with an ORIGINAL text in %s, a TRANSLATION in %s "
            "and a PROBLEM line naming the wrong word in the translation (a word the model invented or misspelled, e.g. 'dogeto' or 'Iso' instead of 'Isso').\n"
            "Read the WHOLE sentence to understand its meaning, then replace ONLY the wrong word (or the few words around it that must change with it) "
            "by the correct word that fits the context. Keep EVERY other word exactly as it is - do not rephrase, improve or re-translate anything else.\n"
            "INPUT format, one block per number:\nNUMBER\nORIGINAL: ...\nTRANSLATION: ...\nPROBLEM: ...\n"
            "OUTPUT: for each block exactly one line: the NUMBER, then one tab character (invisible whitespace), then the FINAL TRANSLATION. Nothing else.\n"
            "RULES: the two characters \\n are a literal line break marker, keep each one where it is. "
            "Keep placeholders such as <<1>> and any <...> tags and [bracketed tags] EXACTLY unchanged. Never add comments."
            ) % (cfg['origem'], cfg['idioma'])


def _bloco_auto_gloss(cfg, trecho, gl):
    """Termos do glossario automatico que aparecem no trecho: o Glossary fix trata como se fossem do glossario manual."""
    au = termos_auto(cfg, trecho, {a.lower() for a, _ in gl})
    if not au: return ''
    return ("\nAUTO GLOSSARY (same rule as the glossary above: these forms were used consistently elsewhere in the game; "
            "a term marked 'keep as is' must stay in the original language, written EXACTLY like the ORIGINAL):\n"
            + "\n".join(_fmt_auto(x) for x in au) + "\n")


def montar_system_rev(cfg, trecho=''):
    s = (
        "You are a senior game localization reviewer for Star Wars: The Old Republic. You receive blocks with an "
        "ORIGINAL text in %s and a draft TRANSLATION in %s. Fix mistranslations, unnatural wording, wrong tone, "
        "gender/number agreement, omitted or added meaning, and inconsistent terms. If the draft is already good, do NOT rewrite it: write only the equals sign = as the translation.\n"
        "INPUT format, one block per number:\nNUMBER\nORIGINAL: ...\nTRANSLATION: ...\n"
        "OUTPUT: for each block exactly one line: the NUMBER, then one tab character (invisible whitespace), then the FINAL TRANSLATION, or only = when the draft needs no change (never repeat the number inside the text). Nothing else.\n"
        "RULES: the two characters \\n are a literal line break marker, keep each one where it is. "
        "Keep placeholders such as <<1>> or <<2[%%d/%%d]>> and any <...> tags EXACTLY unchanged. "
        "Never leave text cut off mid-sentence. Never add comments."
    ) % (cfg['origem'], cfg['idioma'])
    low = trecho.lower()
    gl = [(a, b) for a, b in (cfg.get('glossario') or []) if a.lower() in low][:40]
    if gl:
        s += ("\nGLOSSARY (mandatory): whenever an ORIGINAL contains one of these terms, its TRANSLATION must use the given form "
              "(follow any note after ':'). Check every block against this glossary and fix the translation when it does not follow it. "
              "Bracketed tags such as [Flirt] at the start or end of a line must also be kept, translated as the glossary says.\n"
              + "\n".join("%s = %s" % x for x in gl) + "\n")
    au = termos_auto(cfg, trecho, {a.lower() for a, _ in gl})
    if au:
        s += ("\nCONSISTENCY: these terms were already translated this way elsewhere in the game. Use the same translation here "
              "(a term marked 'keep as is' stays in the original language):\n" + "\n".join(_fmt_auto(x) for x in au) + "\n")
    return s          # (a regra de nomes/mistura de idiomas foi tirada do Review por enquanto)


PROMPT_JOGO = getattr(JOGO, 'PROMPT', 'Star Wars: The Old Republic (dialogue, quests, UI)')
GENERICO = bool(getattr(JOGO, 'GENERICO', False))        # modulo que nao e um jogo (ex.: Bulk text files)


def _com_jogo(f):
    """Troca, nos prompts, o nome do jogo pelo do modulo ativo (e tira o jeito 'video game' nos modulos genericos)."""
    def g(*a, **k):
        r = f(*a, **k)
        if PROMPT_JOGO != 'Star Wars: The Old Republic (dialogue, quests, UI)':
            r = r.replace('Star Wars: The Old Republic (dialogue, quests, UI)', PROMPT_JOGO).replace('Star Wars: The Old Republic', PROMPT_JOGO)
        if GENERICO:
            r = (r.replace('a professional video game localizer', 'a professional translator').replace('the in-game text of', 'the text of')
                  .replace('a senior game localization reviewer for', 'a senior translation reviewer for')
                  .replace('Keep proper names (characters, planets, ships, organizations)', 'Keep proper names')
                  .replace('fits spoken dialogue and game UI', 'fits the context'))
        return r
    return g


montar_system = _com_jogo(montar_system)
montar_system_rev = _com_jogo(montar_system_rev)


def _rev_core(cfg, itens, ok, parar):
    """-> (novo, houve_resposta). itens: [(idx, uid, orig)]; ok: {idx: traducao}"""
    sel = [(k + 1, it) for k, it in enumerate(itens) if it[0] in ok]
    if not sel: return ok, True
    bad = bool(cfg.get('badfix'))
    gfx = bool(cfg.get('gloss_fix'))
    if gfx and '_regras_g' not in cfg: cfg['_regras_g'] = regras_glossario(cfg.get('glossario') or [])
    def _prob(it):
        if gfx:
            vs = violacoes_linha(cfg['_regras_g'], it[2], ok[it[0]])
            return ''.join('\nPROBLEM: the term "%s" must be translated as "%s", but the translation does not use it' % (t, ' / '.join(_formas_glossario(v, t))) for t, v in vs[:3])
        pe = palavra_errada(it[2], ok[it[0]], cfg.get('idioma')) if bad else None
        return ('\nPROBLEM: the word "%s" is wrong%s' % (pe[0], (' (it should be: %s)' % pe[1]) if pe[1] else '')) if pe else ''
    blocos = '\n'.join('%d\nORIGINAL: %s\nTRANSLATION: %s%s' % (n, it[2], ok[it[0]], _prob(it)) for n, it in sel)
    try:
        trecho = '\n'.join(it[2] for _n, it in sel)
        r = _chat_seguro(cfg, montar_system_bad(cfg, trecho) if bad else montar_system_gloss(cfg, trecho) if cfg.get('gloss_fix') else montar_system_rev(cfg, trecho), blocos, parar)
    except core.PonteErro:
        return ok, False
    if not r: return ok, False
    res = interpretar(r, len(itens))
    novo = dict(ok)
    for n, it in sel:
        if n in res and res[n].strip() == '=': continue          # o modelo disse que nao precisa mudar: fica como esta (sem recopiar a frase)
        if n in res and valido(it[2], res[n]):
            if cfg.get('vocab') and erro_digitacao(ok[it[0]], res[n], cfg['vocab']): continue
            if cfg.get('auto_gloss') and cfg.get('auto') and nome_quebrado(cfg, it[2], ok[it[0]], res[n]): continue      # a revisao quebraria um nome ja consistente      # a revisao criou um erro de digitacao
            if bad and palavra_errada(it[2], res[n], cfg.get('idioma')): continue          # ainda com palavra errada: descarta
            if gfx and violacoes_linha(cfg['_regras_g'], it[2], ok[it[0]]) and violacoes_linha(cfg['_regras_g'], it[2], res[n]): continue          # ainda quebra o glossario: descarta
            if cfg.get('gloss_fix') or bad:    # so troca de termo: se mudou demais, o modelo reescreveu a frase -> descarta
                if similaridade(ok[it[0]], res[n]) < 0.6: continue
            elif ok[it[0]] != it[2] and not cfg.get('marcadas'):    # revisao normal: e polimento, nao reescrita. Mudou demais uma frase que ja estava traduzida -> descarta
                if similaridade(ok[it[0]], res[n]) < 0.75: continue
            novo[it[0]] = res[n]
    return novo, True


def revisar_lote(cfg, itens, ok, parar):
    if not cfg.get('revisar') or not ok: return ok
    return _rev_core(cfg, itens, ok, parar)[0]


def _chat_seguro(cfg, system, user, parar, extra=None):
    """Como chat(), mas erro 5xx do Ollama (ex.: 'token repeat limit reached') vira None em vez de derrubar tudo."""
    try:
        return chat(cfg, system, user, parar, extra)
    except core.PonteErro as e:
        if 'HTTP 5' in str(e) or 'HTTP 4' in str(e) and 'think' not in str(e).lower():
            return None
        raise


RETRY = {'temperature': 0.6, 'repeat_penalty': 1.15, 'seed': 7}


CFG_TELA = None     # preenchido pela janela principal: o Editor usa para pegar os servidores/modelo atuais


LEITOR_LIDAS = os.path.join(core.DADOS, 'leitor_lidas.txt')      # linhas que o Leitor ja leu (nao le de novo)
LEITOR_VERSAO = '#v2'          # sobe quando as checagens mudam: o Leitor le tudo de novo uma vez
_MARCAS_L = threading.Lock()
SYSTEM_LEITOR = (
    "You are a strict quality checker of video game localization (%s -> %s) for Star Wars: The Old Republic.\n"
    "You receive numbered lines; each has the ORIGINAL text and its TRANSLATION. Find only CLEAR problems in the translation:\n"
    "- wrong or opposite meaning; missing or invented content; garbled, truncated or repeated words;\n"
    "- wrong word for the context (for example a verb that does not fit), or a sentence that does not read as natural %s;\n"
    "- spelling mistakes, invented or misspelled words (for example 'Iso' instead of 'Isso', or made-up words like 'doget'), repeated words, wrong agreement or grammar that makes it read wrong.\n"
    "Do NOT flag style preferences, synonyms, names kept in the original language, or small wording differences.\n"
    "ANSWER with one line per problematic line, in this form:  <number>: <short reason written in %s, quoting the problematic word or phrase>\n"
    "Example:  3: a frase \"termo\" nao faz sentido aqui (reason in the target language, quoting the text)\n"
    "If every line is fine, answer exactly: OK\n")


MARCAS_MOTIVOS = os.path.join(core.DADOS, 'revisao_marcadas_motivos.txt')      # arquivo \t uid \t motivo (no idioma de destino)


def ler_motivos_marcas():
    d = {}
    try:
        with open(MARCAS_MOTIVOS, 'r', encoding='utf-8') as f:
            for l in f.read().split('\n'):
                p_ = l.split('\t', 2)
                if len(p_) == 3 and p_[1].isdigit(): d[(p_[0], int(p_[1]))] = p_[2]
    except OSError:
        pass
    return d


_MOT_PT = (('placeholders changed', 'marcadores <<1>> ou tags perdidos/alterados'), ('HTML tags', 'tags HTML (<br>, <b> ...) perdidas ou alteradas'),
           ('line breaks', 'quebras de linha diferentes do original'), ('empty translation', 'traducao vazia'),
           ('garbled word', 'palavra inventada pelo modelo'), ('copied the separator', 'o separador "TAB" foi copiado para o texto'),
           ('contains a TAB', 'o texto contem um TAB'), ('code', 'aparece texto de codigo que nao estava no original'))


def motivo_idioma(m, idioma):
    """Motivo tecnico no idioma de destino (so para portugues; nos outros fica em ingles)."""
    if not str(idioma).lower().startswith(('brazilian', 'portuguese')): return m
    for k, v in _MOT_PT:
        if k in m: return v
    return m


def log_destaque(log, texto, motivo=False):
    """Escreve no log em destaque na janela (frase em laranja, motivo em vermelho); no terminal fica texto normal."""
    log((('\x05' if motivo else '\x04') + texto) if getattr(log, 'gui', False) else texto)


def leitor_marcar(itens, motivo=''):
    """itens: [(arquivo, uid, traducao_atual, motivo)] -> grava na lista de marcadas (sem repetir) e o motivo ao lado."""
    with _MARCAS_L:
        m = ler_marcas(); novos = 0; mot = []
        for n, u, t, why in itens:
            if (n, u) not in m: m[(n, u)] = t; novos += 1
            mot.append('%s\t%d\t%s\n' % (n, u, (why or '').replace('\t', ' ').replace('\n', ' ')))
        if novos: gravar_marcas(m)
        if mot:
            os.makedirs(core.DADOS, exist_ok=True)
            def anexa():
                with open(MARCAS_MOTIVOS, 'a', encoding='utf-8', newline='\n') as f: f.write(''.join(mot))
            with _MARCAS_IO: _com_tentativas(anexa)
    return novos


def leitor_rodar(cfg, log=print, parar=None, fim_ev=None, standalone=False):
    """LEITOR: le o que ja foi traduzido (sem alterar nada) e marca as frases estranhas para 'Marked lines only' (refeitas com Think).
    1) confere sem modelo: tags <br>/<b>, <<1>>, lixo;  2) um modelo le original+traducao e aponta so os erros claros.
    Roda nos PCs 'Reader only'; sem nenhum, usa os PCs ativos (modo avulso). Termina quando a tarefa principal acaba e nao ha mais o que ler."""
    parar = parar or threading.Event()
    urls = list(cfg.get('leitores') or [])
    if not urls and standalone: urls = list(cfg.get('urls') or [cfg['url']])
    if not urls: return
    base = dict(cfg); base['think_rev'] = bool(cfg.get('think_rev')); base['forcar_sem_think'] = not base['think_rev']; base.pop('_pool', None)      # Think so se a caixa estiver marcada
    pens0 = {u_: STATS.get(u_, {}).get('think', 0) for u_ in urls}; avisou = [False]
    base['glossario'] = carregar_glossario(cfg.get('idioma'))
    pasta = cfg['pasta']
    tam = max(5, min(30, int(cfg.get('lote_max') or 20)))
    try:        # versao das checagens: mudou -> le tudo de novo uma vez (ou quando o usuario pede "read again")
        with open(LEITOR_LIDAS, 'r', encoding='ascii', errors='ignore') as f_: v_ok = f_.readline().strip() == LEITOR_VERSAO
    except OSError:
        v_ok = False
    if standalone and (cfg.get('reler') or (os.path.isfile(LEITOR_LIDAS) and not v_ok)) and not cfg.get('retomar'):
        try: os.remove(LEITOR_LIDAS)
        except OSError: pass
    if not os.path.isfile(LEITOR_LIDAS):
        os.makedirs(core.DADOS, exist_ok=True)
        with open(LEITOR_LIDAS, 'w', encoding='ascii') as f_: f_.write(LEITOR_VERSAO + '\n')
    lidas = carregar_set(LEITOR_LIDAS); lock = threading.Lock()
    vv = dict(vocab=None, dele={}, t=0)
    tot = dict(lidas=0, meca=0, modelo=0)
    log('Reader: started on %d PC(s). It only reads and marks lines (Edit translations > Show > "Marked for review").' % len(urls))

    def ler_um(u, lote):
        cu = dict(base); cu['url'] = u; cu['urls'] = [u]
        user = '\n'.join('%d. ORIGINAL: %s\nTRANSLATION: %s' % (k + 1, en, pt) for k, (_n, _u, en, pt) in enumerate(lote))
        r = _chat_seguro(cu, SYSTEM_LEITOR % (cfg.get('origem', 'English'), cfg['idioma'], cfg['idioma'], cfg['idioma']), user, parar)
        if r is None: return None
        r = limpar_resposta(r)
        if re.fullmatch(r'\W*OK\W*', r.strip(), flags=re.I): return {}
        out = {}; certo = False
        for ln in r.split('\n'):
            m_ = re.match(r'^\W*(\d+)\s*[:.)\-\u2013]\s*(.*)$', ln.strip())
            if m_ and re.fullmatch(r'\W*(?:ok|okay|correct[oa]?|cert[oa]|fine|sem erros?|no (?:issues?|problems?))\W*', m_.group(2), flags=re.I): certo = True; continue
            if m_ and 1 <= int(m_.group(1)) <= len(lote): out.setdefault(int(m_.group(1)), m_.group(2).strip())
        if not out and not certo and re.fullmatch(r'[\d\s,;.]+', r):         # respondeu so com numeros
            for x in re.findall(r'\d+', r):
                if 1 <= int(x) <= len(lote): out.setdefault(int(x), '')
        return out

    def trabalhar(u, fila):
        try:
            _trabalhar(u, fila)
        except Parar:
            pass
        except Exception as e:           # nunca derruba a thread com um traceback: avisa uma linha e o Leitor tenta de novo no proximo ciclo
            import traceback
            with lock:
                log('Reader: internal error (%s: %s). Details: %s' % (type(e).__name__, str(e)[:120],
                                                                      ' | '.join(traceback.format_exc().strip().split('\n')[-4:])[:400]))

    def _trabalhar(u, fila):
        while not parar.is_set():
            with lock:
                if not fila: return
                lote = [fila.pop() for _ in range(min(tam, len(fila)))]
            meca = []
            for (n, uid, en, pt) in lote:
                pe_ = palavra_errada(en, pt, cfg['idioma'])
                if pe_:
                    port_ = str(cfg['idioma']).lower().startswith(('brazilian', 'portuguese'))
                    meca.append((n, uid, pt, ('palavra da lista de erradas: "%s"%s' if port_ else 'word from the wrong-words list: "%s"%s') % (pe_[0], (' (certo: %s)' if port_ else ' (should be: %s)') % pe_[1] if pe_[1] else ''))); continue
                m_ = motivo_invalido(en, pt)
                if m_ and not m_.startswith('unexpected length'): meca.append((n, uid, pt, motivo_idioma(m_, cfg['idioma']))); continue
                m2_ = motivo_texto(en, pt, vv['vocab'], vv['dele'], cfg['idioma']) if vv['vocab'] is not None else None
                if m2_: meca.append((n, uid, pt, m2_))
            ids_meca = {(n, uid) for n, uid, _, _ in meca}
            resto = [x for x in lote if (x[0], x[1]) not in ids_meca]
            marcar = list(meca); n_mod = 0; caiu = False
            res = None
            if resto:
                try:
                    res = ler_um(u, resto)
                except Parar:
                    return
                except core.PonteErro as e:
                    with lock:
                        log('Reader: server %s has a problem (%s).' % (u, str(e)[:100]))
                        fila.extend(resto)          # o que o modelo nao leu volta para a fila; as marcas por tags ja valem
                    resto = []; caiu = True
                if res is None:
                    resto = []          # sem resposta: nao conta como lida (tenta de novo depois)
                else:
                    for k, mot in sorted(res.items()):
                        n, uid, en, pt = resto[k - 1]; marcar.append((n, uid, pt, mot or '?')); n_mod += 1
            lidos = [x for x in lote if resto or (x[0], x[1]) in ids_meca]
            if lidos:
                novos = leitor_marcar(marcar)
                with lock:
                    for n_, u_, pt_, mot_ in marcar:
                        log_destaque(log, 'Reader marked U%07d (%s):  "%s"' % (u_, n_, pt_[:140]))
                        log_destaque(log, '    -> %s' % mot_, motivo=True)
                    tot['lidas'] += len(lidos); tot['meca'] += len(meca); tot['modelo'] += n_mod
                    lidas.update(x[1] for x in lidos)
                    with open(LEITOR_LIDAS, 'a', encoding='ascii') as f: f.write(''.join('%d\n' % x[1] for x in lidos))
            if caiu: return

    ult_log = [time.time()]
    prontos = {}          # avulso: {arquivo: mtime} dos ja lidos por inteiro (nao reabre todos os arquivos a cada 600 linhas)
    while not parar.is_set():
        feitos = carregar_feitos(); fila = []
        if vv['vocab'] is None or time.time() - vv['t'] > 600:      # vocabulario do que ja foi traduzido: acha palavras com erro de digitacao
            try:
                vv['vocab'] = vocab_traduzido(cfg); vv['dele'] = _delecoes(vv['vocab']); vv['t'] = time.time()
            except Exception:
                vv['vocab'] = vv['vocab'] if vv['vocab'] is not None else collections.Counter()
        nomes = [n for n in sorted(os.listdir(pasta)) if n.lower().endswith('.txt') and not n.startswith('_') and (standalone or categoria_de(n) in cfg['cats'])] if os.path.isdir(pasta) else []
        for n in nomes:
            if len(fila) >= 600: break
            po_ = os.path.join(core.ORIG, n)
            if not os.path.isfile(po_): continue
            try:
                mt_ = os.path.getmtime(os.path.join(pasta, n)); antes_n = len(fila)
                if standalone and prontos.get(n) == mt_: continue
                orig = {l[1]: l[2] for l in ler_arquivo(po_) if l[0] == 'U'}
                for l in ler_arquivo(os.path.join(pasta, n)):
                    if l[0] == 'U' and (l[1] in feitos or palavra_errada(orig.get(l[1], ''), l[2], cfg['idioma'])) and l[1] not in lidas and l[2] != orig.get(l[1], l[2]) and orig.get(l[1]):
                        fila.append((n, l[1], orig[l[1]], l[2]))
                if len(fila) == antes_n: prontos[n] = mt_
            except OSError:
                continue
        if fila:
            antes_ = tot['lidas']
            ths = [threading.Thread(target=trabalhar, args=(u, fila), daemon=True) for u in urls]
            for t in ths: t.start()
            for t in ths: t.join()
            if tot['lidas'] == antes_ and not parar.is_set():       # ninguem conseguiu ler nada (servidor fora / sem resposta): nao fica girando
                if standalone: log('Reader: no usable answer from the server(s); stopped. Run it again later.'); break
                for _ in range(30):
                    if parar.is_set() or (fim_ev is not None and fim_ev.is_set()): break
                    time.sleep(1)
                continue
            if not avisou[0] and not base['think_rev']:
                gastos = {u_: STATS.get(u_, {}).get('think', 0) - pens0[u_] for u_ in urls}
                if any(v_ > 0 for v_ in gastos.values()):
                    avisou[0] = True
                    log('Reader: WARNING - the model is "thinking" (%s characters) even though Think is off for the Reader. '
                        'This model may ignore the no-think setting; use a non-thinking model/PC for the Reader if it is slow.'
                        % ', '.join('%s: %d' % (u_, v_) for u_, v_ in gastos.items() if v_ > 0))
            if time.time() - ult_log[0] > 60:
                log('Reader: %d line(s) read, %d marked (%d by checks (tags, spelling, garbage), %d by the model).' % (tot['lidas'], tot['meca'] + tot['modelo'], tot['meca'], tot['modelo']))
                ult_log[0] = time.time()
            continue
        if standalone or (fim_ev is not None and fim_ev.is_set()): break
        for _ in range(30):                      # nada novo para ler: espera (a traducao continua gerando linhas)
            if parar.is_set() or (fim_ev is not None and fim_ev.is_set()): break
            time.sleep(1)
    log('Reader: finished. %d line(s) read, %d marked (%d by checks (tags, spelling, garbage), %d by the model).' % (tot['lidas'], tot['meca'] + tot['modelo'], tot['meca'], tot['modelo']))


CHECAR_INGLES = False       # trecho em ingles misturado na traducao: desligado por enquanto
_ING_PAL = {'the', 'and', 'you', 'your', 'with', 'this', 'that', 'are', 'from', 'have', 'not', 'what', 'they'}
_RE_PAL_MIN = re.compile(r"[a-z]+")


def motivo_texto(en, pt, vocab, dele, idioma):
    """Erros de escrita achados SEM modelo (palavra com letra faltando, palavra repetida, trecho em ingles): motivo no idioma de destino, ou None."""
    port = str(idioma).lower().startswith(('brazilian', 'portuguese'))
    po_w = set(w.lower() for w in RE_PT.findall(en))
    for w in dict.fromkeys(x.lower() for x in RE_PT.findall(pt)):
        if vocab.get(w, 0) <= 1 and w in dele and w not in po_w:
            return ('palavra com erro de digitacao: "%s" (parece "%s")' if port else 'typo: "%s" (looks like "%s")') % (w, dele[w])
    m_ = re.search(r"(?<!\w)([^\W\d_]{3,})\s+\1(?!\w)", pt, flags=re.I | re.U)
    if m_ and not re.search(r"(?<!\w)%s\s+%s(?!\w)" % ((re.escape(m_.group(1)),) * 2), en, flags=re.I | re.U) and m_.group(1).lower() not in ('that', 'had', 'bye', 'very'):
        return ('palavra repetida: "%s %s"' if port else 'repeated word: "%s %s"') % (m_.group(1), m_.group(1))
    if port and CHECAR_INGLES:
        ing = {w for w in _RE_PAL_MIN.findall(re.sub(r'<[^>]*>|\[[^\]]*\]', ' ', pt)) if w in _ING_PAL}
        if len(ing) >= 2 and len(pt) < 400 and pt != en:
            return ('trecho em ingles sem traduzir: "%s"' if port else 'English left untranslated: "%s"') % ' / '.join(sorted(ing)[:3])
    return None


def retraduzir_think(cfg, en, parar=None, think=True):
    """Traduz UMA frase (texto original escapado) de novo, direto: com Think (nivel 'low' se o PC nao tem Think) ou sem Think (think=False). -> texto traduzido."""
    parar = parar or threading.Event()
    cfg = dict(cfg); cfg['think_rev'] = bool(think)
    perfis = {u: dict(p) for u, p in (cfg.get('perfis') or {}).items()}
    for p in perfis.values():
        if think and p.get('think', 'off') == 'off': p['think'] = 'low'
    cfg['perfis'] = perfis
    urls = [u for u in (cfg.get('urls') or [cfg['url']]) if u in perfis] or [cfg['url']]
    cfg['url'] = urls[0]; cfg['urls'] = urls
    cfg.pop('_pool', None)
    cfg['glossario'] = carregar_glossario(cfg.get('idioma'))
    if cfg.get('auto_gloss'):
        try: cfg['auto'] = construir_glossario_auto(cfg, lambda *x: None)
        except Exception: pass
    user = '1\t' + en
    r = _chat_seguro(cfg, montar_system(cfg, user), user, parar)
    if not r: raise core.PonteErro('no answer from the model')
    res = interpretar(r, 1)
    if 1 not in res: raise core.PonteErro('no usable answer from the model')
    mot = motivo_invalido(en, res[1])
    if mot and not mot.startswith('unexpected length'): raise core.PonteErro('answer rejected: ' + mot)
    return res[1]


def traduzir_lote(cfg, itens, parar):
    """itens: [(idx, uid, texto_esc)] -> (ok{idx: nova}, falhas[idx])"""
    if parar.is_set(): raise Parar()
    user = '\n'.join('%d\t%s' % (k + 1, t) for k, (_, _, t) in enumerate(itens))
    system = montar_system(cfg, user)
    ok, falta = {}, list(range(len(itens)))
    if len(itens) > 1:
        r = _chat_seguro(cfg, system, user, parar)
        if r is None:
            r = _chat_seguro(cfg, system, user, parar, RETRY)
        res = interpretar(r, len(itens)) if r else {}
        for k in list(falta):
            if k + 1 in res and valido(itens[k][2], res[k + 1]):
                ok[itens[k][0]] = res[k + 1]; falta.remove(k)
    for k in falta:                              # tenta cada linha sozinha
        u1 = '1\t' + itens[k][2]; s1 = montar_system(cfg, u1)
        for t in range(cfg['tentativas'] + 1):
            r = _chat_seguro(cfg, s1, u1, parar, RETRY if t else None)
            res = interpretar(r, 1) if r else {}
            if 1 in res and valido(itens[k][2], res[1]):
                ok[itens[k][0]] = res[1]; break
            MOTIVOS[itens[k][1]] = (motivo_invalido(itens[k][2], res[1]) if 1 in res
                                    else 'no usable answer from the model')
    if cfg.get('conciso') and ok:
        # o jogo exige tamanho: o que passar de ~5% do original ganha uma segunda passada pedindo versao mais curta
        longas = []
        for (idx, uid, t) in itens:
            if idx in ok and len(t) >= 12:
                en_b = len(core.unesc(t).encode('utf-8')); nv_b = len(core.unesc(ok[idx]).encode('utf-8'))
                if nv_b > en_b * 1.05:
                    longas.append((uid, t, ok[idx], en_b, idx))
        if longas:
            curtas_ = _encurtar_duas_vias(cfg, [(u, en, nv, mx) for (u, en, nv, mx, _i) in longas], parar)
            # passo extra: confere se a versao curta ainda faz sentido em relacao a traducao bruta (e corrige se preciso)
            conf = _conferir_curta(cfg, [(u, en, nv, curtas_[u], mx) for (u, en, nv, mx, _i) in longas if u in curtas_], parar)
            for (u, en, nv, mx, i) in longas:
                if u in curtas_:
                    CONC['curtas'] += 1
                    fin = conf.get(u, curtas_[u])
                    if fin != curtas_[u]: CONC['melhoradas'] += 1
                    else: CONC['mantidas'] += 1
                    ok[i] = fin
    ok = revisar_lote(cfg, itens, ok, parar)
    return ok, [itens[k][0] for k in range(len(itens)) if itens[k][0] not in ok]


# ------------------------------------------------------------------ execucao
def montar_lotes(linhas, pend, lote_chars, lote_max):
    lotes, atual, ch = [], [], 0
    for i in pend:
        t = linhas[i][2]
        if atual and (ch + len(t) > lote_chars or len(atual) >= lote_max):
            lotes.append(atual); atual, ch = [], 0
        atual.append((i, linhas[i][1], t)); ch += len(t)
    if atual: lotes.append(atual)
    return lotes


class Velocidade:
    """Linhas/s numa janela movel (padrao 120 s): reflete a velocidade ATUAL, nao a media desde o inicio."""
    def __init__(self, janela=120.0):
        self.j = janela; self.pts = collections.deque()
    def add(self, feitas):
        t = time.time(); self.pts.append((t, feitas))
        while len(self.pts) > 2 and t - self.pts[0][0] > self.j: self.pts.popleft()
    def vel(self):
        if len(self.pts) < 2: return 0.0
        (t0, f0), (t1, f1) = self.pts[0], self.pts[-1]
        return (f1 - f0) / (t1 - t0) if t1 > t0 else 0.0


def rodar(cfg, log=print, prog=lambda f, m: None, parar=None):
    parar = parar or threading.Event()
    if not cfg.get('modelo'): raise core.PonteErro('Choose a model.')
    perf_todos = dict(cfg.get('perfis') or {})
    inicial = list(cfg.get('urls') or [cfg['url']])
    bons = preparar_servidores(cfg, log)
    ignorados = set(inicial) - set(bons)
    candidatos = [u for u in dict.fromkeys(inicial + list(cfg.get('candidatos') or [])) if u not in ignorados]
    ativos_f = cfg.get('ativos')
    pasta = cfg['pasta']
    preparar_pasta(pasta, log)
    cfg['glossario'] = carregar_glossario(cfg.get('idioma'))
    reenfileirar_lixo(cfg, log)
    if cfg.get('auto_gloss'): cfg['auto'] = construir_glossario_auto(cfg, log)
    feitos = carregar_feitos()
    nomes = [n for n in nomes_origem() if categoria_de(n) in cfg['cats']]
    nomes.sort(key=lambda n: (ORDEM.index(categoria_de(n)) if categoria_de(n) in ORDEM else 99, n))
    if cfg.get('max_arquivos'): nomes = nomes[:cfg['max_arquivos']]
    log('Counting pending lines ...')
    plano = []
    for n in nomes:
        linhas, pend = pendentes_do_arquivo(n, pasta, feitos)
        if pend: plano.append(n)
    total = 0
    for n in plano:
        total += len(pendentes_do_arquivo(n, pasta, feitos)[1])
    if not total:
        log('Nothing pending in the selected categories.'); prog(1.0, 'Nothing pending'); return dict(feitas=0, falhas=0)
    bloquear(plano)
    log('Pending: %d lines in %d file(s). Model: %s' % (total, len(plano), cfg['modelo']))
    est = dict(feitas=0, falhas=0, t0=time.time(), lotes=0)
    _T0[0] = est['t0']
    medidor = Velocidade(); medidor.add(0)
    bat = Batimento(prog)
    L = threading.RLock()
    pa = cfg.get('prog_arquivo') or (lambda fr, nome: None)
    arquivos = collections.deque(plano)

    def processar(n, u, cu, npar):
        """Traduz um arquivo inteiro usando so o servidor u (com npar requisicoes em paralelo). -> 'ok' | 'parado' | 'caiu'"""
        with L:
            caminho = garantir_copia(n, pasta)
            linhas, pend = pendentes_do_arquivo(n, pasta, feitos)
        if not pend: return 'ok'
        fidx = plano.index(n) + 1; fpend = len(pend); fdone = 0
        novos = []; ult = [time.time()]
        with L:
            pa(0.0, n)
            bat.marcar((n, fidx, len(plano), 0, fpend, est['feitas'] + est['falhas'], total, medidor.vel(), 0, est['falhas']),
                       min(1.0, (est['feitas'] + est['falhas']) / total), '%s (file %d/%d) | %s of %s lines' % (n, fidx, len(plano), format(est['feitas'] + est['falhas'], ','), format(total, ',')))
        def checkpoint():
            with L:
                gravar_arquivo(caminho, linhas)
                if novos:
                    os.makedirs(core.DADOS, exist_ok=True)
                    with open(FEITOS, 'a', encoding='ascii') as f:
                        f.write(''.join('%d\n' % x for x in novos))
                    feitos.update(novos)
                    novos.clear()
                ult[0] = time.time()
        fila = collections.deque(pend); trava = threading.Lock(); resq = queue.Queue()
        def tirar():
            with trava:
                lt, ch = [], 0
                while fila and len(lt) < cu['lote_max']:
                    i = fila[0]; t = linhas[i][2]
                    if lt and ch + len(t) > cu['lote_chars']: break
                    fila.popleft(); lt.append((i, linhas[i][1], t)); ch += len(t)
                return lt
        def devolver(lt):
            with trava: fila.extendleft(reversed([x[0] for x in lt]))
        def trabalhador():
            rastreado = bat.rastrear(traduzir_lote)
            try:
                while not parar.is_set():
                    lt = tirar()
                    if not lt: break
                    try:
                        ok, fal = rastreado(cu, lt, parar)
                    except Parar:
                        devolver(lt); break
                    except core.PonteErro as e:
                        devolver(lt); resq.put(('erro', str(e))); break
                    resq.put(('ok', lt, ok, fal))
            finally:
                resq.put(('fim',))
        with ThreadPoolExecutor(max_workers=max(1, npar)) as ex:
            for _ in range(max(1, npar)): ex.submit(trabalhador)
            vivos = max(1, npar)
            try:
                while vivos:
                    try:
                        item = resq.get(timeout=1.0)
                    except queue.Empty:
                        continue
                    if item[0] == 'fim':
                        vivos -= 1; continue
                    if item[0] == 'erro':
                        with L: log('Server %s has a problem (%s).' % (u, item[1][:120]))
                        continue
                    _, lt, ok, fal = item
                    with L:
                        for i, nova in ok.items():
                            linhas[i] = ('U', linhas[i][1], nova); novos.append(linhas[i][1])
                        est['feitas'] += len(ok); est['falhas'] += len(fal); est['lotes'] += 1; fdone += len(ok) + len(fal)
                        if fal:
                            with open(FALHAS, 'a', encoding='utf-8') as f:
                                for i in fal: f.write('%s\tU%07d\t%s\n' % (n, linhas[i][1], MOTIVOS.get(linhas[i][1], '?')))
                        if est['lotes'] % 10 == 1 and ok:
                            i0 = next(iter(ok)); eo = [t for (ii, _, t) in lt if ii == i0][0]
                            log('  e.g.: %s\n    -> %s' % (eo[:300], ok[i0][:300]))
                        medidor.add(est['feitas'] + est['falhas']); vel = medidor.vel()
                        rest = (total - est['feitas'] - est['falhas']) / vel if vel > 0 else 0
                        console(n, fidx, len(plano), fdone, fpend, est['feitas'] + est['falhas'], total, vel, rest, est['falhas'], srv=u)
                        msg = ('%s (file %d/%d) | %s of %s lines | %.1f lines/s | failures %d | %s elapsed | ~%s left' %
                               (n, fidx, len(plano), format(est['feitas'], ','), format(total, ','), vel, est['falhas'], _hms(time.time() - est['t0']), _hms(rest)))
                        if cfg.get('conciso'):
                            msg += ' | shortened %d (kept %d, improved %d)' % (CONC['curtas'], CONC['mantidas'], CONC['melhoradas'])
                        frac = min(1.0, (est['feitas'] + est['falhas']) / total)
                        bat.marcar((n, fidx, len(plano), fdone, fpend, est['feitas'] + est['falhas'], total, vel, rest, est['falhas']), frac, msg)
                        prog(frac, msg); pa(fdone / max(1, fpend), n)
                    if time.time() - ult[0] > 15 or len(linhas) < 3000:
                        checkpoint()
            except BaseException:
                with trava: fila.clear()
                raise
        checkpoint()
        if parar.is_set(): return 'parado'
        return 'caiu' if fila else 'ok'

    erros = []
    emcurso = [0]
    def esta_ativo(u):
        if ativos_f is None: return True
        try: return u in ativos_f()
        except Exception: return True

    def preparar_um(u):
        """Servidor marcado depois do inicio: confere (liga o local se preciso) e monta o perfil. -> perfil ou None"""
        try:
            if eh_local(u): garantir_servidor(u, log)
            ms = listar_modelos(u)
        except core.PonteErro as e:
            with L: log('Server %s ignored: %s' % (u, e))
            return None
        p = dict(ctx=cfg['ctx'], paralelo=cfg['paralelo'], lote_max=cfg['lote_max']); p.update(perf_todos.get(u, {}))
        cfg['perfis'][u] = p          # antes de conferir: o modelo escolhido para ESTE pc vem do perfil dele
        if modelo_de(cfg, u) not in ms:
            cfg['perfis'].pop(u, None)
            with L: log('Server %s ignored: model "%s" is not installed there (installed: %s). Fix it and untick/tick "Use" again.' % (u, modelo_de(cfg, u), ', '.join(ms) or 'none'))
            return None
        with L: log('Server %s enabled: model %s | context %d | parallel %d | %d lines per batch' % (u, modelo_de(cfg, u), p['ctx'], p['paralelo'], p['lote_max']))
        return p

    def grupo(u):
        """Um servidor: pega arquivos inteiros da fila enquanto estiver marcado na tela. Desmarcado = termina o arquivo atual e espera."""
        cu = None; npar = 1; parado_aviso = False
        try:
            bloq = False
            while not parar.is_set():
                if bloq:
                    with L:
                        if not arquivos and emcurso[0] == 0: return
                    if esta_ativo(u): time.sleep(0.5); continue
                    bloq = False
                n = None
                with L:
                    if not arquivos and emcurso[0] == 0: return
                    if arquivos and esta_ativo(u):
                        n = arquivos.popleft(); emcurso[0] += 1
                if n is None:
                    time.sleep(0.5); continue
                try:
                    if cu is None:
                        p = cfg['perfis'].get(u) or preparar_um(u)
                        if p is None:
                            with L: arquivos.appendleft(n)
                            bloq = True          # espera o usuario desmarcar/marcar de novo; nao desiste do servidor
                            continue
                        cu = dict(cfg, ctx=p['ctx'], lote_max=p['lote_max'], lote_chars=p['lote_max'] * CHARS_POR_LINHA, _pool=Pool([u]))
                        npar = p['paralelo']
                    r = processar(n, u, cu, npar)
                    if r == 'caiu':
                        with L:
                            arquivos.appendleft(n)
                            log('Server %s went offline; the others continue. (file %s goes back to the queue)' % (u, n))
                        return
                    if r == 'parado': return
                finally:
                    with L: emcurso[0] -= 1
        except BaseException as e:
            erros.append(e)

    grupos = [threading.Thread(target=grupo, args=(u,), daemon=True) for u in candidatos]
    try:
        for t in grupos: t.start()
        avisou = [False]
        while any(t.is_alive() for t in grupos):
            for t in grupos: t.join(timeout=0.5)
            with L:
                sem = bool(arquivos) and emcurso[0] == 0 and not any(esta_ativo(u) for u in candidatos)
            if sem and not avisou[0]:
                avisou[0] = True; log('No server enabled: enable one to continue (or click Stop).')
            elif not sem: avisou[0] = False
    finally:
        liberar_modelos(cfg, log)
        bat.parar()
        sys.stdout.write('\n'); sys.stdout.flush()
    if erros: raise erros[0]
    if parar.is_set():
        log('Stopped by user. Progress was saved; run again to continue.')
    elif arquivos:
        raise core.PonteErro('All servers went offline. Progress was saved; run again when they are back.')
    log('Summary: %d lines translated, %d failed (see dados\\ollama_falhas.txt).' % (est['feitas'], est['falhas']))
    if cfg.get('consist_auto') and not parar.is_set():
        consistencia(cfg, log)
    prog(1.0 if not parar.is_set() else est['feitas'] / max(1, total), 'Done' if not parar.is_set() else 'Stopped')
    return est


_CORES = ['36', '33', '35', '32', '34']  # ciano, amarelo, magenta, verde, azul
_SRV = {}
_ANSI = None


def _ansi():
    global _ANSI
    if _ANSI is None:
        ok = sys.stdout.isatty() and not os.environ.get('NO_COLOR')
        if ok and os.name == 'nt':
            os.system('')  # liga as cores ANSI no terminal do Windows 10+
        _ANSI = ok
    return _ANSI


_T0 = [time.time()]      # inicio da etapa em andamento (traducao, revisao ou encaixe)


def console(nome, fi, nf, fd, fp, td, tt, vel, rest, falhas, extra='', srv=None):
    pf = 100.0 * fd / max(1, fp); pt = 100.0 * td / max(1, tt)
    barra = '#' * int(pf / 5) + '.' * (20 - int(pf / 5))
    lin = ('[%s] %5.1f%% file %s (%d/%d) | TOTAL %5.1f%% | %.1f lines/s | %s elapsed | ~%s left | extra %d%s'
           % (barra, pf, nome, fi, nf, pt, vel, _hms(time.time() - _T0[0]), _hms(rest), falhas, extra))
    if srv is not None: _SRV.setdefault(srv, len(_SRV))
    if srv is not None and len(_SRV) > 1:
        i = _SRV[srv]
        tag = 'PC%d %s' % (i + 1, srv.replace('http://', '').split(':')[0] if srv else '')
        lin = '<%s> %s' % (tag, lin)
        if _ansi(): lin = '\033[%sm%s\033[0m' % (_CORES[i % len(_CORES)], lin)
    sys.stdout.write('\r' + lin + '   ')
    sys.stdout.flush()


class Batimento:
    """Mostra, a cada segundo, que ha lotes em andamento (e ha quanto tempo), mesmo antes de o lote terminar."""
    def __init__(self, prog):
        self.prog = prog; self.ativos = {}; self.ult = None; self.fim = threading.Event()
        threading.Thread(target=self._loop, daemon=True).start()

    def marcar(self, args, frac, msg):
        self.ult = (args, frac, msg)

    def rastrear(self, fn):
        def w(*a, **k):
            tid = threading.get_ident(); self.ativos[tid] = time.time()
            try: return fn(*a, **k)
            finally: self.ativos.pop(tid, None)
        return w

    def _loop(self):
        while not self.fim.wait(1.0):
            ats = list(self.ativos.values()); ult = self.ult
            if not ats or not ult: continue
            extra = ' | %d batch(es) running, oldest for %ds' % (len(ats), int(time.time() - min(ats)))
            args, frac, msg = ult
            self.prog(frac, msg + extra)

    def parar(self):
        self.fim.set()


def carregar_set(caminho):
    st = set()
    if os.path.isfile(caminho):
        with open(caminho, 'r', encoding='ascii', errors='ignore') as f:
            for ln in f:
                if ln.strip().isdigit(): st.add(int(ln.strip()))
    return st


def traduzir_em_pedacos(cfg, uid, texto, parar, frases=False):
    """Traduz um texto dificil por partes (paragrafos; se preciso, frases). -> traducao ou None."""
    partes = re.split(r'((?:\\n)+)' if not frases else r'((?:\\n)+|(?<=[.!?]) +)', texto)
    saida = []
    for k, p in enumerate(partes):
        miolo = p.strip()
        if k % 2 or not miolo:            # separadores ficam como estao
            saida.append(p); continue
        ok, _ = traduzir_lote(cfg, [(0, uid, miolo)], parar)
        if 0 not in ok:
            if frases: return None
            sub = traduzir_em_pedacos(cfg, uid, miolo, parar, True)
            if sub is None: return None
            ok = {0: sub}
        saida.append(p.replace(miolo, ok[0], 1))
    nova = ''.join(saida)
    m = motivo_invalido(texto, nova)
    if m:
        MOTIVOS[uid] = m
        return None
    return nova


def corrigir_falhas(cfg, log, parar, prog=lambda f, m: None):
    """Retraduz as linhas registradas em ollama_falhas.txt. As que continuarem falhando ficam registradas.
    Mostra progresso como as outras etapas e usa todos os servidores ao mesmo tempo."""
    falhas = ler_falhas()
    if not falhas: return 0
    pasta = cfg['pasta']
    feitos = carregar_feitos()
    por_arq = collections.OrderedDict()
    for u, (n, _) in sorted(falhas.items()):
        if categoria_de(n) in cfg['cats'] and os.path.isfile(os.path.join(core.ORIG, n)):
            por_arq.setdefault(n, []).append(u)
    total = sum(len(v) for v in por_arq.values())
    if not total: return 0
    log('Fixing %d failed line(s) ...' % total)
    c = dict(cfg, revisar=False)
    L = threading.RLock()
    est = dict(feitas=0, certas=0, t0=time.time())
    _T0[0] = est['t0']
    bat = Batimento(prog)
    pa = cfg.get('prog_arquivo') or (lambda fr, nome: None)
    medidor = Velocidade(); medidor.add(0)
    trad_r = bat.rastrear(traduzir_em_pedacos)
    try:
        for fi, (n, uids) in enumerate(por_arq.items(), 1):
            caminho = garantir_copia(n, pasta)
            linhas = ler_arquivo(caminho)
            orig = {l[1]: l[2] for l in ler_arquivo(os.path.join(core.ORIG, n)) if l[0] == 'U'}
            pos = {l[1]: i for i, l in enumerate(linhas) if l[0] == 'U'}
            pend = []
            for u in uids:
                if u not in pos or u in feitos or linhas[pos[u]][2] != orig.get(u):
                    with L: falhas.pop(u, None); est['feitas'] += 1
                else:
                    pend.append(u)
            fdone = [0]
            def uma(u):
                if parar.is_set(): raise Parar()
                nova = trad_r(c, u, orig[u], parar)
                with L:
                    if nova is None:
                        falhas[u] = (n, MOTIVOS.get(u, falhas[u][1]))
                        log('  U%07d still failing: %s' % (u, falhas[u][1]))
                    else:
                        linhas[pos[u]] = ('U', u, nova)
                        gravar_arquivo(caminho, linhas)
                        with open(FEITOS, 'a', encoding='ascii') as f: f.write('%d\n' % u)
                        falhas.pop(u, None); est['certas'] += 1
                        log('  U%07d fixed' % u)
                    est['feitas'] += 1; fdone[0] += 1
                    medidor.add(est['feitas']); vel = medidor.vel()
                    rest = (total - est['feitas']) / vel if vel > 0 else 0
                    console(n, fi, len(por_arq), fdone[0], max(1, len(pend)), est['feitas'], total, vel, rest, est['feitas'] - est['certas'])
                    msg = ('Fixing failed lines | %s | %d/%d | fixed %d | %s elapsed | ~%s left' %
                           (n, est['feitas'], total, est['certas'], _hms(time.time() - est['t0']), _hms(rest)))
                    frac = min(1.0, est['feitas'] / total)
                    bat.marcar((n, fi, len(por_arq), fdone[0], len(pend), est['feitas'], total, vel, rest, 0), frac, msg)
                    prog(frac, msg); pa(fdone[0] / max(1, len(pend)), n)
            with L:
                pa(0.0, n)
                bat.marcar((n, fi, len(por_arq), 0, len(pend), est['feitas'], total, 0, 0, 0), min(1.0, est['feitas'] / total),
                           'Fixing failed lines | %s | %d/%d' % (n, est['feitas'], total))
            with ThreadPoolExecutor(max_workers=n_workers(cfg)) as ex:
                futs = [ex.submit(uma, u) for u in pend]
                try:
                    for fu in as_completed(futs): fu.result()
                except BaseException:
                    for fu in futs: fu.cancel()
                    raise
            sys.stdout.write('\n'); sys.stdout.flush()
    finally:
        liberar_modelos(cfg, log)
        bat.parar()
        gravar_falhas(falhas)
    log('Failures fixed: %d of %d, in %s.' % (est['certas'], total, _hms(time.time() - est['t0'])))
    return est['certas']


GLOSS_ERROS = os.path.join(core.DADOS, 'glossario_erros.txt')


def _formas_glossario(valor, termo=''):
    """Formas aceitas de uma entrada do glossario: tira comentarios depois de ':' e '(...)', separa por ' ou ', '/' e ','."""
    v = re.sub(r'\([^)]*\)', ' ', valor.split(':', 1)[0])
    fs = []
    for x in re.split(r'\s+ou\s+|/|,', v):
        x = x.strip()
        if not x: continue
        if len(x.split()) > max(4, 2 * len(termo.split())): break         # frase longa = explicacao, nao uma forma; dali em diante e tudo nota
        fs.append(x)
    return fs or [termo.strip() or valor.strip()]          # so explicacao (ex.: 'nao alterar a escrita'): vale o proprio termo


def regras_glossario(glossario):
    return [(t, v, re.compile(r'(?<!\w)' + re.escape(t) + r'(?!\w)'), [f.lower() for f in _formas_glossario(v, t)]) for t, v in glossario]


def violacoes_linha(regras, en, pt):
    """[(termo, valor)] do glossario manual que o original tem e a traducao nao usa."""
    tl = pt.lower(); out = []
    for t, v, rx, fs in regras:
        if not rx.search(en) or any(f in tl for f in fs): continue
        # o termo mais longo manda: "Black Sun Marauders" tem a sua propria linha, entao ali nao vale a regra de "Marauders"
        cob = [m.span() for t2, _v2, rx2, _f2 in regras if len(t2) > len(t) and t in t2 for m in rx2.finditer(en)]
        if all(any(a <= m.start() and m.end() <= b for a, b in cob) for m in rx.finditer(en)): continue
        out.append((t, v))
    return out


def violacoes_glossario(pasta, nomes, glossario, log=print, cfg=None):
    """Linhas traduzidas cujo ingles tem um termo do glossario e a traducao nao usa nenhuma das formas esperadas.
    -> lista de (arquivo, uid, termo, esperado, ingles, traducao). Grava o relatorio em dados/glossario_erros.txt."""
    regras = regras_glossario(glossario)
    excl = {a.lower() for a, _ in glossario}
    out = []
    for n in nomes:
        po = os.path.join(core.ORIG, n)
        orig = {l[1]: l[2] for l in ler_arquivo(po) if l[0] == 'U'} if os.path.isfile(po) else {}
        for l in ler_arquivo(os.path.join(pasta, n)):
            if l[0] != 'U' or l[2] == orig.get(l[1], l[2]):
                continue
            en = orig.get(l[1], '')
            tl = l[2].lower()
            for termo, valor in violacoes_linha(regras, en, l[2]):
                    out.append((n, l[1], termo, ' / '.join(_formas_glossario(valor, termo)), en, l[2]))
            if cfg and cfg.get('auto'):          # glossario automatico: mesma checagem
                for o, t in termos_auto(cfg, en, excl):
                    if o in en and t.lower() not in tl:
                        out.append((n, l[1], o + ' [auto]', t, en, l[2]))
    try:
        with open(GLOSS_ERROS, 'w', encoding='utf-8', newline='\n') as f:
            f.write('# Lines that break the glossary: file | id | term -> expected | English | current translation\n')
            for n, u, t, e, en, tr in out:
                f.write('%s | %s | %s -> %s | %s | %s\n' % (n, u, t, e, en.replace('\n', ' ')[:200], tr.replace('\n', ' ')[:200]))
    except OSError:
        pass
    return out


def corrigir_tags_glossario(pasta, nomes, glossario, log=print):
    """Entradas do glossario do tipo '[Tag] = [Outra]' sao trocadas direto no texto (sem modelo): onde o ingles tem [Tag]
    e a traducao ficou com [Tag], vira [Outra]; se a tag sumiu da traducao, e recolocada no inicio ou no fim, como no ingles.
    -> numero de linhas alteradas."""
    tags = [(a, b) for a, b in glossario if a.startswith('[') and a.endswith(']') and b.startswith('[') and b.endswith(']') and a != b]
    if not tags:
        return 0
    total = 0
    for n in nomes:
        po = os.path.join(core.ORIG, n)
        orig = {l[1]: l[2] for l in ler_arquivo(po) if l[0] == 'U'} if os.path.isfile(po) else {}
        caminho = os.path.join(pasta, n)
        linhas = ler_arquivo(caminho)
        mudou = False
        for i, l in enumerate(linhas):
            if l[0] != 'U' or l[2] == orig.get(l[1], l[2]):
                continue
            t = l[2]
            en = orig.get(l[1], '')
            for a, b in tags:
                if a not in en:
                    continue
                if a in t:
                    t = t.replace(a, b)                                  # tag ficou em ingles: troca
                elif b not in t:                                         # tag sumiu: poe de volta onde estava no ingles
                    if en.lstrip().startswith(a):
                        t = b + ' ' + t.lstrip()
                    elif en.rstrip().endswith(a):
                        t = t.rstrip() + ' ' + b
            if t != l[2]:
                linhas[i] = ('U', l[1], t); mudou = True; total += 1
        if mudou:
            gravar_arquivo(caminho, linhas)
    if total:
        log('Glossary tags replaced directly in %d line(s) (no model needed).' % total)
    return total


def linhas_com_palavras_erradas(pasta, nomes, idioma=None):
    """{arquivo: {uid}} das linhas traduzidas que usam uma palavra da lista de palavras erradas (e o original nao)."""
    out = {}
    if not palavras_erradas(idioma)[0]: return out
    for n in nomes:
        po = os.path.join(core.ORIG, n)
        orig = {l[1]: l[2] for l in ler_arquivo(po) if l[0] == 'U'} if os.path.isfile(po) else {}
        for l in ler_arquivo(os.path.join(pasta, n)):
            if l[0] == 'U' and l[2] != orig.get(l[1], l[2]) and palavra_errada(orig.get(l[1], ''), l[2], idioma):
                out.setdefault(n, set()).add(l[1])
    return out


def linhas_com_termos(pasta, nomes, glossario, cfg=None):
    """{arquivo: {uid}} das linhas traduzidas cujo ingles usa algum termo (que nao e tag) do glossario."""
    rx = [re.compile(r'(?<!\w)' + re.escape(a) + r'(?!\w)') for a, b in glossario if not (a.startswith('[') and b.startswith('['))]
    out = {}
    excl = {a.lower() for a, _ in glossario}
    if not rx and not (cfg and cfg.get('auto')):
        return out
    for n in nomes:
        po = os.path.join(core.ORIG, n)
        orig = {l[1]: l[2] for l in ler_arquivo(po) if l[0] == 'U'} if os.path.isfile(po) else {}
        for l in ler_arquivo(os.path.join(pasta, n)):
            if l[0] != 'U' or l[2] == orig.get(l[1], l[2]): continue
            en = orig.get(l[1], '')
            if any(r.search(en) for r in rx) or (cfg and cfg.get('auto') and any(o in en for o, _t in termos_auto(cfg, en, excl))):
                out.setdefault(n, set()).add(l[1])
    return out


def _checar_glossario(cfg, pasta, nomes, log):
    if not cfg['glossario'] and not (cfg.get('auto') or {}).get('n'):
        log('The glossary for %s and the auto glossary are both empty: nothing to check. Use "Edit glossary..." in Edit translations.' % (cfg.get('idioma') or ''))
        return {}, []
    lista_v = violacoes_glossario(pasta, nomes, cfg['glossario'], log, cfg)
    viol = {}
    for n_, u_, t_, e_, en_, tr_ in lista_v: viol.setdefault(n_, set()).add(u_)
    por_termo = collections.Counter(t_ for _n, _u, t_, *_r in lista_v)
    log('Glossary check: %d line(s) break the glossary%s. Report: %s' % (
        len(lista_v), (' (' + ', '.join('%s: %d' % (k, v) for k, v in por_termo.most_common(8)) + ')') if lista_v else '', GLOSS_ERROS))
    return viol, lista_v


def revisar_arquivos(cfg, log=print, prog=lambda f, m: None, parar=None):
    """2a etapa: relê os arquivos ja traduzidos e corrige no lugar. Cada linha so e revisada uma vez.
    Mesmo funcionamento da traducao: um grupo por servidor, cada um pega arquivos inteiros da fila."""
    parar = parar or threading.Event()
    if cfg.get('gloss_listar'):                       # so listar: nao precisa de modelo nem de servidor
        pasta = cfg['pasta']; preparar_pasta(pasta, log)
        cfg['glossario'] = carregar_glossario(cfg.get('idioma'))
        nomes_ = [n for n in sorted(os.listdir(pasta)) if n.lower().endswith('.txt') and not n.startswith('_') and categoria_de(n) in cfg['cats']]
        cfg['auto_gloss'] = True; cfg['auto'] = construir_glossario_auto(cfg, log)      # confere tambem o glossario automatico
        _checar_glossario(cfg, pasta, nomes_, log)
        return dict(mudou=0, feitas=0)
    if cfg.get('consist'):                              # so deixa os textos iguais com a mesma traducao: nao precisa de modelo
        preparar_pasta(cfg['pasta'], log)
        consistencia(cfg, log)
        return dict(mudou=0, feitas=0)
    if not cfg.get('modelo'): raise core.PonteErro('Choose a model.')
    perf_todos = dict(cfg.get('perfis') or {})
    inicial = list(cfg.get('urls') or [cfg['url']])
    bons = preparar_servidores(cfg, log)
    ignorados = set(inicial) - set(bons)
    candidatos = [u for u in dict.fromkeys(inicial + list(cfg.get('candidatos') or [])) if u not in ignorados]
    ativos_f = cfg.get('ativos')
    pasta = cfg['pasta']
    preparar_pasta(pasta, log)
    cfg['glossario'] = carregar_glossario(cfg.get('idioma'))
    gfix = bool(cfg.get('gloss_fix') or cfg.get('gloss_listar') or cfg.get('badfix'))     # so as linhas que quebram o glossario / tem palavra errada
    badfix = bool(cfg.get('badfix'))
    pular_f = bool(cfg.get('pular_falhas'))
    marc = bool(cfg.get('marcadas'))
    if marc:        # Review so das linhas marcadas no log: volta ao texto anterior e revisa de novo (com Think)
        if not cfg.get('retomar'):
            try: os.remove(MARCAS_ATIVAS)
            except OSError: pass
            aplicar_marcas(cfg, log)
        marc_uids = carregar_set(MARCAS_ATIVAS)
        if not marc_uids:
            log('No marked lines. In the log, click "[mark to manual review]" under an example you do not like.'); return dict(mudou=0, feitas=0)
    if not gfix and not pular_f and not marc:
        try:
            corrigir_falhas(cfg, log, parar, prog)
        except Parar:
            log('Stopped by user. Progress was saved; run again to continue.')
            return dict(mudou=0, feitas=0)
    if cfg.get('auto_gloss') and not gfix: cfg['auto'] = construir_glossario_auto(cfg, log)
    if gfix:        # Glossary fix usa os DOIS: o glossario manual e o automatico (nomes/termos aprendidos)
        cfg['auto_gloss'] = True
        cfg['auto'] = construir_glossario_auto(cfg, log)
    if gfix: cfg['vocab'] = vocab_traduzido(cfg)
    if not gfix and not marc: reenfileirar_lixo(cfg, log, refazer=False)
    if cfg.get('vocab'):        # as formas do glossario sao certas mesmo que ainda aparecam pouco: nao contam como erro de digitacao
        cfg['vocab'] = collections.Counter(cfg['vocab'])
        for _t, v_ in cfg['glossario']:
            for w_ in RE_PT.findall(' '.join(_formas_glossario(v_, _t)).lower()): cfg['vocab'][w_] += 100
    feitos = carregar_feitos(); revs = carregar_set(REVISADOS)
    refazer = bool(cfg.get('refazer_rev')) and not gfix
    if refazer:         # revisa de novo tambem o que ja foi revisado; o que ja foi refeito nesta rodada so fica de fora ao RETOMAR
        if not cfg.get('retomar'):
            try: os.remove(REV_REFAZER)
            except OSError: pass
        revs = carregar_set(REV_REFAZER)
        log('Redo review: lines that were already reviewed are reviewed again%s.'
            % ((' (%d already redone in this round are skipped)' % len(revs)) if revs else ''))
    pular = set()
    if pular_f:
        fal_ = ler_falhas()
        pular = set(fal_) | (set() if gfix else carregar_set(REV_FALHAS))
        log('Skipping lines that failed before: %d in the selected categories (not retried).'
            % sum(1 for u_, (n_, _m) in fal_.items() if categoria_de(n_) in cfg['cats']))
    nomes = [n for n in sorted(os.listdir(pasta)) if n.lower().endswith('.txt') and not n.startswith('_')
             and categoria_de(n) in cfg['cats']]
    nomes.sort(key=lambda n: (ORDEM.index(categoria_de(n)) if categoria_de(n) in ORDEM else 99, n))
    viol = {}
    gdone = set()
    bloquear(nomes)        # o Editor nao mexe nestes arquivos enquanto a tarefa estiver rodando
    if gfix and not cfg.get('gloss_listar'):        # continua de onde parou, enquanto o glossario for o mesmo
        import hashlib
        gh = '#' + hashlib.md5((('bad' + (palavras_erradas(cfg.get('idioma'))[0].pattern if palavras_erradas(cfg.get('idioma'))[0] else '')) if badfix else repr(cfg['glossario'])).encode('utf-8')).hexdigest()
        try:
            with open(GLOSS_FEITOS, 'r', encoding='ascii', errors='ignore') as f:
                ok_h = f.readline().strip() == gh
        except OSError:
            ok_h = False
        if ok_h and cfg.get('retomar'):
            gdone = carregar_set(GLOSS_FEITOS)
            if gdone: log('Resuming the Glossary fix: %d line(s) already done are skipped.' % len(gdone))
        else:
            os.makedirs(core.DADOS, exist_ok=True)
            with open(GLOSS_FEITOS, 'w', encoding='ascii') as f: f.write(gh + '\n')
        pular |= gdone
    if badfix:
        viol = linhas_com_palavras_erradas(pasta, nomes, cfg.get('idioma'))
        log('Fix bad words: %d line(s) use a word from the "wrong words" list.' % sum(len(v) for v in viol.values()))
        if not viol:
            return dict(mudou=0, feitas=0)
    elif gfix:
        corrigir_tags_glossario(pasta, nomes, cfg['glossario'], log)
        viol, lista_v = _checar_glossario(cfg, pasta, nomes, log)
        if cfg.get('gloss_todas') and not cfg.get('gloss_listar'):
            extra = linhas_com_termos(pasta, nomes, cfg['glossario'], cfg)
            for n_, us_ in extra.items(): viol.setdefault(n_, set()).update(us_)
            log('The model will also check every line that uses a glossary term (%d lines in total).' % sum(len(v) for v in viol.values()))
        elif not lista_v:
            return dict(mudou=0, feitas=0)
    def alvo(n):
        linhas = ler_arquivo(os.path.join(pasta, n))
        po = os.path.join(core.ORIG, n)
        orig = {l[1]: l[2] for l in ler_arquivo(po) if l[0] == 'U'} if os.path.isfile(po) else {}
        if gfix:
            idx = [i for i, l in enumerate(linhas) if l[0] == 'U' and l[1] in viol.get(n, ()) and l[1] not in pular]
        elif marc:
            idx = [i for i, l in enumerate(linhas) if l[0] == 'U' and l[1] in marc_uids and l[1] not in revs and l[2] != orig.get(l[1], l[2])]
        else:
            idx = [i for i, l in enumerate(linhas) if l[0] == 'U' and l[1] in feitos and l[1] not in revs
                   and l[1] not in pular and l[2] != orig.get(l[1], l[2])]
        return linhas, orig, idx
    plano = [(n,) + alvo(n) for n in nomes]
    plano = [p for p in plano if p[3]]
    total = sum(len(p[3]) for p in plano)
    if not total:
        log('Nothing to review (only translated, not yet reviewed lines are included). Tick "Redo review" to review them again.'); return dict(mudou=0, feitas=0)
    bloquear(p_[0] for p_ in plano)
    log('Review: %s lines to review in %d file(s). Model: %s' % (format(total, ','), len(plano), cfg['modelo']))
    est = dict(feitas=0, mudou=0, t0=time.time(), lotes=0)
    _T0[0] = est['t0']
    medidor = Velocidade(); medidor.add(0)
    bat = Batimento(prog)
    L = threading.RLock()
    pa = cfg.get('prog_arquivo') or (lambda fr, nome: None)
    # unidades de trabalho = pedacos de arquivo: assim um PC ligado no meio da tarefa tambem pega trabalho,
    # mesmo que so reste um arquivo grande
    arquivos = collections.deque((k_, p_[3][j_:j_ + UNID_REV]) for k_, p_ in enumerate(plano) for j_ in range(0, len(p_[3]), UNID_REV))

    def processar(k, u, cu, npar, sub=None):
        """Revisa uma unidade (pedaco do arquivo k) usando so o servidor u. -> 'ok' | 'parado' | 'caiu'"""
        n, linhas, orig, idx0 = plano[k]
        with L:
            idx = [i for i in (idx0 if sub is None else sub) if linhas[i][1] not in (gdone if gfix else revs)]
        if not idx: return 'ok'
        caminho = os.path.join(pasta, n)
        fidx = k + 1; fpend = len(idx); fdone = 0
        novos = []; sem_resp = []; ult = [time.time()]
        lotes, atual, ch = [], [], 0
        for i in idx:
            t = orig[linhas[i][1]]
            if atual and (ch + len(t) > cu['lote_chars'] or len(atual) >= cu['lote_max']):
                lotes.append(atual); atual, ch = [], 0
            atual.append((i, linhas[i][1], t)); ch += len(t)
        if atual: lotes.append(atual)
        with L:
            pa(0.0, n)
            bat.marcar((n, fidx, len(plano), 0, fpend, est['feitas'], total, medidor.vel(), 0, est['mudou']),
                       min(1.0, est['feitas'] / total), '%s (file %d/%d) | %s of %s lines reviewed' % (n, fidx, len(plano), format(est['feitas'], ','), format(total, ',')))
        def checkpoint():
            with L:
                gravar_arquivo(caminho, linhas)
                if novos:
                    if not gfix:            # Glossary fix / Fix bad words so trocam um termo: a linha ainda precisa do Full review
                        with open(REVISADOS, 'a', encoding='ascii') as f:
                            f.write(''.join('%d\n' % x for x in novos))
                    (gdone if gfix else revs).update(novos)
                    if gfix:
                        with open(GLOSS_FEITOS, 'a', encoding='ascii') as f:
                            f.write(''.join('%d\n' % x for x in novos))
                    if refazer:
                        with open(REV_REFAZER, 'a', encoding='ascii') as f:
                            f.write(''.join('%d\n' % x for x in novos))
                    novos.clear()
                if sem_resp:
                    with open(REV_FALHAS, 'a', encoding='ascii') as f:
                        f.write(''.join('%d\n' % x for x in sem_resp))
                    sem_resp.clear()
                ult[0] = time.time()
        fila = collections.deque(lotes); trava = threading.Lock(); resq = queue.Queue()
        cur = dict(cu, revisar=True)
        def trabalhador():
            rastreado = bat.rastrear(_rev_core)
            try:
                while not parar.is_set():
                    with trava:
                        lt = fila.popleft() if fila else None
                    if not lt: break
                    ok = {i: linhas[i][2] for (i, _u, _t) in lt}
                    try:
                        novo, resp = rastreado(cur, lt, ok, parar)
                    except Parar:
                        with trava: fila.appendleft(lt)
                        break
                    except core.PonteErro as e:
                        with trava: fila.appendleft(lt)
                        resq.put(('erro', str(e))); break
                    resq.put(('ok', lt, novo, resp))
            finally:
                resq.put(('fim',))
        with ThreadPoolExecutor(max_workers=max(1, npar)) as ex:
            for _ in range(max(1, npar)): ex.submit(trabalhador)
            vivos = max(1, npar)
            try:
                while vivos:
                    try:
                        item = resq.get(timeout=1.0)
                    except queue.Empty:
                        continue
                    if item[0] == 'fim':
                        vivos -= 1; continue
                    if item[0] == 'erro':
                        with L: log('Server %s has a problem (%s).' % (u, item[1][:120]))
                        continue
                    _, lt, novo, resp = item
                    with L:
                        if resp:
                            for (i, uid, t) in lt:
                                if novo[i] != linhas[i][2]:
                                    if est['mudou'] % 25 == 0:
                                        exemplo_marcavel(log, '  e.g.: %s\n    was: %s\n    now: %s' % (t[:200], linhas[i][2][:200], novo[i][:200]), n, uid, linhas[i][2])
                                    linhas[i] = ('U', uid, novo[i]); est['mudou'] += 1
                                novos.append(uid)
                        else:
                            sem_resp.extend(uid for (_i, uid, _t) in lt)
                        fdone += len(lt); est['feitas'] += len(lt); est['lotes'] += 1
                        medidor.add(est['feitas']); vel = medidor.vel()
                        rest = (total - est['feitas']) / vel if vel > 0 else 0
                        console(n, fidx, len(plano), fdone, fpend, est['feitas'], total, vel, rest, est['mudou'], srv=u)
                        msg = ('%s (file %d/%d) | %s of %s lines reviewed | %.1f lines/s | changed %d | %s elapsed | ~%s left' %
                               (n, fidx, len(plano), format(est['feitas'], ','), format(total, ','), vel, est['mudou'], _hms(time.time() - est['t0']), _hms(rest)))
                        frac = min(1.0, est['feitas'] / total)
                        bat.marcar((n, fidx, len(plano), fdone, fpend, est['feitas'], total, vel, rest, est['mudou']), frac, msg)
                        prog(frac, msg); pa(fdone / max(1, fpend), n)
                    if time.time() - ult[0] > 15:
                        checkpoint()
            except BaseException:
                with trava: fila.clear()
                raise
        checkpoint()
        if parar.is_set(): return 'parado'
        return 'caiu' if fila else 'ok'

    erros = []
    emcurso = [0]
    def esta_ativo(u):
        if ativos_f is None: return True
        try: return u in ativos_f()
        except Exception: return True

    def preparar_um(u):
        try:
            if eh_local(u): garantir_servidor(u, log)
            ms = listar_modelos(u)
        except core.PonteErro as e:
            with L: log('Server %s ignored: %s' % (u, e))
            return None
        p = dict(ctx=cfg['ctx'], paralelo=cfg['paralelo'], lote_max=cfg['lote_max']); p.update(perf_todos.get(u, {}))
        cfg['perfis'][u] = p          # antes de conferir: o modelo escolhido para ESTE pc vem do perfil dele
        if modelo_de(cfg, u) not in ms:
            cfg['perfis'].pop(u, None)
            with L: log('Server %s ignored: model "%s" is not installed there (installed: %s). Fix it and untick/tick "Use" again.' % (u, modelo_de(cfg, u), ', '.join(ms) or 'none'))
            return None
        with L: log('Server %s enabled: model %s | context %d | parallel %d | %d lines per batch' % (u, modelo_de(cfg, u), p['ctx'], p['paralelo'], p['lote_max']))
        return p

    def grupo(u):
        cu = None; npar = 1
        try:
            bloq = False
            while not parar.is_set():
                if bloq:
                    with L:
                        if not arquivos and emcurso[0] == 0: return
                    if esta_ativo(u): time.sleep(0.5); continue
                    bloq = False
                k = None
                with L:
                    if not arquivos and emcurso[0] == 0: return
                    if arquivos and esta_ativo(u):
                        k = arquivos.popleft(); emcurso[0] += 1
                if k is None:
                    time.sleep(0.5); continue
                try:
                    if cu is None:
                        p = cfg['perfis'].get(u) or preparar_um(u)
                        if p is None:
                            with L: arquivos.appendleft(k)
                            bloq = True          # espera o usuario desmarcar/marcar de novo; nao desiste do servidor
                            continue
                        cu = dict(cfg, ctx=p['ctx'], lote_max=p['lote_max'], lote_chars=p['lote_max'] * CHARS_POR_LINHA, _pool=Pool([u]))
                        npar = p['paralelo']
                    r = processar(k[0], u, cu, npar, k[1])
                    if r == 'caiu':
                        with L:
                            arquivos.appendleft(k)
                            log('Server %s went offline; the others continue. (file %s goes back to the queue)' % (u, plano[k[0]][0]))
                        return
                    if r == 'parado': return
                finally:
                    with L: emcurso[0] -= 1
        except BaseException as e:
            erros.append(e)

    grupos = [threading.Thread(target=grupo, args=(u,), daemon=True) for u in candidatos]
    try:
        for t in grupos: t.start()
        avisou = [False]
        while any(t.is_alive() for t in grupos):
            for t in grupos: t.join(timeout=0.5)
            with L:
                sem = bool(arquivos) and emcurso[0] == 0 and not any(esta_ativo(u) for u in candidatos)
            if sem and not avisou[0]:
                avisou[0] = True; log('No server enabled: enable one to continue (or click Stop).')
            elif not sem: avisou[0] = False
    finally:
        liberar_modelos(cfg, log)
        bat.parar()
        sys.stdout.write('\n'); sys.stdout.flush()
    if erros: raise erros[0]
    if parar.is_set():
        log('Review paused. Progress was saved: %d of %d lines done, %d left. Click Review again to continue from here.'
            % (est['feitas'], total, max(0, total - est['feitas'])))
    elif arquivos:
        raise core.PonteErro('All servers went offline. Progress was saved; run again when they are back.')
    elif gfix or refazer:
        try: os.remove(GLOSS_FEITOS if gfix else REV_REFAZER)         # terminou: a proxima rodada comeca do zero
        except OSError: pass
    log('Review: %d lines checked, %d changed, in %s.' % (est['feitas'], est['mudou'], _hms(time.time() - est['t0'])))
    if badfix:
        resto = linhas_com_palavras_erradas(pasta, nomes, cfg.get('idioma'))
        log('Bad words check after the fix: %d line(s) still use a wrong word (see Edit translations > Show > "Marked for review: bad words").' % sum(len(v) for v in resto.values()))
        desmarcar_corrigidas(pasta, cfg.get('idioma'), log)
    elif gfix:
        corrigir_tags_glossario(pasta, nomes, cfg['glossario'], log)
        resto = violacoes_glossario(pasta, nomes, cfg['glossario'], log, cfg)
        log('Glossary check after the fix: %d line(s) still break the glossary%s.' % (len(resto), ' (listed in %s)' % GLOSS_ERROS if resto else ''))
    elif cfg.get('consist_auto') and not parar.is_set():
        consistencia(cfg, log)
    return est


# ---------------------------------------------------------------- ENCAIXE (encurtar para caber no tamanho original)
STATUS_ENCAIXE = os.path.join(core.DADOS, 'encaixe_status.txt')
ARQ_CURTAS = os.path.join(core.CURTO, 'curtas_0001.txt')
LISTA_REV_CURTAS = os.path.join(core.DADOS, 'revisao_curtas_lista.txt')
FILA_THINK = os.path.join(core.DADOS, 'think_fila.txt')       # linhas curtas ruins/alteradas demais: o Think pass vai direto nelas
_FL = threading.Lock()


def ler_fila_think():
    if not os.path.isfile(FILA_THINK): return None
    r = set()
    with open(FILA_THINK, 'r', encoding='utf-8') as f:
        for ln in f:
            ln = ln.strip()
            if ln.startswith('U') and ln[1:].isdigit(): r.add(int(ln[1:]))
    return r


def fila_think(add=(), remover=()):
    """Guarda no disco quais linhas curtas ficaram ruins (add) ou ja estao boas (remover)."""
    with _FL:
        atual = ler_fila_think() or set()
        novo = (atual | set(add)) - set(remover)
        if novo == atual and os.path.isfile(FILA_THINK): return
        os.makedirs(core.DADOS, exist_ok=True)
        tmp = FILA_THINK + '.tmp'
        with open(tmp, 'w', encoding='utf-8', newline='\n') as f:
            for u in sorted(novo): f.write('U%07d\n' % u)
        os.replace(tmp, FILA_THINK)


def _ruim_curta(bruta, curta):
    return _suspeita_curta(bruta, curta) or brusca(bruta, curta)
RODADAS_FRAC = (0.97, 0.93, 0.88, 0.82)      # tamanho alvo de cada linha, em fracao dos bytes do original
PISOS = (0.0, 0.0, 0.0, 0.0)        # (desligado)             # limite do corte: a linha nunca vai alem desta fracao da traducao completa em cada rodada


def montar_system_curto(cfg, modo='B'):
    nivel = {
        'A': "Shorten ONLY by replacing words or phrases with shorter equivalents (synonyms, contractions, a tighter or more compact "
             "construction, merging clauses). Do NOT delete anything. If you cannot reach MAX that way, repeat the TRANSLATION unchanged. ",
        'M': "First try replacing words or phrases with shorter equivalents (synonyms, contractions, a tighter construction). If that is not "
             "enough, ALSO remove filler words, redundant adjectives or adverbs and repeated phrases that carry no information. "
             "Never delete a fact, a name, the subject of a sentence or the person being addressed. If you still cannot reach MAX, "
             "repeat the TRANSLATION unchanged. ",
        'B': "Make the SMALLEST change that reaches the limit: shorter synonyms first, then filler words, and only if there is no other way "
             "drop the least important minor detail. NEVER drop the subject of a sentence (pronoun or noun) or the person being addressed, "
             "never turn direct speech into an impersonal sentence and never remove the main fact. ",
    }[modo]
    return (
        "You are a senior game localization editor for Star Wars: The Old Republic. You receive blocks with an "
        "ORIGINAL text in %s, its current TRANSLATION in %s and a MAX length in characters. Rewrite each TRANSLATION so it is "
        "SHORTER than MAX characters while keeping the meaning, tone, speaker voice and every important fact. "
        + nivel +
        "The result must still read like natural spoken dialogue. Never cut a sentence off and never invent content. "
        "If it already fits, repeat it.\n"
        "INPUT format, one block per number:\nNUMBER\nMAX: n\nORIGINAL: ...\nTRANSLATION: ...\n"
        "OUTPUT: for each block exactly one line: the NUMBER, then one tab character (invisible whitespace), then the SHORT TRANSLATION (never repeat the number inside the text). Nothing else.\n"
        "RULES: the two characters \\n are a literal line break marker, keep each one where it is. "
        "Keep placeholders such as <<1>> or <<2[%%d/%%d]>> and any <...> tags EXACTLY unchanged. Never add comments."
    ) % (cfg['origem'], cfg['idioma'])


CONC = dict(curtas=0, mantidas=0, melhoradas=0)     # contadores do modo conciso (mostrados na barra)


def montar_system_conf(cfg):
    return (
        "You are a senior game localization editor for Star Wars: The Old Republic. You receive blocks with the ORIGINAL text in %s, "
        "a RAW translation in %s (faithful, full length), a SHORT version of that translation and a MAX length in characters. "
        "Check whether SHORT keeps the meaning, tone, speaker voice and every fact of RAW and reads like natural %s. "
        "If it does, repeat SHORT unchanged. If it lost meaning, sounds odd, lost the subject of a sentence or the person addressed "
        "(so it reads impersonal or ambiguous), or is ungrammatical, write a better version that keeps "
        "the meaning of RAW and is NOT longer than MAX characters. Never invent content, never cut a sentence off.\n"
        "INPUT format, one block per number:\nNUMBER\nMAX: n\nORIGINAL: ...\nRAW: ...\nSHORT: ...\n"
        "OUTPUT: for each block exactly one line: the NUMBER, then one tab character (invisible whitespace), then the FINAL TRANSLATION (never repeat the number inside the text). Nothing else.\n"
        "RULES: the two characters \\n are a literal line break marker, keep each one where it is. "
        "Keep placeholders such as <<1>> or <<2[%%d/%%d]>> and any <...> tags EXACTLY unchanged. Never add comments."
    ) % (cfg['origem'], cfg['idioma'], cfg['idioma'])


def _conferir_curta(cfg, itens, parar):
    """itens: [(uid, en_esc, bruta_esc, curta_esc, max_bytes)] -> {uid: final_esc}. Mantem a curta se a resposta nao servir."""
    if not itens: return {}
    blocos = '\n'.join('%d\nMAX: %d\nORIGINAL: %s\nRAW: %s\nSHORT: %s' % (n, it[4], it[1], it[2], it[3])
                       for n, it in enumerate(itens, 1))
    try:
        r = _chat_seguro(cfg, montar_system_conf(cfg), blocos, parar)
    except core.PonteErro:
        return {}
    if not r: return {}
    res = interpretar(r, len(itens))
    out = {}
    for n, it in enumerate(itens, 1):
        nova = res.get(n)
        if nova is None: continue
        if (motivo_invalido(it[1], nova) is None and len(core.unesc(nova).encode('utf-8')) <= it[4]
                and not cortada(core.unesc(it[2]), core.unesc(nova))):
            out[it[0]] = nova
    return out


def _encurtar_lote(cfg, itens, parar, modo='B'):
    """itens: [(uid, en_esc, atual_esc, max_bytes)] -> {uid: nova_esc} so das linhas que serviram."""
    if not itens: return {}
    blocos = '\n'.join('%d\nMAX: %d\nORIGINAL: %s\nTRANSLATION: %s' % (n, max(8, int(it[3] * 0.97)), it[1], it[2])
                       for n, it in enumerate(itens, 1))
    try:
        r = _chat_seguro(cfg, montar_system_curto(cfg, modo), blocos, parar)
    except core.PonteErro:
        return {}
    if not r: return {}
    res = interpretar(r, len(itens))
    out = {}
    for n, it in enumerate(itens, 1):
        nova = res.get(n)
        if nova is None: continue
        nb = len(core.unesc(nova).encode('utf-8'))
        if (motivo_invalido(it[1], nova) is None and nb <= it[3] and nb < len(core.unesc(it[2]).encode('utf-8'))
                and not cortada(core.unesc(it[2]), core.unesc(nova))
                and not (modo in ('A', 'M') and brusca(core.unesc(it[2]), core.unesc(nova)))):
            out[it[0]] = nova
    return out


NIVEL = dict(A=0, M=0, B=0)       # quantas linhas foram resolvidas em cada degrau da escada


def _degrau_inicial(it):
    """Degrau em que a linha comeca, conforme o quanto precisa encolher: ate ~12% so trocar palavras;
    ate ~22% tambem tirar o dispensavel; acima disso nao adianta gastar chamadas nos degraus de baixo."""
    atual = max(1, len(core.unesc(it[2]).encode('utf-8')))
    falta = 1.0 - (it[3] * 0.97) / atual
    return 0 if falta <= 0.12 else (1 if falta <= 0.22 else 2)


def _encurtar_duas_vias(cfg, itens, parar):
    """Escada: 1) so trocar palavras; 2) tambem tirar o dispensavel; 3) ultimo recurso, soltar um detalhe menor.
    Cada linha entra no degrau que combina com o quanto precisa encolher e so sobe se o anterior nao resolver."""
    novos, pend = {}, list(itens)
    ini = {it[0]: _degrau_inicial(it) for it in itens}
    for k, modo in enumerate(('A', 'M', 'B')):
        if not pend or parar.is_set(): break
        este = [it for it in pend if ini[it[0]] <= k]
        if not este: continue
        r = _encurtar_lote(cfg, este, parar, modo)
        NIVEL[modo] += len(r)
        novos.update(r)
        pend = [it for it in pend if it[0] not in r]
    return novos


_PRON = ('voc\u00ea', 'voc\u00eas', 'eu', 'n\u00f3s', 'ele', 'ela', 'eles', 'elas', 'tu')


def _suspeita_curta(bruta, curta):
    """True se a versao curta parece ter perdido algo: encolheu demais, ou perdeu um pronome-sujeito da traducao bruta."""
    pb = re.findall(r'\w+', bruta.lower()); pc = re.findall(r'\w+', curta.lower())
    if not pb: return False
    if '<TAB>' in curta or cortada(bruta, curta): return True
    if len(curta.encode('utf-8')) < 0.72 * len(bruta.encode('utf-8')): return True
    if len(pc) < 0.72 * len(pb): return True
    return any(pb.count(p) > pc.count(p) for p in _PRON)


def revisar_curtas(cfg, log=print, prog=lambda f, m: None, parar=None, todas=False, so_pesadas=False):
    """Revisa SO as linhas de texto_curto (as que o Quick review encurtou) com as regras atuais: confere se a curta
    ficou natural e fiel a traducao bruta e, se nao, reescreve SEM aumentar o tamanho. Por padrao so as suspeitas."""
    parar = parar or threading.Event()
    if not cfg.get('modelo'): raise core.PonteErro('Choose a model.')
    curtas = core.ler_curtas()
    if not curtas:
        log('No short lines found (texto_curto is empty). Run Quick review first.'); return 0
    preparar_servidores(cfg, log)
    cfg = dict(cfg, revisar=False)
    cfg['glossario'] = carregar_glossario(cfg.get('idioma'))
    trad = core.ler_traducoes(cfg['pasta'], lambda *a: None)
    ingl = {}
    if os.path.isdir(core.ORIG):
        for n in sorted(os.listdir(core.ORIG)):
            if n.lower().endswith('.txt') and not n.startswith('_'):
                for l in ler_arquivo(os.path.join(core.ORIG, n)):
                    if l[0] == 'U' and l[1] in curtas: ingl[l[1]] = l[2]
    fila = ler_fila_think() if so_pesadas else None
    if so_pesadas and fila is None:
        log('Think queue not found yet: scanning the short lines once to build it.')
    itens = []
    for u, cu in curtas.items():
        b = trad.get(u)
        if b is None or u not in ingl or len(cu.encode('utf-8')) >= len(b.encode('utf-8')): continue
        if so_pesadas and fila is not None:
            sel = u in fila
        elif so_pesadas:
            sel = _ruim_curta(b, cu)
        else:
            sel = _suspeita_curta(b, cu)
        if todas or sel:
            itens.append((u, ingl[u], core.esc(b), core.esc(cu), len(cu.encode('utf-8'))))
    itens.sort(key=lambda x: x[0])
    total = len(itens)
    log('%s: %d short line(s) in total, %d %s.' %
        ('Think pass' if so_pesadas else 'Review short lines', len(curtas), total,
         'to review (all)' if todas else 'look suspicious or heavily changed (lost a subject, shrank a lot, cut ending)'))
    if so_pesadas and fila is None:
        fila_think(add=[it[0] for it in itens])
    if not total: return 0
    lm = max(1, min(cfg.get('lote_max', 25), 20))
    lotes = [itens[i:i + lm] for i in range(0, total, lm)]
    L = threading.RLock()
    est = dict(feitas=0, mudou=0, t0=time.time())
    _T0[0] = est['t0']
    bat = Batimento(prog)
    medidor = Velocidade(); medidor.add(0)
    pa = cfg.get('prog_arquivo') or (lambda fr, nome: None)

    def um(lote):
        if parar.is_set(): raise Parar()
        novos = _conferir_curta(cfg, lote, parar)
        with L:
            for it in lote:
                nv = novos.get(it[0])
                fim_ = core.unesc(nv) if nv is not None else core.unesc(it[3])
                if _ruim_curta(core.unesc(it[2]), fim_): fila_think(add=[it[0]])
                else: fila_think(remover=[it[0]])
                if nv is not None and core.unesc(nv) != core.unesc(it[3]):
                    if brusca(core.unesc(it[3]), core.unesc(nv)):
                        log('  big change: %s\n    was: %s\n    now: %s' % (it[1][:200], core.unesc(it[3])[:200], core.unesc(nv)[:200]))
                    with open(ARQ_CURTAS, 'a', encoding='utf-8', newline='\n') as f:
                        f.write('U%07d\t%s\n' % (it[0], nv))
                    with open(LISTA_REV_CURTAS, 'a', encoding='utf-8', newline='\n') as f:
                        f.write('U%07d\n  EN : %s\n  RAW: %s\n  WAS: %s\n  NOW: %s\n\n' %
                                (it[0], core.unesc(it[1]), core.unesc(it[2]), core.unesc(it[3]), core.unesc(nv)))
                    est['mudou'] += 1
            est['feitas'] += len(lote)
            medidor.add(est['feitas']); vel = medidor.vel()
            rest = (total - est['feitas']) / vel if vel > 0 else 0
            console('short lines', 1, 1, est['feitas'], total, est['feitas'], total, vel, rest, est['mudou'])
            msg = ('Review short lines | %d/%d | rewritten %d | %s elapsed | ~%s left' %
                   (est['feitas'], total, est['mudou'], _hms(time.time() - est['t0']), _hms(rest)))
            frac = min(1.0, est['feitas'] / total)
            bat.marcar(('short lines', 1, 1, est['feitas'], total, est['feitas'], total, vel, rest, est['mudou']), frac, msg)
            prog(frac, msg); pa(frac, 'short lines')

    um_r = bat.rastrear(um)
    try:
        with ThreadPoolExecutor(max_workers=n_workers(cfg)) as ex:
            futs = [ex.submit(um_r, lt) for lt in lotes]
            try:
                for fu in as_completed(futs): fu.result()
            except BaseException:
                for fu in futs: fu.cancel()
                raise
    except Parar:
        log('Stopped by user. Progress was saved; run again to continue.')
    finally:
        liberar_modelos(cfg, log)
        bat.parar()
        sys.stdout.write('\n'); sys.stdout.flush()
    log('Review short lines: %d of %d rewritten, in %s. The new versions are not longer than the old ones; '
        'run Repack to use them. Full before/after list: %s' % (est['mudou'], est['feitas'], _hms(time.time() - est['t0']), LISTA_REV_CURTAS))
    return est['mudou']


def encaixar_traducoes(cfg, log=print, prog=lambda f, m: None, parar=None):
    """Para cada tabela cuja traducao nao cabe no tamanho comprimido original, pede ao modelo versoes mais curtas
    das linhas que mais pesam. As versoes ficam em texto_curto\\ e o Repack so as usa onde a normal nao cabe."""
    parar = parar or threading.Event()
    if not cfg.get('modelo'): raise core.PonteErro('Choose a model.')
    if not os.path.isfile(core.MANIFESTO): raise core.PonteErro('Manifest not found. Run Unpack first.')
    import gzip, zstandard
    cats = [c for c in (cfg.get('cats') or ['conversas']) if c in core.CAT_NOMES] or ['conversas']
    perf_todos = dict(cfg.get('perfis') or {})
    inicial = list(cfg.get('urls') or [cfg['url']])
    bons = preparar_servidores(cfg, log)
    ignorados = set(inicial) - set(bons)
    candidatos = [u for u in dict.fromkeys(inicial + list(cfg.get('candidatos') or [])) if u not in ignorados]
    ativos_f = cfg.get('ativos')
    cfg = dict(cfg, revisar=False)
    cfg['glossario'] = carregar_glossario(cfg.get('idioma'))
    with gzip.open(core.MANIFESTO, 'rt', encoding='utf-8') as f:
        man = json.load(f)
    trad = core.ler_traducoes(cfg['pasta'], lambda *a: None)
    curtas = core.ler_curtas()
    status = {}
    if os.path.isfile(STATUS_ENCAIXE) and not cfg.get('reencaixar'):
        with open(STATUS_ENCAIXE, 'r', encoding='utf-8') as f:
            for ln in f:
                p = ln.rstrip('\r\n').split('\t')
                if len(p) == 2: status[p[0]] = p[1]
    tm = man['tors'][0]
    idioma = cfg.get('idioma_repack') or 'en-us'
    outro = idioma != 'en-us'
    bak_en = core.caminho_tor(tm['nome']) + '.backup'
    if not os.path.isfile(bak_en): raise core.PonteErro('Backup not found: %s' % bak_en)
    if outro:
        nome_x = tm['nome'].replace('en-us', idioma)
        core.garantir_backup(nome_x, log=log)
        bak = core.caminho_tor(nome_x) + '.backup'
    else:
        bak = bak_en
    with open(bak, 'rb') as fo:
        slots = {s['h']: s for s in core.ler_tabela(fo)}
    tabs = [t for t in tm['tabelas'] if t.get('cat') in cats and any(u >= 0 and u in trad for u in t['uids'])]
    mapa = core._mapa_idioma(bak_en, bak, {int(t['hash'], 16) for t in tabs}, log) if outro else None
    os.makedirs(core.CURTO, exist_ok=True); os.makedirs(core.DADOS, exist_ok=True)
    lk = threading.Lock()
    chaves = {}
    comp_local = threading.local()
    est = dict(feitas=0, ok=0, duras=0, ja=0, curtas=0, t0=time.time())
    _T0[0] = est['t0']
    medidor = Velocidade(); medidor.add(0)
    bat = Batimento(prog)
    L = threading.RLock()
    pa = cfg.get('prog_arquivo') or (lambda fr, nome: None)
    total = len(tabs)
    log('Fit to size (%s game files): %d table(s) to check. Model: %s' % (idioma, total, cfg['modelo']))

    def comp():
        if not hasattr(comp_local, 'c'):
            comp_local.c = zstandard.ZstdCompressor(level=22, write_checksum=False)
        return comp_local.c

    def chave_status(t, linhas):
        k = '%s:%d' % (t['hash'], len(linhas))
        return k if not outro else idioma + ':' + k

    def trabalhar(t, cfg, so_triagem=False):
        if parar.is_set(): raise Parar()
        ent = None
        if outro:
            ent = mapa.get(int(t['hash'], 16))
            if ent is None: return 'skip'
            s = ent['sx']
        else:
            s = slots.get(int(t['hash'], 16))
        if s is None or s['comp'] != 1: return 'skip'
        with open(bak, 'rb') as fo:
            p = core.parse_stb(core.ler_dados(fo, s))
        if p is None: return 'skip'
        cab7, metas, txts = p
        linhas = {}                      # j -> [uid, bytes do arquivo (referencia de tamanho), atual_bytes, ingles]
        for j in range(len(metas)):
            if outro:
                je = ent['idx'].get(bytes(metas[j][:8]))
                if je is None: continue
                u = t['uids'][je]; en = ent['txt_en'][je].decode('utf-8')
            else:
                u = t['uids'][j]; en = txts[j].decode('utf-8')
            if u < 0 or u not in trad: continue
            nat = trad[u]
            if (nat == en and not outro) or not nat.strip(): continue
            if collections.Counter(core.RE_MARC.findall(en)) != collections.Counter(core.RE_MARC.findall(nat)): continue
            atual = curtas.get(u, nat)
            if len(atual.encode('utf-8')) > len(nat.encode('utf-8')): atual = nat
            linhas[j] = [u, txts[j], atual.encode('utf-8'), en, len(nat.encode('utf-8'))]
        if not linhas: return 'skip'
        if status.get(chave_status(t, linhas)) in ('ok', 'dura', 'skip'): return 'ja'
        chaves[t['hash']] = chave_status(t, linhas)
        cs = s['cs']
        tam = core.comprimido_com(comp(), cab7, metas, txts, {j: v[2] for j, v in linhas.items()})
        if tam <= cs: return 'ok'
        # melhor caso: todas as linhas no tamanho-alvo mais curto (aproximado por corte). Se nem assim cabe, nao ha o que o modelo fazer.
        def _cortar(b, alvo):
            return b if len(b) <= alvo else b[:alvo].decode('utf-8', 'ignore').encode('utf-8')
        melhor = {j: (_cortar(v[2], max(int(len(v[1]) * RODADAS_FRAC[-1]), int(v[4] * PISOS[-1]))) if len(v[1]) >= 12 else v[2]) for j, v in linhas.items()}
        if core.comprimido_com(comp(), cab7, metas, txts, melhor) > cs: return 'dura'
        if so_triagem: return 'precisa'
        for rodada in range(len(RODADAS_FRAC)):
            if parar.is_set(): raise Parar()
            tam = core.comprimido_com(comp(), cab7, metas, txts, {j: v[2] for j, v in linhas.items()})
            if tam <= cs: return 'ok'
            frac = RODADAS_FRAC[rodada]
            pesos = []; vistos = set()
            for j, v in linhas.items():
                if v[0] in vistos: continue
                vistos.add(v[0])
                alvo = max(int(len(v[1]) * frac), int(v[4] * PISOS[rodada]))     # nunca corta mais que o piso da rodada
                if len(v[2]) > alvo + 3 and len(v[1]) >= 12:
                    pesos.append((len(v[2]) < v[4], -(len(v[2]) - alvo), j, alvo))   # primeiro as que ainda nao foram encurtadas
            if not pesos: return 'dura'
            pesos.sort()
            precisa = (tam - cs) / 0.40 * 1.5 + 16        # bytes brutos a tirar (estimativa)
            escolha, soma = [], 0
            for _ja, g, j, alvo in pesos:
                g = -g
                escolha.append((j, alvo)); soma += g
                if soma >= precisa and len(escolha) >= 4: break
                if len(escolha) >= 80: break
            ganhou = 0
            lm = max(1, min(cfg.get('lote_max', 25), 30))
            for i0 in range(0, len(escolha), lm):
                if parar.is_set(): raise Parar()
                parte = escolha[i0:i0 + lm]
                itens = [(linhas[j][0], core.esc(linhas[j][3]), core.esc(linhas[j][2].decode('utf-8')), alvo)
                         for j, alvo in parte]
                novos = _encurtar_duas_vias(cfg, itens, parar)
                for j, alvo in parte:
                    u = linhas[j][0]
                    if u in novos:
                        if brusca(linhas[j][2].decode('utf-8'), core.unesc(novos[u])):
                            log('  big cut: %s\n    was: %s\n    now: %s' % (linhas[j][3][:200], linhas[j][2].decode('utf-8')[:200], core.unesc(novos[u])[:200]))
                        nb_ = core.unesc(novos[u]).encode('utf-8'); ganhou += 1
                        for v_ in linhas.values():
                            if v_[0] == u: v_[2] = nb_
                        with lk:
                            with open(ARQ_CURTAS, 'a', encoding='utf-8', newline='\n') as f:
                                f.write('U%07d\t%s\n' % (u, novos[u]))
                            curtas[u] = core.unesc(novos[u]); est['curtas'] += 1
                        if u in trad and _ruim_curta(trad[u], core.unesc(novos[u])):
                            fila_think(add=[u])
            if not ganhou: return 'dura'
        tam = core.comprimido_com(comp(), cab7, metas, txts, {j: v[2] for j, v in linhas.items()})
        return 'ok' if tam <= cs else 'dura'

    # triagem previa (so medicao de tamanho, sem o modelo): separa o que ja cabe do que precisa de ajuste
    def _tri(t):
        try: return t, trabalhar(t, cfg, True)
        except Parar: raise
        except Exception as e_: return t, 'precisa'
    trabalho = []
    total_geral = len(tabs)
    try:
        log('Step 1/2: measuring all %d tables (no model needed) ...' % total_geral)
        with ThreadPoolExecutor(max_workers=4) as ex_:
            for n_, (t, r) in enumerate(ex_.map(_tri, tabs), 1):
                if r == 'precisa': trabalho.append(t)
                elif r in ('ok', 'dura'):
                    est['ok' if r == 'ok' else 'duras'] += 1
                    with open(STATUS_ENCAIXE, 'a', encoding='utf-8', newline='\n') as f_:
                        f_.write('%s\t%s\n' % (chaves.get(t['hash'], t['hash']), r))
                elif r == 'ja': est['ja'] += 1
                if n_ % 100 == 0 or n_ == total_geral:
                    prog(0.0, 'Measuring tables %d/%d ...' % (n_, total_geral))
                    sys.stdout.write('\r  measuring %d/%d   ' % (n_, total_geral)); sys.stdout.flush()
                if parar.is_set(): raise Parar()
    except Parar:
        sys.stdout.write('\n'); log('Stopped by user. Progress was saved; run again to continue.')
        bat.parar(); return est
    sys.stdout.write('\n')
    log('Step 2/2: %d of %d tables already fit or were done before; %d need the model (%d cannot fit at all).' %
        (total_geral - len(trabalho), total_geral, len(trabalho), est['duras']))
    total = len(trabalho)
    est['t0'] = time.time(); _T0[0] = est['t0']
    fila = collections.deque(trabalho)
    erros = []
    emcurso = [0]
    def esta_ativo(u):
        if ativos_f is None: return True
        try: return u in ativos_f()
        except Exception: return True

    def preparar_um(u):
        try:
            if eh_local(u): garantir_servidor(u, log)
            ms = listar_modelos(u)
        except core.PonteErro as e:
            with L: log('Server %s ignored: %s' % (u, e))
            return None
        p = dict(ctx=cfg['ctx'], paralelo=cfg['paralelo'], lote_max=cfg['lote_max']); p.update(perf_todos.get(u, {}))
        cfg['perfis'][u] = p          # antes de conferir: o modelo escolhido para ESTE pc vem do perfil dele
        if modelo_de(cfg, u) not in ms:
            cfg['perfis'].pop(u, None)
            with L: log('Server %s ignored: model "%s" is not installed there (installed: %s). Fix it and untick/tick "Use" again.' % (u, modelo_de(cfg, u), ', '.join(ms) or 'none'))
            return None
        with L: log('Server %s enabled: model %s | context %d | parallel %d | %d lines per batch' % (u, modelo_de(cfg, u), p['ctx'], p['paralelo'], p['lote_max']))
        return p

    def depois(t, r, u):
        with L:
            est['feitas'] += 1
            if r in ('ok', 'dura'):
                with open(STATUS_ENCAIXE, 'a', encoding='utf-8', newline='\n') as f_:
                    f_.write('%s\t%s\n' % (chaves.get(t['hash'], t['hash']), r))
                if r == 'ok': est['ok'] += 1
                else: est['duras'] += 1
            elif r == 'ja':
                est['ja'] += 1
            medidor.add(est['feitas']); vel = medidor.vel()
            rest = (total - est['feitas']) / vel if vel > 0 else 0
            console('tables', 1, 1, est['feitas'], total, est['feitas'], total, vel, rest, est['duras'], srv=u)
            msg = ('Fit to size | %d/%d tables | fit: %d | still too big: %d | %d short lines | %.1f tables/s | %s elapsed | ~%s left' %
                   (est['feitas'], total, est['ok'], est['duras'], est['curtas'], vel, _hms(time.time() - est['t0']), _hms(rest)))
            frac = min(1.0, est['feitas'] / max(1, total))
            bat.marcar(('tables', 1, 1, est['feitas'], total, est['feitas'], total, vel, rest, est['duras']), frac, msg)
            prog(frac, msg); pa(frac, 'table %s' % t['hash'])

    def grupo(u):
        cu = None; npar = 1
        def um_trabalhador():
            rast = bat.rastrear(trabalhar)
            while not parar.is_set():
                with L:
                    if not esta_ativo(u) or not fila: return
                    t = fila.popleft()
                try:
                    r = rast(t, cu)
                except Parar:
                    with L: fila.appendleft(t)
                    return
                except core.PonteErro as e:
                    with L:
                        fila.appendleft(t)
                        log('Server %s went offline (%s); the others continue.' % (u, str(e)[:100]))
                    return
                except Exception as e:
                    with L: log('  table %s: %s' % (t['hash'], e))
                    r = None
                depois(t, r, u)
        try:
            while not parar.is_set():
                with L:
                    if not fila and emcurso[0] == 0: return
                    livre = bool(fila) and esta_ativo(u)
                if not livre:
                    time.sleep(0.5); continue
                if cu is None:
                    p = cfg['perfis'].get(u) or preparar_um(u)
                    if p is None: return
                    cu = dict(cfg, ctx=p['ctx'], lote_max=p['lote_max'], lote_chars=p['lote_max'] * CHARS_POR_LINHA, _pool=Pool([u]))
                    npar = p['paralelo']
                with L: emcurso[0] += npar
                try:
                    with ThreadPoolExecutor(max_workers=max(1, npar)) as ex:
                        for _ in range(max(1, npar)): ex.submit(um_trabalhador)
                finally:
                    with L: emcurso[0] -= npar
                with L:
                    if cu is not None and not esta_ativo(u): continue
        except BaseException as e:
            erros.append(e)

    grupos = [threading.Thread(target=grupo, args=(u,), daemon=True) for u in candidatos]
    try:
        for t_ in grupos: t_.start()
        avisou = [False]
        while any(t_.is_alive() for t_ in grupos):
            for t_ in grupos: t_.join(timeout=0.5)
            with L:
                sem = bool(fila) and emcurso[0] == 0 and not any(esta_ativo(u) for u in candidatos)
            if sem and not avisou[0]:
                avisou[0] = True; log('No server enabled: enable one to continue (or click Stop).')
            elif not sem: avisou[0] = False
        if erros: raise erros[0]
        if parar.is_set(): raise Parar()
        if fila: raise core.PonteErro('All servers went offline. Progress was saved; run again when they are back.')
    except Parar:
        log('Stopped by user. Progress was saved; run again to continue.')
    bat.parar()
    sys.stdout.write('\n'); sys.stdout.flush()
    log('Fit to size: %d tables checked, %d fit, %d still too big, %d short lines written to %s.' %
        (total_geral, est['ok'], est['duras'], est['curtas'], core.CURTO))
    log('How the lines were shortened: swapping words only %d | also removing filler %d | dropping a minor detail %d.' %
        (NIVEL['A'], NIVEL['M'], NIVEL['B']))
    return est


def atualizar_tudo(cfg, log=print, prog=lambda f, m: None, parar=None):
    """Aplica a atualizacao do jogo (mantendo o traduzido) e traduz so os textos novos. O REPACK fica separado."""
    parar = parar or threading.Event()
    import ponte_update
    log('== 1/2  Updating to the new game version ...')
    try:
        ponte_update.aplicar(log, lambda x: prog(x * 0.3, 'Updating...'))
    except core.PonteErro as e:
        if 'No update detected' in str(e):
            log('No game update: continuing with what is pending.')
        else:
            raise
    if parar.is_set(): return
    log('== 2/2  Translating the pending (new) texts ...')
    est = rodar(cfg, log, lambda f, m: prog(0.3 + 0.7 * f, m), parar)
    if not parar.is_set():
        log('Done. To install into the game, use the button "Repack game files (translated)".')
    return est


def _hms(s):
    s = int(max(0, s))
    return '%dh%02dm' % (s // 3600, s % 3600 // 60) if s >= 3600 else '%dm%02ds' % (s // 60, s % 60)


# ------------------------------------------------------------------ teste de modelo
QUOTAS = [('conversas', 60, 25), ('missoes', 30, 25), ('codex', 20, 25), ('geral', 10, 20), ('itens', 15, 12), ('habilidades', 15, 12)]


def amostra():
    """Amostra FIXA (igual para qualquer modelo) tirada de texto_original: [(cat, arquivo, uid, texto)]"""
    out = []
    if not os.path.isdir(core.ORIG): return out
    nomes = sorted(n for n in os.listdir(core.ORIG) if n.lower().endswith('.txt') and not n.startswith('_'))
    for cat, qtd, minimo in QUOTAS:
        arqs = [n for n in nomes if categoria_de(n) == cat]
        if not arqs: continue
        arq = arqs[min(2, len(arqs) - 1)]
        linhas = [l for l in ler_arquivo(os.path.join(core.ORIG, arq)) if l[0] == 'U' and len(l[2]) >= minimo]
        if not linhas: continue
        passo = max(1, len(linhas) // qtd)
        for l in linhas[::passo][:qtd]:
            out.append((cat, arq, l[1], l[2]))
    return out


def testar_modelo(cfg, log=print, prog=lambda f, m: None, parar=None):
    parar = parar or threading.Event()
    if not cfg.get('modelo'): raise core.PonteErro('Choose a model.')
    preparar_servidores(cfg, log)
    cfg['glossario'] = carregar_glossario(cfg.get('idioma'))
    am = amostra()
    if not am: raise core.PonteErro('texto_original not found. Run "Unpack game text" first.')
    log('Testing model %s with %d texts (nothing is written to the translation files).' % (cfg['modelo'], len(am)))
    itens = [(i, u, t) for i, (c, a, u, t) in enumerate(am)]
    lotes = montar_lotes([('U', u, t) for (_, _, _, t), u in [(x, x[2]) for x in am]], list(range(len(am))), cfg['lote_chars'], cfg['lote_max'])
    cfg0 = dict(cfg, revisar=False)
    rasc, falhas, t_trad, t_rev = {}, [], 0.0, 0.0
    final = {}
    t0 = time.time()
    for n, lt in enumerate(lotes):
        if parar.is_set(): break
        a = time.time(); ok, fal = traduzir_lote(cfg0, lt, parar); t_trad += time.time() - a
        rasc.update(ok); falhas += fal
        if cfg.get('revisar'):
            a = time.time(); ok2 = revisar_lote(cfg, lt, ok, parar); t_rev += time.time() - a
        else:
            ok2 = ok
        final.update(ok2)
        prog((n + 1) / len(lotes), 'Test: batch %d/%d' % (n + 1, len(lotes)))
        log('  batch %d/%d done' % (n + 1, len(lotes)))
    tot = time.time() - t0
    os.makedirs(LOGS, exist_ok=True)
    seguro = re.sub(r'[^A-Za-z0-9._-]+', '_', cfg['modelo'])
    nome = 'teste_%s_ctx%d_%s_%s.txt' % (seguro, cfg['ctx'], 'rev' if cfg.get('revisar') else 'semrev', time.strftime('%Y%m%d_%H%M%S'))
    caminho = os.path.join(LOGS, nome)
    ctr = lambda x: x.replace('\\n', '\\n')
    with open(caminho, 'w', encoding='utf-8', newline='\n') as f:
        f.write('MODEL: %s\nCONTEXT: %d\nLANGUAGE: %s -> %s\nREVIEW: %s\nTEMPERATURE: %s\nBATCH: %d chars / %d lines\n'
                % (cfg['modelo'], cfg['ctx'], cfg['origem'], cfg['idioma'], 'yes' if cfg.get('revisar') else 'no', cfg['temp'], cfg['lote_chars'], cfg['lote_max']))
        f.write('TEXTS: %d | translated: %d | failed: %d\n' % (len(am), len(rasc), len(falhas)))
        f.write('TIME: total %.1fs | translation %.1fs | review %.1fs | %.2f lines/s\n' % (tot, t_trad, t_rev, len(rasc) / max(1e-6, t_trad + t_rev)))
        mudou = sum(1 for i in rasc if final.get(i) != rasc[i])
        f.write('REVIEW CHANGED: %d of %d lines\n' % (mudou, len(rasc)))
        f.write('=' * 70 + '\n')
        for i, (c, a, u, t) in enumerate(am):
            f.write('#%d [%s %s U%07d]\n EN: %s\n' % (i + 1, c, a, u, t))
            if i in rasc:
                f.write(' DRAFT: %s\n' % rasc[i])
                if final.get(i) != rasc[i]: f.write(' FINAL   : %s\n' % final[i])
            else:
                f.write(' *** FAILED (model did not return a valid line) ***\n')
            f.write('\n')
    log('Log saved to: %s' % caminho)
    log('Time %.0fs | %.2f lines/s | failures %d' % (tot, len(rasc) / max(1e-6, t_trad + t_rev), len(falhas)))
    return caminho


def excluir_logs():
    n = 0
    if os.path.isdir(LOGS):
        for x in os.listdir(LOGS):
            p = os.path.join(LOGS, x)
            if os.path.isfile(p) and x.startswith('teste_') and x.endswith('.txt'):
                os.remove(p); n += 1
    return n


# ------------------------------------------------------------------ otimizacao automatica
AMOSTRA_OTIM = 240  # linhas por teste, iguais em todas as combinacoes
CTXS = [4096, 6144, 8192, 12288, 16384, 24576, 32768]
LINHAS = [10, 25, 40, 60]


def ctx_necessario(linhas):
    """Tokens aprox. do lote (entrada + resposta) + prompt de regras, arredondado para um contexto padrao."""
    ch = linhas * CHARS_POR_LINHA
    t = int(ch / 3 * 2.3) + 800
    return next((c for c in CTXS if c >= t), CTXS[-1])


def gpu_total(url, modelo):
    """(True/False/None, texto): o modelo carregado esta 100% na GPU? Usa /api/ps do Ollama."""
    try:
        r = http(url, '/api/ps', timeout=10)
    except core.PonteErro:
        return None, 'no /api/ps'
    for m in r.get('models', []):
        if modelo in (m.get('name'), m.get('model')):
            size, vram = m.get('size', 0), m.get('size_vram', 0)
            if size <= 0: return None, '?'
            pct = 100.0 * vram / size
            return pct >= 99.5, '%.0f%% GPU' % pct
    return None, 'model not listed'


def medir(cfg, url, p, l, parar):
    """Roda uma amostra com p requisicoes em paralelo e l linhas por lote. -> dict(vel, falhas, gpu, gpu_txt, ctx)"""
    ctx = ctx_necessario(l)
    cu = dict(cfg, ctx=ctx, lote_max=l, lote_chars=l * CHARS_POR_LINHA, _pool=Pool([url]), perfis={}, modelo=modelo_de(cfg, url), glossario=cfg.get('glossario', []))
    am = [x[3] for x in amostra()] or []
    if not am: raise core.PonteErro('No texto_original to sample from. Run "Unpack game text".')
    # aquece (carrega o modelo com este contexto) sem contar o tempo
    _chat_seguro(cu, montar_system(cu, '1\tHello.'), '1\tHello.', parar)
    # MESMO conjunto de textos (misturado, sempre na mesma ordem) para TODA combinacao: senao a comparacao e injusta,
    # porque os textos dificeis (que forcam retentativas) caem so nos testes maiores.
    import random
    am = list(am); random.Random(7).shuffle(am)
    textos = [am[i % len(am)] for i in range(AMOSTRA_OTIM)]
    lotes, atual, ch = [], [], 0
    for k, t in enumerate(textos):
        te = core.esc(t)
        if atual and (len(atual) >= l or ch + len(te) > l * CHARS_POR_LINHA):
            lotes.append(atual); atual, ch = [], 0
        atual.append((k, k, te)); ch += len(te)
    if atual: lotes.append(atual)
    with _SL: s0 = dict(STATS.get(url, dict(calls=0, ev=0, dur=0, think=0)))
    t0 = time.time(); feitas = falhas = 0
    with ThreadPoolExecutor(max_workers=p) as ex:
        futs = [ex.submit(traduzir_lote, cu, lt, parar) for lt in lotes]
        for fu in futs:
            ok, fal = fu.result(); feitas += len(ok); falhas += len(fal)
    dt = max(1e-6, time.time() - t0)
    g, txt = gpu_total(url, modelo_de(cfg, url))
    with _SL: s1 = dict(STATS.get(url, dict(calls=0, ev=0, dur=0, think=0)))
    ev = s1['ev'] - s0['ev']; du = s1['dur'] - s0['dur']
    diag = '%d req | %.1f tok/s (per req) | %.1f tok/line | thinking %d chars' % (
        s1['calls'] - s0['calls'], ev / (du / 1e9) if du else 0, ev / max(1, feitas), s1['think'] - s0['think'])
    return dict(vel=feitas / dt, falhas=falhas, total=feitas + falhas, gpu=g, gpu_txt=txt, ctx=ctx, p=p, l=l, diag=diag)


def otimizar_servidor(cfg, url, log, parar, max_testes=9):
    """Busca (subida de encosta) a combinacao de paralelo/linhas/contexto de MAIOR velocidade com o modelo 100% na GPU."""
    tent = {}
    def avaliar(p, l):
        if (p, l) in tent: return tent[(p, l)]
        log('[%s] testing parallel %d, %d lines, context %d ...' % (url, p, l, ctx_necessario(l)))
        r = medir(cfg, url, p, l, parar)
        valido = r['falhas'] <= 0.2 * max(1, r['total']) and r['gpu'] is not False
        r['valido'] = valido
        log('[%s]   -> %.2f lines/s | %s | failures %d/%d%s' % (url, r['vel'], r['gpu_txt'], r['falhas'], r['total'],
            '' if valido else '  (discarded: ' + ('does not fit on the GPU' if r['gpu'] is False else 'too many failures') + ')'))
        log('[%s]      diag: %s' % (url, r.get('diag', '')))
        tent[(p, l)] = r
        return r
    melhor = avaliar(1, 25)
    if not melhor['valido']:
        melhor = avaliar(1, 10)
        if not melhor['valido']:
            raise core.PonteErro('%s: the model does not fit 100%% on the GPU even with the smallest batch. Use a smaller quantization.' % url)
    p, l = melhor['p'], melhor['l']
    while len(tent) < max_testes and not parar.is_set():
        vizinhos = []
        if p < 4: vizinhos.append((p + 1, l))
        i = LINHAS.index(l) if l in LINHAS else None
        if i is not None and i + 1 < len(LINHAS): vizinhos.append((p, LINHAS[i + 1]))
        vizinhos = [v for v in vizinhos if v not in tent]
        # poda: se (p,l) nao coube na GPU, nada maior em ambos cabe
        vizinhos = [v for v in vizinhos if not any((not r['valido']) and r['gpu'] is False and v[0] >= q[0] and v[1] >= q[1] for q, r in tent.items())]
        if not vizinhos: break
        melhorou = False
        for v in vizinhos:
            if len(tent) >= max_testes: break
            r = avaliar(*v)
            if r['valido'] and r['vel'] > melhor['vel'] * 1.03:
                melhor = r; p, l = r['p'], r['l']; melhorou = True; break
        if not melhorou: break
    log('[%s] BEST: parallel %d, %d lines/batch, context %d  ->  %.2f lines/s (%s)' % (url, melhor['p'], melhor['l'], melhor['ctx'], melhor['vel'], melhor['gpu_txt']))
    if melhor['p'] == 1 and any(r['p'] > 1 and r['vel'] <= melhor['vel'] * 1.03 for r in tent.values()):
        log('[%s] tip: parallel did not help. Check OLLAMA_NUM_PARALLEL on the server (it must be equal or higher).' % url)
    return dict(ctx=melhor['ctx'], paralelo=melhor['p'], lote_max=melhor['l'], vel=melhor['vel'])


def otimizar(cfg, log=print, prog=lambda f, m: None, parar=None):
    """Roda a otimizacao em todos os servidores ao mesmo tempo. -> {url: perfil}"""
    parar = parar or threading.Event()
    if not cfg.get('modelo'): raise core.PonteErro('Choose a model.')
    bons = preparar_servidores(cfg, lambda m: None)
    cfg['glossario'] = carregar_glossario(cfg.get('idioma'))
    res, erros = {}, []
    def um(u):
        try: res[u] = otimizar_servidor(cfg, u, log, parar)
        except Parar: pass
        except Exception as e: erros.append(str(e)); log('ERROR: %s' % e)
    ths = [threading.Thread(target=um, args=(u,), daemon=True) for u in bons]
    for t in ths: t.start()
    while any(t.is_alive() for t in ths):
        for t in ths: t.join(timeout=0.5)
    prog(1.0, 'Optimization finished')
    if not res and erros: raise core.PonteErro(erros[0])
    return res


def cfg_padrao():
    return dict(url='http://127.0.0.1:11434', modelo='', idioma='Brazilian Portuguese', origem='English', pasta=core.TRAD,
                cats=[c for c in ORDEM], lote_chars=3000, lote_max=25, temp=0.2, ctx=4096, paralelo=1,
                tentativas=2, timeout=600, sem_think=True, max_arquivos=0, revisar=False, conciso=False)


def backup_traducao(log=print, prog=lambda x: None):
    """Compacta texto_traduzido e o controle de progresso (dados) em backups\\translation_<data>.zip."""
    import zipfile
    arqs = []
    for pasta in (core.TRAD, core.DADOS):
        for raiz, _, nomes in os.walk(pasta):
            arqs += [os.path.join(raiz, n) for n in nomes if not n.endswith('.tmp')]
    if not any(a.startswith(core.TRAD + os.sep) for a in arqs):
        raise core.PonteErro('Nothing to back up: there are no translated files yet.')
    destino = os.path.join(core.AQUI, 'backups')
    os.makedirs(destino, exist_ok=True)
    final = os.path.join(destino, 'translation_%s.zip' % time.strftime('%Y%m%d_%H%M%S'))
    tmp = final + '.tmp'
    with zipfile.ZipFile(tmp, 'w', zipfile.ZIP_DEFLATED) as z:
        for i, a in enumerate(sorted(arqs)):
            z.write(a, os.path.relpath(a, core.AQUI))
            if i % 50 == 0: prog(i / len(arqs))
    os.replace(tmp, final)
    prog(1.0)
    log('Translation backup saved: %s (%d files)' % (final, len(arqs)))
    return final


# ------------------------------------------------------------------ tela
def carregar_config():
    try:
        with open(CONFIG, 'r', encoding='utf-8') as f: return json.load(f)
    except Exception:
        return {}


def salvar_config(d):
    try:
        with open(CONFIG, 'w', encoding='utf-8') as f: json.dump(d, f, indent=1, ensure_ascii=False)
    except OSError:
        pass


def gui():
    import tkinter as tk
    from tkinter import ttk, messagebox
    root = tk.Tk(); root.title('Translator tool with Ollama'); root.geometry('820x860'); root.minsize(720, 600)
    pad = dict(padx=12, pady=5)
    salvo = carregar_config()
    pd = cfg_padrao()
    end_local = tk.StringVar(value=salvo.get('ollama_local', '127.0.0.1:11434'))   # endereco do Ollama deste PC
    def local_url():
        return parse_urls(end_local.get())[0]
    pcs = []          # outros PCs: um dict de variaveis por PC
    ocupados = []     # botoes desligados enquanto ha trabalho
    estado = dict(rodando=False)
    pausando = {'v': False}        # True quando o Review esta sendo PAUSADO (ou a janela foi fechada): o estado fica guardado para retomar
    ativos_atual = {'v': (local_url(),)}
    nao_local = tk.BooleanVar(value=bool(salvo.get('nao_local', salvo.get('so_rede', False))))
    leitor_local = tk.BooleanVar(value=False)        # opcao 'Reader only' por PC removida (o Leitor so roda pelo Review > Reader)
    if salvo.get('jogo_raiz'):                  # pasta/.exe do jogo escolhida antes (por jogo)
        try: core.definir_raiz(salvo['jogo_raiz'])
        except Exception: pass
    SEL_JOGO = 'Select game from list'          # a ferramenta sempre inicia sem jogo ativo
    cats_sel = collections.OrderedDict(); repack_para = tk.StringVar(value=salvo.get('repack_para', 'en-us'))
    ingles_resto = tk.BooleanVar(value=bool(salvo.get('ingles_resto', False)))
    lpend = bt_par = bt_ini = bt_all = bt_rev = bt_edt = bt_bak = bt_unp = bt_res = bt_rep = bt_btr = bt_mod = None
    painel = dict(ativo=False, bts=[], idioma=None)
    modelo = tk.StringVar(value=salvo.get('modelo', ''))
    think_on = tk.BooleanVar(value=bool(salvo.get('think_on', False)))
    think_niv = tk.StringVar(value=salvo.get('think_niv', 'medium'))
    loc_m = dict(todos=[], cap=set(), known=True, pref=salvo.get('modelo', ''))      # modelos deste PC
    rev_etapas = dict(completa=tk.BooleanVar(value=bool(salvo.get('rev_completa', False))),
                      encaixe=tk.BooleanVar(value=bool(salvo.get('rev_encaixe', True))),
                      curtas=tk.BooleanVar(value=bool(salvo.get('rev_curtas', True))))
    usar_think = tk.BooleanVar(value=bool(salvo.get('usar_think', False)))
    auto_gloss = tk.BooleanVar(value=False)       # glossario automatico desligado por enquanto (AUTO_ATIVO)
    consist_auto = tk.BooleanVar(value=bool(salvo.get('consist_auto', False)))
    destino = tk.StringVar(value=rotulo_idioma(salvo.get('destino', 'Português do Brasil')))
    def _sync_idioma(*_a):
        IDIOMA_ATUAL[0] = nome_idioma(destino.get())
    destino.trace_add('write', _sync_idioma); _sync_idioma()
    ctx = tk.IntVar(value=salvo.get('ctx', pd['ctx']))
    par = tk.IntVar(value=salvo.get('paralelo', pd['paralelo']))
    lm = tk.IntVar(value=salvo.get('lote_max', pd['lote_max']))

    def num(var, padrao):
        try: return max(1, int(var.get()))
        except Exception: return padrao

    def url_de(pc):
        t = pc['addr'].get().strip()
        return parse_urls(t)[0] if t else ''

    def think_ef(on, niv):
        n = niv.get()
        return n if on.get() and n in ORCAMENTO_THINK else 'off'

    def refiltrar(m, var_modelo, cb_, on):
        """Lista de modelos de um PC: com Think ligado, so os que suportam pensar."""
        if not m['todos']: return
        vals = [x for x in m['todos'] if x in m['cap']] if (on.get() and m['known']) else list(m['todos'])
        cb_['values'] = vals
        if not vals:
            var_modelo.set('')
        elif var_modelo.get() not in vals:
            var_modelo.set(m['pref'] if m['pref'] in vals else vals[0])

    def calc_ativos():
        lista = [] if (nao_local.get() or leitor_local.get()) else [local_url()]
        for pc in pcs:
            u = url_de(pc)
            if pc['on'].get() and u and u not in lista and not pc['leitor'].get(): lista.append(u)
        return lista

    def calc_leitores():
        r_ = [] if (nao_local.get() or not leitor_local.get()) else [local_url()]
        return r_ + [url_de(pc) for pc in pcs if pc['on'].get() and pc['leitor'].get() and url_de(pc)]

    def atualizar_ativos(*a):
        # so a thread da tela le os campos; o trabalho em andamento le esta copia (a cada ~0,5 s)
        try: ativos_atual['v'] = tuple(calc_ativos())
        except Exception: pass

    base_jogo = ttk.Frame(root); base_jogo.pack(side='bottom', fill='x', **pad)   # botoes do jogo: embaixo da caixa de informacao (o modulo preenche)
    ttk.Separator(root).pack(side='bottom', fill='x', padx=12, pady=2)

    fa = ttk.Frame(root); fa.pack(fill='x', padx=12, pady=(5, 0))
    ttk.Label(fa, text='Ollama address (this PC):').pack(side='left')
    ttk.Entry(fa, textvariable=end_local, width=26).pack(side='left', padx=6)
    ttk.Label(fa, text='default 127.0.0.1:11434 - click Refresh list after changing').pack(side='left')
    f = ttk.Frame(root); f.pack(fill='x', **pad)
    ttk.Label(f, text='Model (Ollama):').grid(row=0, column=0, sticky='w', pady=3)
    cb = ttk.Combobox(f, textvariable=modelo, width=40, state='readonly'); cb.grid(row=0, column=1, padx=6, sticky='w')
    cb.bind('<<ComboboxSelected>>', lambda e: loc_m.update(pref=modelo.get()))
    bt_atual = ttk.Button(f, text='Refresh list'); bt_atual.grid(row=0, column=2, padx=3, sticky='ew')
    bt_opt = ttk.Button(f, text='Optimize speed'); bt_opt.grid(row=0, column=3, padx=3, sticky='ew')
    ttk.Label(f, text='Translate to:').grid(row=1, column=0, sticky='w', pady=3)
    ttk.Combobox(f, textvariable=destino, width=40, height=20, values=list(IDIOMAS.keys())).grid(row=1, column=1, padx=6, sticky='w')
    bt_test = ttk.Button(f, text='Test model'); bt_test.grid(row=1, column=2, padx=3, sticky='ew')
    bt_del = ttk.Button(f, text='Delete test logs'); bt_del.grid(row=1, column=3, padx=3, sticky='ew')
    for lin, (rot, var, lo, hi, inc) in enumerate((('Context (num_ctx):', ctx, 1024, 65536, 1024),
                                                  ('Parallel requests:', par, 1, 8, 1),
                                                  ('Max lines per batch:', lm, 1, 120, 1)), 2):
        ttk.Label(f, text=rot).grid(row=lin, column=0, sticky='w', pady=3)
        ttk.Spinbox(f, from_=lo, to=hi, increment=inc, textvariable=var, width=10).grid(row=lin, column=1, sticky='w', padx=6)

    def refiltrar_local():
        refiltrar(loc_m, modelo, cb, think_on)
    fth = ttk.Frame(f); fth.grid(row=2, column=2, columnspan=2, sticky='w', padx=3)
    ttk.Checkbutton(fth, text='Think', variable=think_on, command=refiltrar_local).pack(side='left')
    ttk.Combobox(fth, textvariable=think_niv, values=NIVEIS_THINK, width=8, state='readonly').pack(side='left', padx=4)

    def marcar_local():
        atualizar_ativos()
        bt_opt.state(['disabled'] if nao_local.get() or estado['rodando'] else ['!disabled'])
    ttk.Checkbutton(f, text="Don't use this PC", variable=nao_local, command=marcar_local).grid(row=6, column=0, columnspan=2, sticky='w', pady=3)


    cab = ttk.Frame(root); cab.pack(fill='x', **pad)
    ttk.Label(cab, text='Other PCs on the network').pack(side='left')
    bt_add = ttk.Button(cab, text='+', width=3); bt_add.pack(side='left', padx=8)
    lista_pcs = ttk.Frame(root); lista_pcs.pack(fill='x', padx=12)

    def titulo_pcs():
        for i, pc in enumerate(pcs, 1):
            end = pc['addr'].get().strip() or 'new PC'
            pc['bt_tit'].configure(text='%s  PC %d  -  %s' % ('▼' if pc['open'] else '▶', i, end))

    def novo_pc(d):
        pc = dict(addr=tk.StringVar(value=d.get('addr', '')), on=tk.BooleanVar(value=d.get('on', True)),
                  ctx=tk.IntVar(value=d.get('ctx', pd['ctx'])), par=tk.IntVar(value=d.get('par', 1)),
                  lm=tk.IntVar(value=d.get('lm', pd['lote_max'])), open=d.get('open', True),
                  modelo=tk.StringVar(value=d.get('modelo', '')), think_on=tk.BooleanVar(value=bool(d.get('think_on', False))),
                  think_niv=tk.StringVar(value=d.get('think_niv', 'medium')), leitor=tk.BooleanVar(value=False),
                  m=dict(todos=[], cap=set(), known=True, pref=d.get('modelo', '')))
        box = ttk.Frame(lista_pcs); box.pack(fill='x', pady=2)
        topo = ttk.Frame(box); topo.pack(fill='x')
        pc['bt_tit'] = ttk.Button(topo); pc['bt_tit'].pack(side='left', fill='x', expand=True)
        ttk.Checkbutton(topo, text='Use', variable=pc['on'], command=atualizar_ativos).pack(side='left', padx=8)
        bt_rem = ttk.Button(topo, text='Remove'); bt_rem.pack(side='left')
        corpo = ttk.Frame(box)
        ttk.Label(corpo, text='Address:').grid(row=0, column=0, sticky='w', pady=2)
        ttk.Entry(corpo, textvariable=pc['addr'], width=34).grid(row=0, column=1, columnspan=5, sticky='w', padx=6)
        for col, (rot, var, lo, hi, inc) in enumerate((('Context:', pc['ctx'], 1024, 65536, 1024),
                                                       ('Parallel:', pc['par'], 1, 8, 1),
                                                       ('Lines/batch:', pc['lm'], 1, 120, 1))):
            ttk.Label(corpo, text=rot).grid(row=1, column=col * 2, sticky='w', pady=2)
            ttk.Spinbox(corpo, from_=lo, to=hi, increment=inc, textvariable=var, width=8).grid(row=1, column=col * 2 + 1, sticky='w', padx=6)
        ttk.Label(corpo, text='Model:').grid(row=2, column=0, sticky='w', pady=2)
        pc['cb'] = ttk.Combobox(corpo, textvariable=pc['modelo'], width=38, state='readonly')
        pc['cb'].grid(row=2, column=1, columnspan=4, sticky='w', padx=6)
        pc['cb'].bind('<<ComboboxSelected>>', lambda e: pc['m'].update(pref=pc['modelo'].get()))
        ttk.Button(corpo, text='Refresh list', command=lambda: threading.Thread(
            target=atualizar_modelos, args=([url_de(pc)],), daemon=True).start() if url_de(pc) else None).grid(row=2, column=5, sticky='w')
        fth2 = ttk.Frame(corpo); fth2.grid(row=3, column=0, columnspan=6, sticky='w', pady=2)
        ttk.Checkbutton(fth2, text='Think', variable=pc['think_on'],
                        command=lambda: refiltrar(pc['m'], pc['modelo'], pc['cb'], pc['think_on'])).pack(side='left')
        ttk.Combobox(fth2, textvariable=pc['think_niv'], values=NIVEIS_THINK, width=8, state='readonly').pack(side='left', padx=4)
        bo = ttk.Button(corpo, text='Optimize this PC', command=lambda: otimizar_pc(pc))
        bo.grid(row=4, column=0, columnspan=3, sticky='w', pady=4)
        ocupados.append(bo)
        if estado['rodando']: bo.state(['disabled'])

        def mostrar():
            if pc['open']: corpo.pack(fill='x', padx=18, pady=2)
            else: corpo.pack_forget()
            titulo_pcs()

        def alternar():
            pc['open'] = not pc['open']; mostrar()

        def remover():
            pcs.remove(pc); ocupados.remove(bo); box.destroy()
            if not pcs: lista_pcs.configure(height=1)
            titulo_pcs(); atualizar_ativos()
        pc['bt_tit'].configure(command=alternar); bt_rem.configure(command=remover)
        pc['addr'].trace_add('write', lambda *a: (titulo_pcs(), atualizar_ativos()))
        pcs.append(pc); mostrar(); atualizar_ativos()

    bt_add.configure(command=lambda: novo_pc({}))

    # ---- jogo: lista de modulos + pasta/.exe do jogo; o modulo escolhido acrescenta o seu painel logo abaixo
    ttk.Separator(root).pack(fill='x', padx=12, pady=4)
    fr_jogo = ttk.Frame(root); fr_jogo.pack(fill='x', **pad)
    ttk.Label(fr_jogo, text='Game:').grid(row=0, column=0, sticky='w', pady=2)
    jogos_ = ponte_jogos.lista()
    cb_jogo = ttk.Combobox(fr_jogo, state='readonly', width=44, values=[SEL_JOGO] + [n_ for _i, n_ in jogos_])
    cb_jogo.set(SEL_JOGO); cb_jogo.grid(row=0, column=1, columnspan=3, padx=6, sticky='w')
    fr_jogo.columnconfigure(1, weight=1)
    fr_raiz = ttk.Frame(root)                     # so aparece com um jogo ativo
    lbl_rot_raiz = ttk.Label(fr_raiz, text='Game folder or .exe:'); lbl_rot_raiz.grid(row=0, column=0, sticky='w', pady=2)
    raiz_var = tk.StringVar(value=getattr(core, 'RAIZ', ''))
    ttk.Entry(fr_raiz, textvariable=raiz_var, width=52).grid(row=0, column=1, padx=6, sticky='ew')
    bt_pasta = ttk.Button(fr_raiz, text='Folder...'); bt_pasta.grid(row=0, column=2, padx=2)
    bt_exe = ttk.Button(fr_raiz, text='.exe...'); bt_exe.grid(row=0, column=3, padx=2)
    lbl_raiz = ttk.Label(fr_raiz, text=''); lbl_raiz.grid(row=1, column=1, columnspan=3, sticky='w', padx=6)
    fr_raiz.columnconfigure(1, weight=1)

    def aplicar_raiz(*_a):
        t = raiz_var.get().strip()
        try:
            r = core.definir_raiz(t) if t else core.RAIZ
            lbl_raiz.configure(text=('OK: %s' % r) if r else 'Not set yet: choose the folder.')
            if painel.get('idioma'): painel['idioma']()
            if t and r != t: raiz_var.set(r)
            return True
        except Exception as e:
            lbl_raiz.configure(text='%s' % e); return False

    def escolher_pasta():
        from tkinter import filedialog
        d = filedialog.askdirectory(initialdir=raiz_var.get() or None, parent=root, title='Game folder')
        if d: raiz_var.set(d); aplicar_raiz(); guardar()

    def escolher_exe():
        from tkinter import filedialog
        d = filedialog.askopenfilename(initialdir=raiz_var.get() or None, parent=root, title='Game .exe',
                                       filetypes=[('Game executable', '*.exe'), ('All files', '*.*')])
        if d: raiz_var.set(d); aplicar_raiz(); guardar()
    bt_pasta.configure(command=escolher_pasta); bt_exe.configure(command=escolher_exe)
    aplicar_raiz()

    def trocar_jogo(*_a):
        sel = cb_jogo.get()
        if sel == SEL_JOGO:
            if estado['rodando']:
                messagebox.showinfo('Game', 'Wait for the running task to finish first.'); cb_jogo.set(JOGO.NOME); return
            desativar_jogo(); return
        novo = next((i_ for i_, n_ in jogos_ if n_ == sel), JOGO.ID)
        if novo == JOGO.ID:
            ativar_jogo(); return
        if not messagebox.askyesno('Game', 'The tool needs to restart to switch to this game. Nothing running is lost: progress is saved.\n\nRestart now?'):
            cb_jogo.set(SEL_JOGO); return
        try: guardar()
        except Exception: pass
        ponte_jogos.definir(novo)
        os.environ['TRANSLATOR_PRESELECT'] = '1'
        root.destroy()
        os.execv(sys.executable, [sys.executable] + sys.argv)
    cb_jogo.bind('<<ComboboxSelected>>', trocar_jogo)

    painel_jogo = ttk.Frame(root); painel_jogo.pack(fill='x')       # o modulo do jogo ativo preenche (ativar_jogo)
    ocupados.extend([bt_test, bt_opt])
    ttk.Label(root, text='Total').pack(anchor='w', padx=12)
    pb = ttk.Progressbar(root, maximum=100); pb.pack(fill='x', padx=12, pady=2)
    lbl_arq = ttk.Label(root, text='Current file'); lbl_arq.pack(anchor='w', padx=12)
    pb_arq = ttk.Progressbar(root, maximum=100); pb_arq.pack(fill='x', padx=12, pady=2)
    lbl = ttk.Label(root, text=''); lbl.pack(anchor='w', **pad)
    txt = tk.Text(root, height=8, state='disabled'); txt.pack(fill='both', expand=True, **pad)
    q = queue.Queue(); parar = threading.Event()

    def log(m): q.put(('log', m))
    log.gui = True

    def servidores():
        lista = calc_ativos()
        if not lista:
            log('"Don\'t use this PC" is checked but no other PC is enabled: using this PC.')
            lista = [local_url()]
        return lista

    def atualizar_modelos(urls):
        """Lista os modelos de CADA servidor (e quais suportam pensar); cada PC mostra a sua propria lista."""
        for u in urls:
            try:
                if eh_local(u): garantir_servidor(u, log)
                ms = listar_modelos(u)
                cap, known = modelos_com_think(u, ms)
                log('%s: %d model(s)%s' % (u, len(ms), (', %d with thinking' % len(cap)) if known
                                           else ' (this Ollama does not tell which ones can think: showing all)'))
                q.put(('srv', (u, ms, cap, known)))
            except Exception as e:
                log('Server %s offline: %s' % (u, e))

    def contar():
        def t():
            try:
                r = resumo_pendentes(core.TRAD)
                q.put(('pend', (sum(x[0] for x in r.values()), sum(x[1] for x in r.values()))))
            except Exception as e:
                log('ERROR: %s' % e)
        threading.Thread(target=t, daemon=True).start()

    def guardar():
        salvar_config(dict(
            jogo_raiz=raiz_var.get().strip(), ollama_local=end_local.get().strip() or '127.0.0.1:11434', nao_local=bool(nao_local.get()), leitor_local=bool(leitor_local.get()), cats=([c_ for c_, v_ in cats_sel.items() if v_.get()] if cats_sel else salvo.get('cats', ['conversas'])), repack_para=repack_para.get(), ingles_resto=bool(ingles_resto.get()), modelo=modelo.get() or loc_m['pref'] or salvo.get('modelo', ''), destino=destino.get(),
            think_on=bool(think_on.get()), think_niv=think_niv.get(), usar_think=bool(usar_think.get()), auto_gloss=bool(auto_gloss.get()), consist_auto=bool(consist_auto.get()),
            rev_completa=bool(rev_etapas['completa'].get()), rev_encaixe=bool(rev_etapas['encaixe'].get()), rev_curtas=bool(rev_etapas['curtas'].get()),
            ctx=num(ctx, pd['ctx']), paralelo=num(par, 1), lote_max=num(lm, pd['lote_max']),
            pcs=[dict(addr=p['addr'].get().strip(), on=bool(p['on'].get()), ctx=num(p['ctx'], pd['ctx']),
                      par=num(p['par'], 1), lm=num(p['lm'], pd['lote_max']), open=p['open'],
                      modelo=p['modelo'].get() or p['m']['pref'], think_on=bool(p['think_on'].get()), think_niv=p['think_niv'].get(),
                      leitor=bool(p['leitor'].get())) for p in pcs]))

    def cfg_tela(urls=None):
        try: guardar()
        except Exception: pass
        loc = dict(ctx=num(ctx, pd['ctx']), paralelo=num(par, 1), lote_max=num(lm, pd['lote_max']),
                   modelo=modelo.get(), think=think_ef(think_on, think_niv))
        cfg = cfg_padrao()
        cfg['auto_gloss'] = bool(auto_gloss.get()); cfg['consist_auto'] = bool(consist_auto.get())
        cfg['conciso'] = False      # o texto pode crescer (repack por anexo em en-us); frances ja tem folga
        cfg['prog_arquivo'] = lambda fr, nome: q.put(('pa', (fr, nome)))
        cfg.update(url=local_url(), urls=urls or servidores(), modelo=modelo.get(), idioma=nome_idioma(destino.get()), revisar=False,
                   cats=([c_ for c_, v_ in cats_sel.items() if v_.get()] if cats_sel else []),
                   ctx=loc['ctx'], paralelo=loc['paralelo'], lote_max=loc['lote_max'], lote_chars=loc['lote_max'] * CHARS_POR_LINHA)
        perfis = {local_url(): loc}
        for p in pcs:
            u = url_de(p)
            if u and not eh_local(u):
                perfis[u] = dict(ctx=num(p['ctx'], pd['ctx']), paralelo=num(p['par'], 1), lote_max=num(p['lm'], pd['lote_max']),
                                 modelo=p['modelo'].get(), think=think_ef(p['think_on'], p['think_niv']))
        cfg['candidatos'] = list(perfis)
        cfg['leitores'] = calc_leitores()
        cfg['ativos'] = lambda: list(ativos_atual['v'])
        cfg['perfis'] = perfis
        for u_ in cfg['urls']:                      # modelo geral = o do primeiro servidor ativo (cada PC usa o seu)
            if (perfis.get(u_) or {}).get('modelo'):
                cfg['modelo'] = perfis[u_]['modelo']; break
        return cfg

    def executar(fn, edit_livre=False):
        """Roda fn() em segundo plano, com os botoes de trabalho desligados. edit_livre: traducao/Review deixam o Edit translations
        aberto (so os arquivos em uso ficam bloqueados); as outras tarefas bloqueiam tudo."""
        parar.clear(); estado['rodando'] = True
        fim_ev = estado['fim_ev'] = threading.Event()
        liberar_tudo()
        if not edit_livre:
            with _BLOQ_L: _BLOQ_TUDO[0] = True
        for b in ocupados:
            if edit_livre and painel.get('edt') is b: continue
            b.state(['disabled'])
        if bt_par: bt_par.state(['!disabled'])
        def t():
            try:
                fn(); q.put(('fim', None))
            except Parar:
                q.put(('fim', None))
            except Exception as e:
                q.put(('erro', str(e)))
            finally:
                liberar_tudo(); fim_ev.set()
        threading.Thread(target=t, daemon=True).start()

    def prog(fr, m): q.put(('p', (fr, m)))

    def passo_jogo(nome, fn):
        """Passos sobre os arquivos do jogo: nao podem ser parados nem interrompidos fechando a janela."""
        def trabalho():
            prog(0.0, nome + ' ...')
            fn(lambda x: prog(x, nome + ' ...'))
            prog(1.0, nome + ': done')
        estado['critico'] = nome
        executar(trabalho)
        if bt_par: bt_par.state(['disabled'])

    def precisa_realinhar():
        """True = a traducao ainda esta na numeracao de outra versao do jogo; oferece o conserto e segura a tarefa pedida."""
        if getattr(JOGO, 'ID', '') != 'swtor': return False
        import ponte_update
        if not ponte_update.falta_realinhar(): return False
        if estado['rodando']: return True
        if messagebox.askyesno('Translation out of place', 'The game text was unpacked again after a game update and the line codes changed, so the '
                'translations are attached to the WRONG sentences.\n\nThis fix puts every translation back in the right place (a full safety copy is made '
                'first). It does not touch the game files.\n\nFix it now?  (Translate, Review, Edit and Repack stay blocked until it is done.)'):
            passo_jogo('Re-align translation', lambda p: ponte_update.realinhar_pendente(log, p))
        return True

    def checar_versao():
        """Ao abrir o jogo na lista: confere se o jogo atualizou os textos (tudo fica travado ate terminar) e oferece aplicar a atualizacao."""
        if getattr(JOGO, 'ID', '') != 'swtor' or precisa_realinhar(): return
        import ponte_update
        res = {}
        if estado['rodando']: return
        def ver(p):
            try: res['r'] = ponte_update.verificar_jogo(p)
            except Exception as e: res['erro'] = str(e)
        log('Checking game files ...')
        passo_jogo('Checking game files', ver)
        def espera():
            if not res or estado['rodando']: root.after(150, espera); return
            if not painel['ativo']: return
            if 'erro' in res:
                log('Could not check the game version (is the game being updated right now?): %s' % res['erro'][:200]); return
            r = res['r']
            if not r: log('Game version check: no update, the game texts are the same.'); return
            quais = ('%d new or changed text(s), %d removed.' % (r['novos'], r['removidos'])) if (r['novos'] or r['removidos']) else 'The texts are the same, only the file was replaced.'
            log('THE GAME WAS UPDATED. %s Use "Check game update", then "Repack game files".' % quais)
            if estado['rodando']: return
            if messagebox.askyesno('The game was updated', 'The game text file is from a new version.\n%s\n\n'
                    'Apply the update now? Everything already translated is kept in the right place and a copy of the previous version is saved. '
                    'No model is needed and the game file is not changed.\n\n'
                    'Then: Start / Continue translates the new texts, and Repack puts the translation back into the game.' % quais):
                pausa_limpar(); atualizar_pausa()
                passo_jogo('Apply game update', lambda p: ponte_update.aplicar(log, p))
        espera()

    def backup_original():
        passo_jogo('Backup original', backup_idiomas)

    def extrair_textos():
        if not messagebox.askyesno('Unpack game text', 'This rebuilds the texto_original folder from the game backup.\n'
                'If the line codes changed, your translations are moved to the right lines (a safety copy is made first).\n\n'
                'After a game update, use "Check game update" instead.\n\nContinue?'):
            return
        passo_jogo('Unpack game text', lambda p: core.desempacotar(log=log, prog=p))

    def instalar():
        if precisa_realinhar(): return
        if painel.get('idioma'): painel['idioma']()
        # escolha das categorias a instalar (padrao: so os dialogos)
        feitos = {}
        try:
            for n in os.listdir(core.TRAD):
                if n.lower().endswith('.txt') and not n.startswith('_'):
                    feitos[categoria_de(n)] = feitos.get(categoria_de(n), 0) + 1
        except OSError:
            pass
        top = tk.Toplevel(root); top.title('Repack game files'); top.transient(root); top.grab_set()
        ttk.Label(top, text='Choose which parts to write into the game file.\n'
                            'Every translation goes in complete, with no size limit.\n'
                            'Language: %s (detected from the game folder).' % repack_para.get(), justify='left').pack(anchor='w', padx=12, pady=8)
        vars_ = {}
        for c_, nome_ in core.CAT_NOMES.items():
            v = tk.BooleanVar(value=(c_ == 'conversas'))
            vars_[c_] = v
            ttk.Checkbutton(top, text='%s  (%d translated file%s)' % (nome_, feitos.get(c_, 0), '' if feitos.get(c_, 0) == 1 else 's'),
                            variable=v).pack(anchor='w', padx=20)
        if repack_para.get() != 'en-us':
            ttk.Checkbutton(top, text='Put ENGLISH in everything that is not translated (extra; otherwise it stays in the game language)',
                            variable=ingles_resto).pack(anchor='w', padx=20, pady=4)
        ttk.Label(top, text='Close the game, the launcher and Steam first.').pack(anchor='w', padx=12, pady=8)
        fb_ = ttk.Frame(top); fb_.pack(pady=8)
        def ok_():
            cats_ = [c_ for c_, v in vars_.items() if v.get()]
            if not cats_:
                messagebox.showinfo('Repack game files', 'Select at least one part.', parent=top); return
            top.destroy()
            idi_ = repack_para.get(); guardar()
            passo_jogo('Repack game files (%s)' % idi_, lambda p: core.empacotar(log=log, prog=p, cats=cats_, idioma=idi_, ingles_resto=ingles_resto.get()))
        ttk.Button(fb_, text='Repack', command=ok_).pack(side='left', padx=6)
        ttk.Button(fb_, text='Cancel', command=top.destroy).pack(side='left', padx=6)

    def restaurar_original():
        if not messagebox.askyesno('Restore original', 'This puts the original game file back (from the .backup).\n'
                'Your translated files are not touched.\n\nClose the game, the launcher and Steam first.\n\nContinue?'):
            return
        idi_ = repack_para.get()
        passo_jogo('Restore original (%s)' % idi_, lambda p: core.restaurar(log=log, idioma=idi_))

    def backup_idiomas(p):
        """Backup do arquivo de texto de cada idioma que existir na pasta Assets (en-us, fr-fr, de-de ...)."""
        feitos_ = 0
        for n in core.TORS:
            for idi_ in ('en-us', 'fr-fr', 'de-de'):
                nome_ = n.replace('en-us', idi_)
                if os.path.isfile(core.caminho_tor(nome_)) or os.path.isfile(core.caminho_tor(nome_) + '.backup'):
                    core.garantir_backup(nome_, log=log, atualizar=True); feitos_ += 1
                else:
                    log('Not installed (skipped): %s' % nome_)
        if not feitos_: raise core.PonteErro('No game text file found.')

    def guardar_traducao():
        """Export translation (.zip): arquivo do jogo ja traduzido + fonte da traducao, para extrair na pasta do jogo."""
        from tkinter import filedialog
        if painel.get('idioma'): painel['idioma']()
        idi_ = repack_para.get()
        pasta_ = os.path.join(core.TOOL, 'exports'); os.makedirs(pasta_, exist_ok=True)
        dest = filedialog.asksaveasfilename(parent=root, title='Export translation (.zip)', initialdir=pasta_, defaultextension='.zip',
                                            initialfile='Translation_%s_%s.zip' % (idi_, time.strftime('%Y%m%d')),
                                            filetypes=[('Zip', '*.zip')])
        if not dest or precisa_realinhar(): return
        guardar()
        passo_jogo('Export translation', lambda p: core.exportar_zip(dest, idi_, ingles_resto=bool(ingles_resto.get()) and idi_ != 'en-us', log=log, prog=p))

    def modificar_zip():
        """Modify translation zip...: carrega o zip exportado para a pasta data, para continuar editando."""
        from tkinter import filedialog
        cam = filedialog.askopenfilename(parent=root, title='Modify translation zip', initialdir=os.path.join(core.TOOL, 'exports'),
                                         filetypes=[('Translation zip', '*.zip'), ('All files', '*.*')])
        if not cam: return
        if not messagebox.askyesno('Modify translation zip',
                'This unpacks the translation from the zip back into the tool, REPLACING the current texto_traduzido and progress.\n'
                'The glossary is not touched. It needs the original text already unpacked (Unpack game text).\n\n'
                'If the current translation has anything you want to keep, use "Export translation (.zip)" first.\n\nContinue?'):
            return
        def trabalho(p):
            core.importar_zip(cam, log, p)
        passo_jogo('Load translation zip', trabalho)

    def iniciar_leitor(cfg):
        """Se ha PC 'Reader only' ligado, ele le o que a tarefa vai traduzindo/revisando e marca as frases estranhas."""
        if not cfg.get('leitores'): return
        fim_ev = estado.get('fim_ev')
        threading.Thread(target=lambda: leitor_rodar(cfg, log, parar, fim_ev), daemon=True).start()

    def iniciar():
        if precisa_realinhar(): return
        cfg = cfg_tela()
        if not cfg['cats']:
            messagebox.showinfo('Start', 'Select at least one part to translate.'); return
        pausa_limpar(); estado['tarefa'] = None
        executar(lambda: rodar(cfg, log, prog, parar), edit_livre=True); iniciar_leitor(cfg); atualizar_pausa()

    def testar():
        cfg = cfg_tela()
        executar(lambda: testar_modelo(cfg, log, prog, parar))

    def lancar_review(op, pai=None, retomar=False):
        """Monta e inicia o Review com as opcoes op (da janela ou da pausa guardada). -> False se faltou algo."""
        cfg = cfg_tela()
        m = op.get('modo', 'full')
        cfg.update(pular_falhas=bool(op.get('pular_falhas')), refazer_rev=bool(op.get('refazer_rev')) and m == 'full',
                   consist=m == 'consist', think_rev=bool(op.get('think_rev')) and m not in ('list', 'consist'), gloss_fix=m == 'fix', gloss_listar=m == 'list', badfix=m == 'badfix',
                   gloss_todas=m == 'fix' and bool(op.get('gloss_todas')), retomar=retomar, marcadas=m == 'marked')
        if op.get('cats'): cfg['cats'] = list(op['cats'])
        if m == 'reader':
            cfg['reler'] = bool(op.get('reler'))
            cfg['cats'] = sorted({categoria_de(n_) for n_ in os.listdir(cfg['pasta']) if n_.lower().endswith('.txt') and not n_.startswith('_')}) or list(cfg['cats'])      # le TODOS os arquivos
        if cfg['think_rev'] and not any((p or {}).get('think', 'off') != 'off' for p in cfg['perfis'].values()):
            messagebox.showinfo('Review', 'Think is checked, but no PC has Think turned on (checkbox next to Context).', parent=pai or root); return False
        if not cfg['cats']:
            messagebox.showinfo('Review', 'Select at least one part to translate.', parent=pai or root); return False
        guardar()
        cfg['pausar'] = lambda: pausando['v']
        guardavel = m in ('full', 'fix', 'marked', 'badfix')          # consistencia e lista rapida nao precisam de pausa
        if not retomar: pausa_limpar()
        if guardavel: pausa_gravar(dict(op, cats=list(cfg['cats']), modo=m), 'running')
        pausando['v'] = False; estado['tarefa'] = 'review' if guardavel else None
        def tarefa():
            terminou = False
            try:
                revisar_arquivos(cfg, log, prog, parar); terminou = True
            finally:
                # terminou por inteiro, ou foi um Stop de verdade: apaga a pausa. Pausa, janela fechada ou erro: fica para retomar.
                if terminou and (not parar.is_set() or not pausando['v']):
                    pausa_limpar()
                    if m == 'marked' and not parar.is_set():
                        try: os.remove(MARCAS_ATIVAS)
                        except OSError: pass
        if m == 'reader':
            def leitura():
                leitor_rodar(cfg, log, parar, None, standalone=True)
            executar(leitura, edit_livre=True); atualizar_pausa(); return True
        executar(tarefa, edit_livre=guardavel)
        if m in ('full', 'fix'): iniciar_leitor(cfg)
        atualizar_pausa()
        return True

    def atualizar_pausa():
        b = painel.get('pausa')
        if not b: return
        try:
            if estado['rodando']:
                b.configure(text='Pause review')
                b.state(['!disabled'] if (estado.get('tarefa') == 'review' and not pausando['v']) else ['disabled'])
            elif pausa_ler():
                b.configure(text='Resume review'); b.state(['!disabled'])
            else:
                b.configure(text='Pause review'); b.state(['disabled'])
        except Exception:
            pass

    def pausar_():
        if estado['rodando']:
            if estado.get('tarefa') != 'review' or pausando['v']: return
            pausando['v'] = True; parar.set()
            log('Pausing the review ... it finishes the current batch and saves. Press "Resume review" to continue from this point '
                '(it stays paused even if you close the program).')
            atualizar_pausa()
        else:
            d = pausa_ler()
            if not d: atualizar_pausa(); return
            if precisa_realinhar(): return
            log('Resuming the paused review (%s).' % d.get('t', ''))
            if not lancar_review(d['op'], root, retomar=True): atualizar_pausa()

    def revisar_():
        """Janela de opcoes da revisao (mesmo sistema da janela 'Repack game files')."""
        if precisa_realinhar(): return
        top = tk.Toplevel(root); top.title('Review'); top.transient(root); top.grab_set()
        modo = tk.StringVar(value='full'); gl_todas = tk.BooleanVar(value=True); pular_f = tk.BooleanVar(value=False); refazer_v = tk.BooleanVar(value=False); reler_v = tk.BooleanVar(value=False)
        # ---- 1) o que fazer (um grupo por modo; a opcao extra de cada modo fica logo abaixo dele)
        fm = ttk.LabelFrame(top, text=' What to do '); fm.pack(fill='x', padx=12, pady=(10, 6))
        extras_ = {}
        def modo_(txt, val, sub=None):
            ttk.Radiobutton(fm, text=txt, variable=modo, value=val).pack(anchor='w', padx=10, pady=(6, 0))
            if sub:
                w_ = ttk.Checkbutton(fm, text=sub[0], variable=sub[1]); w_.pack(anchor='w', padx=36); extras_[val] = w_
        modo_('Full review - the model re-reads every translation and polishes it', 'full',
              ('Redo: also review again lines already reviewed (e.g. after changing the model)', refazer_v))
        modo_('Glossary fix - reads the whole sentence and fixes ONLY the glossary term; the rest stays', 'fix',
              ('Also check EVERY line that uses a glossary term (slower; off = only lines the check flags)', gl_todas))
        modo_('Fix bad words - reads the whole sentence and fixes ONLY the wrong word (list: Edit translations > Wrong words...)', 'badfix')
        modo_('Glossary check - only lists the lines that break the glossary (changes nothing)', 'list')
        modo_('Consistency - identical original texts get the same translation (no model, fast)', 'consist')
        modo_('Marked lines only - lines you marked (log link or Editor): restored and redone', 'marked')
        modo_('Reader only - reads ALL files and marks odd lines (typos, garbled words like "doget", lost tags, wrong meaning); changes nothing', 'reader',
              ('Read again lines the Reader already read (off = only new lines)', reler_v))
        ttk.Label(fm, text='Glossary modes use the glossary of the current "Translate to" language (list saved in dados\\glossario_erros.txt).',
                  foreground='#555').pack(anchor='w', padx=10, pady=(8, 6))
        # ---- 2) opcoes gerais
        fo = ttk.LabelFrame(top, text=' Options '); fo.pack(fill='x', padx=12, pady=6)
        w_think = ttk.Checkbutton(fo, text="Use Think in the selected mode (each PC's Think level and model, next to its Context field) - slower, reasons about each line",
                                  variable=usar_think); w_think.pack(anchor='w', padx=10, pady=(6, 0))
        w_pular = ttk.Checkbutton(fo, text='Skip lines that already failed before (saves time; leave off to retry them)', variable=pular_f)
        w_pular.pack(anchor='w', padx=10, pady=(2, 8))
        def atualizar_(*_):
            m_ = modo.get()
            for val, w in extras_.items(): w.state(['!disabled'] if m_ == val else ['disabled'])
            w_think.state(['disabled'] if m_ in ('list', 'consist') else ['!disabled'])        # Think: opcional em todos os modos que usam o modelo
            w_pular.state(['!disabled'] if m_ in ('full', 'fix') else ['disabled'])
        modo.trace_add('write', atualizar_); atualizar_()
        fb_ = ttk.Frame(top); fb_.pack(pady=10)
        def ok_():
            op = dict(modo=modo.get(), pular_falhas=bool(pular_f.get()), refazer_rev=bool(refazer_v.get()) and modo.get() == 'full',
                      think_rev=bool(usar_think.get()), gloss_todas=modo.get() == 'fix' and bool(gl_todas.get()), reler=modo.get() == 'reader' and bool(reler_v.get()))
            if lancar_review(op, top): top.destroy()
        ttk.Button(fb_, text='OK', command=ok_).pack(side='left', padx=8)
        ttk.Button(fb_, text='Cancel', command=top.destroy).pack(side='left', padx=8)

    def tudo():
        if precisa_realinhar(): return
        if not messagebox.askyesno('Check game update', 'This runs, in order:\n'
                '1) apply the game update (keeps what is translated; saves the previous version)\n'
                '2) translate only the new texts with the chosen model\n\n'
                'REPACK stays separate (button "Repack game files").\n\nContinue?'):
            return
        cfg = cfg_tela()
        pausa_limpar(); estado['tarefa'] = None
        executar(lambda: atualizar_tudo(cfg, log, prog, parar)); atualizar_pausa()

    def otimizar_urls(urls):
        cfg = cfg_tela(urls)
        def fn():
            log('Optimizing %s: measures each combination and only accepts those that stay 100%% on the GPU. May take several minutes.' % urls[0])
            q.put(('perfis', otimizar(cfg, log, prog, parar)))
        executar(fn)

    def otimizar_pc(pc):
        u = url_de(pc)
        if not u:
            messagebox.showinfo('Translate with Ollama', 'Type the address of this PC first.'); return
        otimizar_urls([u])

    def excluir():
        if messagebox.askyesno('Delete test logs', 'Delete all test logs in the logs_teste folder?'):
            log('%d log(s) deleted.' % excluir_logs())

    def parar_():
        parar.set(); log('Pausing ... (finishes the current batch and saves; run the same task again to continue from here)')

    bt_atual.configure(command=lambda: threading.Thread(target=atualizar_modelos, args=(servidores(),), daemon=True).start())
    def editar_():
        if precisa_realinhar(): return
        import ponte_editor
        ponte_editor.abrir(root, sys.modules[__name__], log)
    bt_test.configure(command=testar)
    globals()['CFG_TELA'] = cfg_tela
    bt_opt.configure(command=lambda: otimizar_urls([local_url()])); bt_del.configure(command=excluir)

    def ativar_jogo():
        """Monta o painel do jogo escolhido (modulo) abaixo do seletor e liga os botoes."""
        nonlocal cats_sel, repack_para, ingles_resto, lpend, bt_par, bt_ini, bt_all, bt_rev, bt_edt, bt_bak, bt_unp, bt_res, bt_rep, bt_btr, bt_mod
        if painel['ativo']: return
        cur = dict(salvo)
        if cats_sel: cur['cats'] = [c_ for c_, v_ in cats_sel.items() if v_.get()]
        cur['repack_para'] = repack_para.get(); cur['ingles_resto'] = bool(ingles_resto.get())
        def extras(pai):
            fe = ttk.Frame(pai); fe.pack(fill='x', **pad)
            ttk.Label(fe, text='Consistency:').pack(side='left')
            ttk.Checkbutton(fe, text='Consistency pass', variable=consist_auto).pack(side='left', padx=8)
            ttk.Label(fe, text='(while ticked, used in every translation and review: reuses the translations already chosen for the same terms, '
                               'and at the end makes identical short texts match)').pack(side='left', padx=6)
        cur['_extras'] = extras
        fr_raiz.pack(fill='x', after=fr_jogo, **pad)
        aplicar_raiz()
        pj = JOGO.montar_painel(tk, ttk, painel_jogo, base_jogo, cur, ORDEM, pad)
        cats_sel = pj['vars']['cats_sel']; repack_para = pj['vars']['repack_para']; ingles_resto = pj['vars']['ingles_resto']
        wj = pj['widgets']
        lpend, bt_ini, bt_par, bt_all, bt_rev, bt_edt, bt_bak, bt_unp, bt_res, bt_rep, bt_btr, bt_mod = (
            wj[k_] for k_ in ('lpend', 'bt_ini', 'bt_par', 'bt_all', 'bt_rev', 'bt_edt', 'bt_bak', 'bt_unp', 'bt_res', 'bt_rep', 'bt_btr', 'bt_mod'))
        painel['idioma'] = wj['atualizar_idioma']
        bt_ini.configure(command=iniciar); bt_par.configure(command=parar_)
        bt_edt.configure(command=editar_); bt_rev.configure(command=revisar_); bt_all.configure(command=tudo)
        bt_bak.configure(command=backup_original); bt_unp.configure(command=extrair_textos)
        bt_res.configure(command=restaurar_original); bt_rep.configure(command=instalar); bt_btr.configure(command=guardar_traducao); bt_mod.configure(command=modificar_zip)
        ctx_modulo = dict(passo=passo_jogo, log=log, core=core, root=root, guardar=guardar, messagebox=messagebox)
        for k_, fn_ in (pj.get('comandos') or {}).items():      # acoes proprias do modulo (ex.: Bulk text files)
            wj[k_].configure(command=(lambda f=fn_: f(ctx_modulo)))
        if pj.get('rotulo_raiz'): lbl_rot_raiz.configure(text=pj['rotulo_raiz'])
        if pj.get('sem_exe'): bt_exe.grid_remove()
        painel['bts'] = [bt_ini, bt_rev, bt_edt, bt_all, bt_bak, bt_unp, bt_res, bt_rep, bt_btr, bt_mod]
        ocupados.extend(painel['bts'])
        painel['edt'] = wj.get('bt_edt'); painel['pausa'] = wj.get('bt_pausa')
        if painel['pausa']: painel['pausa'].configure(command=pausar_)
        painel['ativo'] = True
        if pausa_ler(): log('A paused review is waiting: press "Resume review" to continue from where it stopped.')
        atualizar_pausa()
        contar()
        root.after(400, checar_versao)

    def desativar_jogo():
        nonlocal lpend, bt_par, bt_ini, bt_all, bt_rev, bt_edt, bt_bak, bt_unp, bt_res, bt_rep, bt_btr, bt_mod
        if not painel['ativo']: return
        try: guardar()
        except Exception: pass
        for b in painel['bts']:
            if b in ocupados: ocupados.remove(b)
        for fr in (painel_jogo, base_jogo):
            for w_ in fr.winfo_children(): w_.destroy()
        fr_raiz.pack_forget(); lbl_rot_raiz.configure(text="Game folder or .exe:"); bt_exe.grid()
        lpend = bt_par = bt_ini = bt_all = bt_rev = bt_edt = bt_bak = bt_unp = bt_res = bt_rep = bt_btr = bt_mod = None
        painel['bts'] = []; painel['ativo'] = False; painel['idioma'] = None; painel['pausa'] = None; painel['edt'] = None

    # PCs salvos (ou convertidos da configuracao antiga)
    salvos = salvo.get('pcs')
    if salvos is None:
        ligado = bool(salvo.get('rede') or salvo.get('so_rede'))
        texto = salvo.get('outros', '').strip()
        salvos = [dict(addr=u, on=ligado, ctx=salvo.get('ctx_o', pd['ctx']), par=salvo.get('par_o', 1),
                       lm=salvo.get('lm_o', pd['lote_max']), open=False)
                  for u in (parse_urls(texto) if texto else [])]
    for d in salvos: novo_pc(d)
    marcar_local()

    marcas_n = [0]
    def escrever(m):
        txt.configure(state='normal')
        dado = None
        if SENT[0] in m and SENT[2] in m:
            m, resto = m.split(SENT[0], 1); dado = resto.split(SENT[2], 1)[0].split(SENT[1])
        if m.startswith('\x04'):
            txt.insert('end', m[1:], ('destaque',)); txt.tag_configure('destaque', foreground='#b45f06', font=('Segoe UI', 9, 'bold'))
        elif m.startswith('\x05'):
            txt.insert('end', m[1:], ('motivo',)); txt.tag_configure('motivo', foreground='#c62828', font=('Segoe UI', 9, 'bold'))
        else:
            txt.insert('end', m)
        if dado and len(dado) == 3:
            marcas_n[0] += 1; tg = 'marca%d' % marcas_n[0]
            txt.insert('end', '\n    [mark to manual review]', (tg,))
            txt.tag_configure(tg, foreground='#0645ad', underline=True)
            txt.tag_bind(tg, '<Enter>', lambda e: txt.configure(cursor='hand2'))
            txt.tag_bind(tg, '<Leave>', lambda e: txt.configure(cursor=''))
            def marcar(e, tg=tg, dado=dado):
                try:
                    os.makedirs(core.DADOS, exist_ok=True)
                    with _MARCAS_IO:
                        with open(MARCAS, 'a', encoding='utf-8', newline='\n') as f: f.write('\t'.join(dado) + '\n')
                except OSError:
                    return
                txt.configure(state='normal')
                a_, b_ = txt.tag_ranges(tg)[:2]
                txt.delete(a_, b_); txt.insert(a_, '\n    [marked - see Edit translations > Show > "Marked for review"]', ('marcado',))
                txt.tag_configure('marcado', foreground='#2e7d32')
                txt.configure(state='disabled')
            txt.tag_bind(tg, '<Button-1>', marcar)
        txt.insert('end', '\n'); txt.see('end'); txt.configure(state='disabled')

    def poll():
        try:
            while True:
                k, x = q.get_nowait()
                if k == 'log':
                    escrever(x)
                elif k == 'p':
                    pb['value'] = x[0] * 100; lbl.configure(text=x[1])
                elif k == 'perfis':
                    for u, v in x.items():
                        if eh_local(u):
                            ctx.set(v['ctx']); par.set(v['paralelo']); lm.set(v['lote_max'])
                        for p in pcs:
                            if url_de(p) == u:
                                p['ctx'].set(v['ctx']); p['par'].set(v['paralelo']); p['lm'].set(v['lote_max'])
                    guardar()
                    if x: escrever('Values applied to the fields and saved.')
                elif k == 'pa':
                    pb_arq['value'] = x[0] * 100; lbl_arq.configure(text='Current file: %s  (%d%%)' % (x[1], int(x[0] * 100)))
                elif k == 'srv':
                    u_, ms_, cap_, known_ = x
                    if eh_local(u_):
                        loc_m.update(todos=ms_, cap=cap_, known=known_); refiltrar_local()
                    for p in pcs:
                        if url_de(p) == u_:
                            p['m'].update(todos=ms_, cap=cap_, known=known_); refiltrar(p['m'], p['modelo'], p['cb'], p['think_on'])
                elif k == 'pend':
                    if lpend: lpend.configure(text='Pending: %d lines in %d file(s) in the translation folder' % (x[1], x[0]))
                elif k in ('fim', 'erro'):
                    estado['rodando'] = False; estado['critico'] = None
                    for b in ocupados: b.state(['!disabled'])
                    if bt_par: bt_par.state(['disabled'])
                    marcar_local(); contar()
                    estado['tarefa'] = None; pausando['v'] = False; atualizar_pausa()
                    if k == 'erro': messagebox.showerror('Translate with Ollama', x)
        except queue.Empty:
            pass
        root.after(150, poll)
    poll()
    if os.environ.pop('TRANSLATOR_PRESELECT', '') == '1':       # reinicio feito para trocar de jogo: ja entra nele
        cb_jogo.set(JOGO.NOME); ativar_jogo()
    threading.Thread(target=atualizar_modelos, args=(servidores(),), daemon=True).start()
    contar()
    def fechar():
        if estado.get('critico'):
            messagebox.showinfo('Translate with Ollama', '"%s" is still running. Wait for it to finish.' % estado['critico'])
            return
        try: guardar()
        except Exception: pass
        if estado.get('tarefa') == 'review': pausando['v'] = True       # fechar a janela no meio do Review = pausa (fica para retomar)
        parar.set()
        try: urls_ = list(dict.fromkeys(calc_ativos() + [url_de(p_) for p_ in pcs if url_de(p_)]))   # le a tela AQUI (so a thread da tela pode)
        except Exception: urls_ = []
        def limpar():
            try: liberar_modelos(dict(url=local_url_str, candidatos=urls_), lambda m: None)
            except Exception: pass
            try: parar_servidores_proprios()
            except Exception: pass
        local_url_str = local_url()
        t_ = threading.Thread(target=limpar, daemon=True); t_.start()
        def terminar(n=0):
            if t_.is_alive() and n < 40:             # espera no maximo ~4 s sem travar a janela
                root.after(100, lambda: terminar(n + 1)); return
            try: root.destroy()
            except Exception: pass
            os._exit(0)                              # nao deixa thread de tarefa segurando o terminal
        terminar()
    root.protocol('WM_DELETE_WINDOW', fechar)
    root.mainloop()


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('--cli', action='store_true'); ap.add_argument('--listar', action='store_true')
    ap.add_argument('--url', default='http://127.0.0.1:11434'); ap.add_argument('--modelo', default='')
    ap.add_argument('--idioma', default='Brazilian Portuguese'); ap.add_argument('--origem', default='English'); ap.add_argument('--pasta', default=core.TRAD)
    ap.add_argument('--cats', default=','.join(ORDEM)); ap.add_argument('--lote-chars', type=int, default=3000)
    ap.add_argument('--lote-max', type=int, default=25); ap.add_argument('--temp', type=float, default=0.2)
    ap.add_argument('--ctx', type=int, default=4096); ap.add_argument('--paralelo', type=int, default=1)
    ap.add_argument('--tentativas', type=int, default=2); ap.add_argument('--max-arquivos', type=int, default=0)
    ap.add_argument('--com-think', action='store_true'); ap.add_argument('--sem-revisao', action='store_true'); ap.add_argument('--testar', action='store_true'); ap.add_argument('--revisar', action='store_true'); ap.add_argument('--encaixar', action='store_true'); ap.add_argument('--atualizar', action='store_true'); ap.add_argument('--otimizar', action='store_true')
    a = ap.parse_args()
    try:
        if a.listar:
            [print(u, '->', ', '.join(listar_modelos(u))) for u in parse_urls(a.url)]
        elif a.cli and a.otimizar:
            cfg = cfg_padrao()
            cfg.update(url=parse_urls(a.url)[0], urls=parse_urls(a.url), modelo=a.modelo, idioma=nome_idioma(a.idioma), origem=nome_idioma(a.origem), temp=a.temp, sem_think=not a.com_think, revisar=False)
            print(otimizar(cfg, print))
        elif a.cli and a.atualizar:
            cfg = cfg_padrao()
            cfg.update(url=parse_urls(a.url)[0], urls=parse_urls(a.url), modelo=a.modelo, idioma=nome_idioma(a.idioma), origem=nome_idioma(a.origem), pasta=a.pasta, cats=a.cats.split(','), lote_chars=a.lote_chars, lote_max=a.lote_max, temp=a.temp, ctx=a.ctx, paralelo=a.paralelo, max_arquivos=a.max_arquivos, sem_think=not a.com_think, revisar=False)
            atualizar_tudo(cfg, print)
        elif a.cli and a.encaixar:
            cfg = cfg_padrao()
            cfg.update(url=parse_urls(a.url)[0], urls=parse_urls(a.url), modelo=a.modelo, idioma=nome_idioma(a.idioma), origem=nome_idioma(a.origem), pasta=a.pasta, cats=[x for x in a.cats.split(',') if x != 'todos'], lote_chars=a.lote_chars, lote_max=a.lote_max, temp=a.temp, ctx=a.ctx, paralelo=a.paralelo, sem_think=not a.com_think)
            encaixar_traducoes(cfg, print)
        elif a.cli and a.revisar:
            cfg = cfg_padrao()
            cfg.update(url=parse_urls(a.url)[0], urls=parse_urls(a.url), modelo=a.modelo, idioma=nome_idioma(a.idioma), origem=nome_idioma(a.origem), pasta=a.pasta, cats=a.cats.split(','), lote_chars=a.lote_chars, lote_max=a.lote_max, temp=a.temp, ctx=a.ctx, paralelo=a.paralelo, max_arquivos=a.max_arquivos, sem_think=not a.com_think)
            revisar_arquivos(cfg, print)
        elif a.cli and a.testar:
            cfg = cfg_padrao()
            cfg.update(url=parse_urls(a.url)[0], urls=parse_urls(a.url), modelo=a.modelo, idioma=nome_idioma(a.idioma), ctx=a.ctx, revisar=not a.sem_revisao, sem_think=not a.com_think)
            testar_modelo(cfg, print)
        elif a.cli:
            cfg = cfg_padrao()
            cfg.update(url=parse_urls(a.url)[0], urls=parse_urls(a.url), modelo=a.modelo, idioma=nome_idioma(a.idioma), origem=nome_idioma(a.origem), pasta=a.pasta, cats=a.cats.split(','),
                       lote_chars=a.lote_chars, lote_max=a.lote_max, temp=a.temp, ctx=a.ctx, paralelo=a.paralelo,
                       tentativas=a.tentativas, max_arquivos=a.max_arquivos, sem_think=not a.com_think, revisar=False)
            rodar(cfg, print, lambda f, m: None)
        else:
            gui()
    except core.PonteErro as e:
        print('ERROR:', e); sys.exit(1)
