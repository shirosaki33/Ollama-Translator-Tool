"""Corrige as tags [entre colchetes] das opcoes de dialogo ja traduzidas (sem modelo) e coloca as mesmas
tags no glossario.txt para as proximas traducoes. Uso: python ponte_tags_corrigir.py [aplicar]
Sem 'aplicar' so mostra o que mudaria. Com 'aplicar' guarda UM zip com os arquivos alterados em
backups\\tags_<data>.zip antes de escrever. Feche a interface antes de aplicar."""
import os, re, sys, glob, time, zipfile, collections
AQUI = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'data', 'swtor')
ORIG = os.path.join(AQUI, 'texto_original'); TRAD = os.path.join(AQUI, 'texto_traduzido')
BACKUP = os.path.join(AQUI, 'backups', 'tags_' + time.strftime('%Y%m%d_%H%M%S') + '.zip'); _ZIP = []
GLOSSARIO = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'games', 'swtor', 'glossarios', 'Brazilian Portuguese.txt')

# tag em ingles (como aparece no original) -> tag certa em portugues. So acoes/tons do jogador (verbo).
TAGS = {
    'Flirt': 'Flertar', 'Flirt.': 'Flertar.',
    'Lie': 'Mentir', 'Lie.': 'Mentir.',
    'Attack': 'Atacar',
    'Force Persuade': 'Persuadir pela Força',
    'Refuse Quest': 'Recusar Missão',
    'Tease': 'Provocar',
    'Cheat': 'Trapacear',
    'Reject Companion': 'Rejeitar Companheiro',
    'Whisper': 'Sussurrar',
}
RE = re.compile(r'^(\s*)\[([^\]]{1,60})\]')


def linhas(p):
    with open(p, encoding='utf-8', newline='') as f:
        return f.read().splitlines(True)


def ler_orig():
    o = {}
    for p in glob.glob(os.path.join(ORIG, '*.txt')):
        for l in linhas(p):
            a = l.rstrip('\r\n').split('\t', 1)
            if len(a) == 2 and a[0].startswith('U'):
                m = RE.match(a[1])
                if m and m.group(2).strip() in TAGS: o[a[0]] = m.group(2).strip()
    return o


def corrigir_arquivo(p, orig, aplicar, cont):
    ls = linhas(p); novo = []; mudou = False
    for l in ls:
        fim = l[len(l.rstrip('\r\n')):]
        corpo = l[:len(l) - len(fim)]
        a = corpo.split('\t', 1)
        if len(a) == 2 and a[0] in orig:
            m = RE.match(a[1])
            alvo = TAGS[orig[a[0]]]
            if m and m.group(2) != alvo:
                cont[(orig[a[0]], m.group(2), alvo)] += 1
                corpo = a[0] + '\t' + m.group(1) + '[' + alvo + ']' + a[1][m.end():]
                mudou = True
            elif not m:
                cont[(orig[a[0]], '(sem tag)', alvo)] += 0
        novo.append(corpo + fim)
    if mudou and aplicar:
        if not _ZIP:
            os.makedirs(os.path.dirname(BACKUP), exist_ok=True)
            _ZIP.append(zipfile.ZipFile(BACKUP, 'w', zipfile.ZIP_DEFLATED))
        _ZIP[0].write(p, os.path.basename(p))
        tmp = p + '.tmp'
        with open(tmp, 'w', encoding='utf-8', newline='') as f: f.write(''.join(novo))
        os.replace(tmp, p)
    return mudou


def glossario(aplicar):
    atual = set()
    if os.path.isfile(GLOSSARIO):
        with open(GLOSSARIO, encoding='utf-8-sig') as f:
            atual = {l.split('=', 1)[0].strip().lower() for l in f if '=' in l and not l.startswith('#')}
    novas = ['[%s] = [%s]' % (k, v) for k, v in TAGS.items() if ('[%s]' % k).lower() not in atual]
    if novas and aplicar:
        with open(GLOSSARIO, 'a', encoding='utf-8', newline='\n') as f:
            f.write('\n# Tags de acao/tom das opcoes de dialogo: sempre verbo no infinitivo\n' + '\n'.join(novas) + '\n')
    return len(novas)


def main():
    aplicar = len(sys.argv) > 1 and sys.argv[1].lower() == 'aplicar'
    orig = ler_orig()
    cont = collections.Counter(); arqs = 0
    alvos = glob.glob(os.path.join(TRAD, '*.txt'))
    for p in sorted(alvos):
        if corrigir_arquivo(p, orig, aplicar, cont): arqs += 1
    print('%s: %d file(s), %d tag(s) %s.' % ('APPLIED' if aplicar else 'DRY RUN (nothing was changed)', arqs, sum(cont.values()),
                                              'fixed' if aplicar else 'would be fixed'))
    for (en, antes, depois), n in sorted(cont.items(), key=lambda x: -x[1]):
        if n: print('  %5d  [%s]: [%s] -> [%s]' % (n, en, antes, depois))
    print('glossario.txt: %d entr(ies) %s.' % (glossario(aplicar), 'added' if aplicar else 'would be added'))
    if _ZIP: _ZIP[0].close()
    if aplicar and arqs: print('Backup of the changed files: %s' % BACKUP)
    else: print('To apply: scripts/Fix tags.bat, option S.')


if __name__ == '__main__':
    main()
