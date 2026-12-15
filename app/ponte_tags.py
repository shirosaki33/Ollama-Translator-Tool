"""Lista as tags [entre colchetes] no comeco das linhas e como cada uma foi traduzida.
Nao altera nada. Resultado: dados\\tags_lista.txt (abra e marque a forma certa de cada tag)."""
import os, re, sys, glob, collections
AQUI = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'data', 'swtor')
ORIG = os.path.join(AQUI, 'texto_original'); TRAD = os.path.join(AQUI, 'texto_traduzido')
SAIDA = os.path.join(AQUI, 'dados', 'tags_lista.txt')
RE = re.compile(r'^\s*\[([^\]]{1,60})\]')


def ler(p):
    d = {}
    with open(p, encoding='utf-8', newline=None) as f:
        for l in f:
            a = l.rstrip('\n').split('\t')
            if len(a) >= 2 and a[0].startswith('U'): d[a[0]] = a[1]
    return d


def main():
    cont = collections.Counter(); pt = collections.defaultdict(collections.Counter); exemplo = {}
    for p in sorted(glob.glob(os.path.join(ORIG, '*.txt'))):
        q = os.path.join(TRAD, os.path.basename(p))
        if not os.path.exists(q): continue
        o, t = ler(p), ler(q)
        for u, en in o.items():
            m = RE.match(en)
            if not m: continue
            k = m.group(1).strip(); cont[k] += 1
            if u in t:
                m2 = RE.match(t[u]); pt[k][('[%s]' % m2.group(1).strip()) if m2 else '(sem tag no texto traduzido)'] += 1
            exemplo.setdefault(k, en[:110])
    os.makedirs(os.path.dirname(SAIDA), exist_ok=True)
    with open(SAIDA, 'w', encoding='utf-8', newline='\n') as f:
        f.write('# Tags [entre colchetes]: ingles | vezes | como foi traduzido (vezes) | exemplo\n'
                '# Ordenado por quantidade. Escreva ao lado a forma certa quando precisar corrigir.\n\n')
        for k, n in cont.most_common():
            f.write('[%s]  x%d\n  PT : %s\n  EX : %s\n\n' % (k, n, ' | '.join('%s x%d' % (a, b) for a, b in pt[k].most_common(5)) or '-', exemplo[k]))
    print('%d tags diferentes, %d ocorrencias. Lista: %s' % (len(cont), sum(cont.values()), SAIDA))


if __name__ == '__main__':
    main()
