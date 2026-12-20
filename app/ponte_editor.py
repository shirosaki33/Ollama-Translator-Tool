# -*- coding: utf-8 -*-
"""SWTOR Ponte - editor de traducoes: ingles | portugues lado a lado, com busca, filtros e salvar.
Janela aberta pelo botao 'Edit translations...' da interface (ponte_ollama.py)."""
import os, re, html, sqlite3, threading, collections, math, queue
import tkinter as tk
from tkinter import ttk, messagebox
import ponte_core as core

MANUAIS = os.path.join(core.DADOS, 'editados_manual.txt')       # editadas por voce (o Ollama nao mexe mais)
BANCO_IMP = os.path.join(core.DADOS, 'banco_importados.txt')    # vindas do banco translate_pt.db3 (sem revisao)
DB_CAMINHOS = [os.path.join(core.AQUI, 'baixados', 'SWToR', 'translate_pt.db3'),
               os.path.join(core.AQUI, 'translate_pt.db3')]
FILTROS = ['All lines', 'Untranslated', 'Translated', 'Has short version', 'Think queue (bad short lines)',
           'Starts with [tag]', 'Edited by me', 'From database (unreviewed)', 'Marked for review', 'Marked for review: bad words', 'Breaks the glossary']
RE_TAG = re.compile(r'^\s*\[[^\]]{1,60}\]')
TODOS = '(all files)'
TODAS = 'All parts'


def _ler_ids(caminho):
    s = set()
    if os.path.isfile(caminho):
        with open(caminho, 'r', encoding='ascii', errors='ignore') as f:
            for ln in f:
                ln = ln.strip()
                if ln.isdigit(): s.add(int(ln))
    return s


def _anexar_ids(caminho, ids):
    if not ids: return
    os.makedirs(os.path.dirname(caminho), exist_ok=True)
    with open(caminho, 'a', encoding='ascii', newline='\n') as f:
        f.write(''.join('%d\n' % u for u in sorted(ids)))


def achar_banco():
    for c in DB_CAMINHOS:
        if os.path.isfile(c): return c
    return None


class Editor:
    def __init__(self, root, ol, log=print):
        self.ol, self.log, self.root = ol, log, root
        if not os.path.isdir(core.ORIG):
            messagebox.showerror('Edit translations', 'Folder texto_original not found. Run "Unpack game text" first.'); return
        self.cache = {}                    # nome -> dict(linhas, orig, idx, existe)
        self.feitos = ol.carregar_feitos()
        self.manual = _ler_ids(MANUAIS); self.banco = _ler_ids(BANCO_IMP) - self.manual
        self.curtas = {u: core.esc(t) for u, t in core.ler_curtas().items()}
        self.fila = ol.ler_fila_think() or set()
        self.marcas = ol.ler_marcas(); self.motivos = ol.ler_motivos_marcas()
        self.db = achar_banco(); self.sug = {}
        self.itens = []; self.pag = 0; self.linhas_ui = []; self.sujo = False
        self.arqs = {}
        for n in ol.nomes_origem(): self.arqs.setdefault(ol.categoria_de(n), []).append(n)
        self.cats = [c for c in ol.ORDEM if c in self.arqs]
        self.rot = dict(conversas='Dialogues', missoes='Missions', geral='General / UI', codex='Codex', conquistas='Achievements',
                        npcs='NPCs', habilidades='Abilities', itens='Items', todos='All texts', texto='Text files')
        self.rev = {self.rot.get(c, c): c for c in self.cats}
        top = self.top = tk.Toplevel(root); top.title('Edit translations'); top.geometry('1380x780')
        top.protocol('WM_DELETE_WINDOW', self.fechar)
        top.after(2000, self._vigia)
        self.v_cat = tk.StringVar(value=TODAS); self.v_arq = tk.StringVar(value=TODOS)
        self.v_filtro = tk.StringVar(value=FILTROS[0]); self.v_busca = tk.StringVar(); self.v_lado = tk.StringVar(value='en')
        self.v_tam = tk.IntVar(value=20); self.v_db = tk.BooleanVar(value=False)
        f1 = ttk.Frame(top); f1.pack(fill='x', padx=8, pady=(8, 2))
        ttk.Label(f1, text='Part:').pack(side='left')
        cb = ttk.Combobox(f1, textvariable=self.v_cat, values=[TODAS] + [self.rot.get(c, c) for c in self.cats], width=14, state='readonly'); cb.pack(side='left', padx=4)
        cb.bind('<<ComboboxSelected>>', lambda e: self.trocou_cat())
        ttk.Label(f1, text='File:').pack(side='left', padx=(8, 0))
        self.cb_arq = ttk.Combobox(f1, textvariable=self.v_arq, width=22, state='readonly'); self.cb_arq.pack(side='left', padx=4)
        self.cb_arq.bind('<<ComboboxSelected>>', lambda e: self.recarregar())
        ttk.Label(f1, text='Show:').pack(side='left', padx=(8, 0))
        cf = ttk.Combobox(f1, textvariable=self.v_filtro, values=FILTROS, width=28, state='readonly'); cf.pack(side='left', padx=4)
        cf.bind('<<ComboboxSelected>>', lambda e: self.recarregar())
        ttk.Label(f1, text='Lines/page:').pack(side='left', padx=(8, 0))
        sp = ttk.Spinbox(f1, from_=5, to=100, increment=5, textvariable=self.v_tam, width=4, command=self.recarregar); sp.pack(side='left', padx=4)
        f2 = ttk.Frame(top); f2.pack(fill='x', padx=8, pady=2)
        ttk.Label(f2, text='Search:').pack(side='left')
        e = ttk.Entry(f2, textvariable=self.v_busca, width=40); e.pack(side='left', padx=4); e.bind('<Return>', lambda ev: self.recarregar())
        ttk.Radiobutton(f2, text='in original language', variable=self.v_lado, value='en').pack(side='left')
        ttk.Radiobutton(f2, text='in translated language', variable=self.v_lado, value='pt').pack(side='left', padx=4)
        ttk.Button(f2, text='Search', command=self.recarregar).pack(side='left', padx=4)
        ttk.Button(f2, text='Clear', command=lambda: (self.v_busca.set(''), self.recarregar())).pack(side='left')
        f3 = ttk.Frame(top); f3.pack(fill='x', padx=8, pady=2)
        ttk.Button(f3, text='< Prev', command=lambda: self.ir(-1)).pack(side='left')
        self.l_pag = ttk.Label(f3, text='', width=34, anchor='center'); self.l_pag.pack(side='left', padx=6)
        ttk.Button(f3, text='Next >', command=lambda: self.ir(1)).pack(side='left')
        ttk.Button(f3, text='Save page (Ctrl+S)', command=self.salvar).pack(side='left', padx=14)
        ttk.Button(f3, text='Edit glossary...', command=self.editar_glossario).pack(side='left', padx=4)
        ttk.Button(f3, text='Clear marked', command=self.limpar_marcadas).pack(side='left', padx=4)
        ttk.Button(f3, text='Wrong words...', command=self.editar_erradas).pack(side='left', padx=4)
        if self.db:
            ttk.Checkbutton(f3, text='Show database suggestion', variable=self.v_db, command=self.recarregar).pack(side='left', padx=4)
            ttk.Button(f3, text='Fill untranslated from database...', command=self.preencher_banco).pack(side='left', padx=4)
        cab = ttk.Frame(top); cab.pack(fill='x', padx=8)
        for t, w in (('ID', 11), ('English', 46), (self.ol.IDIOMA_ATUAL[0] + ' (editable)', 46), ('Short version (editable)', 30), ('Info', 20)):
            ttk.Label(cab, text=t, width=w, anchor='w').pack(side='left')
        corpo = ttk.Frame(top); corpo.pack(fill='both', expand=True, padx=8, pady=4)
        self.cv = tk.Canvas(corpo, highlightthickness=0); sb = ttk.Scrollbar(corpo, orient='vertical', command=self.cv.yview)
        self.cv.configure(yscrollcommand=sb.set); sb.pack(side='right', fill='y'); self.cv.pack(side='left', fill='both', expand=True)
        self.inner = ttk.Frame(self.cv); self.cv.create_window((0, 0), window=self.inner, anchor='nw')
        self.inner.bind('<Configure>', lambda ev: self.cv.configure(scrollregion=self.cv.bbox('all')))
        self.cv.bind_all('<MouseWheel>', lambda ev: self.cv.yview_scroll(int(-ev.delta / 120), 'units') if self.cv.winfo_exists() else None)
        self.l_st = ttk.Label(top, text='Special markers must stay exactly as in English: \\n  <<1>>  and tags. Edits are marked as reviewed by you.', anchor='w')
        self.l_st.pack(fill='x', padx=8, pady=(0, 6))
        top.bind('<Control-s>', lambda ev: self.salvar())
        self.trocou_cat()

    # ------------------------------------------------------------ dados
    def arquivo(self, nome):
        a = self.cache.get(nome)
        cam_ = os.path.join(core.TRAD, nome)
        try: mt_ = os.path.getmtime(cam_)
        except OSError: mt_ = 0
        if a and a.get('mt') == mt_: return a          # o arquivo mudou no disco (traducao/Review): recarrega
        ol = self.ol
        orig_l = ol.ler_arquivo(os.path.join(core.ORIG, nome))
        cam = os.path.join(core.TRAD, nome); existe = os.path.isfile(cam)
        linhas = ol.ler_arquivo(cam) if existe else list(orig_l)
        a = dict(linhas=linhas, orig={l[1]: l[2] for l in orig_l if l[0] == 'U'},
                 idx={l[1]: i for i, l in enumerate(linhas) if l[0] == 'U'}, existe=existe, mt=mt_)
        self.cache[nome] = a
        return a

    def travado(self, nome):
        """True se a traducao/Review esta usando este arquivo agora (nao pode ser editado)."""
        b, tudo = self.ol.bloqueados()
        return tudo or nome in b

    def pt_de(self, a, u):
        i = a['idx'].get(u)
        return a['linhas'][i][2] if i is not None else a['orig'][u]

    def pendente(self, a, u):
        return u not in self.feitos and self.pt_de(a, u) == a['orig'][u]

    def passa(self, nome, a, u, filtro, busca, lado):
        en, pt = a['orig'][u], self.pt_de(a, u)
        if busca and busca not in (en if lado == 'en' else pt).lower(): return False
        if filtro == FILTROS[1]: return self.pendente(a, u)
        if filtro == FILTROS[2]: return not self.pendente(a, u)
        if filtro == FILTROS[3]: return u in self.curtas
        if filtro == FILTROS[4]: return u in self.fila
        if filtro == FILTROS[5]: return bool(RE_TAG.match(en))
        if filtro == FILTROS[6]: return u in self.manual
        if filtro == FILTROS[7]: return u in self.banco
        if filtro == FILTROS[8]: return (nome, u) in self.marcas
        if filtro == FILTROS[10]: return pt != en and bool(self.ol.violacoes_linha(self._regras_g, en, pt))
        if filtro == FILTROS[9]: return pt != en and bool(self.ol.palavra_errada(en, pt, self.ol.IDIOMA_ATUAL[0]))
        return True

    def trocou_cat(self):
        c = self.rev.get(self.v_cat.get(), self.v_cat.get())
        self.cb_arq['values'] = [TODOS] + ([] if c == TODAS else self.arqs.get(c, [])); self.v_arq.set(TODOS)
        self.recarregar()

    def recarregar(self, manter=False):
        if not self.confirmar(): return
        self.top.config(cursor='watch'); self.top.update_idletasks()
        c, sel = self.rev.get(self.v_cat.get(), self.v_cat.get()), self.v_arq.get()
        nomes = (sum((self.arqs[k] for k in self.cats), []) if c == TODAS else self.arqs.get(c, [])) if sel == TODOS else [sel]
        filtro, busca, lado = self.v_filtro.get(), self.v_busca.get().strip().lower(), self.v_lado.get()
        self.marcas = self.ol.ler_marcas(); self.motivos = self.ol.ler_motivos_marcas()
        self._regras_g = self.ol.regras_glossario(self.ol.carregar_glossario(self.ol.IDIOMA_ATUAL[0]))
        itens = []
        for n in nomes:
            a = self.arquivo(n)
            for l in a['linhas']:
                if l[0] == 'U' and l[1] in a['orig'] and self.passa(n, a, l[1], filtro, busca, lado): itens.append((n, l[1]))
        self.itens = itens
        if not manter: self.pag = 0
        self.mostrar()
        self.top.config(cursor='')

    def n_pag(self):
        return max(1, math.ceil(len(self.itens) / max(1, self.v_tam.get())))

    def ir(self, d):
        if not self.confirmar(): return
        self.pag = min(max(0, self.pag + d), self.n_pag() - 1); self.mostrar()

    def confirmar(self):
        if not self.sujo: return True
        r = messagebox.askyesnocancel('Edit translations', 'This page has unsaved changes. Save them?', parent=self.top)
        if r is None: return False
        if r: self.salvar()
        self.sujo = False
        return True

    def fechar(self):
        if not self.confirmar(): return
        try: self.cv.unbind_all('<MouseWheel>')
        except Exception: pass
        self.top.destroy()

    # ------------------------------------------------------------ tela
    def _vigia(self):
        """A cada 2 s: se um arquivo da pagina foi bloqueado/liberado pela traducao/Review, redesenha (sem perder o que voce digitou)."""
        try:
            if not self.top.winfo_exists(): return
            mudou = any(self.travado(r['n']) != bool(r.get('trav')) for r in self.linhas_ui)
            try: mt_m = os.path.getmtime(self.ol.MARCAS)
            except OSError: mt_m = 0
            if mt_m != getattr(self, '_mt_marcas', mt_m) and self.v_filtro.get() == FILTROS[8] and not self.sujo:
                self._mt_marcas = mt_m; self.recarregar(manter=True); self.top.after(2000, self._vigia); return       # o Leitor marcou linhas novas: atualiza
            self._mt_marcas = mt_m
            if mudou:
                if self.sujo: self.l_st.config(text='Some files changed state (locked/unlocked) - save or discard your edits to refresh.')
                else: self.mostrar()
            self.top.after(2000, self._vigia)
        except tk.TclError:
            pass

    def mostrar(self):
        self.feitos = self.ol.carregar_feitos()
        for w in self.inner.winfo_children(): w.destroy()
        self.linhas_ui = []; self.sujo = False
        tam = max(1, self.v_tam.get()); ini = self.pag * tam
        pag = self.itens[ini:ini + tam]
        self.l_pag.config(text='Page %d / %d  (%d lines)' % (self.pag + 1, self.n_pag(), len(self.itens)))
        sug = self.buscar_sug(pag) if (self.db and self.v_db.get()) else {}
        for n, u in pag:
            a = self.arquivo(n); en, pt = a['orig'][u], self.pt_de(a, u)
            fr = ttk.Frame(self.inner); fr.pack(fill='x', pady=2)
            h = lambda t: min(10, max(2, math.ceil(len(t) / 44) + 0))
            ttk.Label(fr, text='U%07d' % u, width=11, anchor='nw').pack(side='left', anchor='n')
            te = tk.Text(fr, width=46, height=h(en), wrap='word', bg='#f0f0f0', font=('Segoe UI', 10)); te.insert('1.0', en); te.config(state='disabled'); te.pack(side='left', padx=2)
            trav = self.travado(n)
            tp = tk.Text(fr, width=46, height=max(h(en), h(pt)), wrap='word', font=('Segoe UI', 10), undo=True); tp.insert('1.0', pt)
            self.destacar(tp, en, pt, (n, u))
            self.destacar_termos(te, en, pt)
            if self.pendente(a, u): tp.config(bg='#fdecec')
            if (n, u) in self.marcas and not trav: tp.config(bg='#fff0d9')       # linha marcada: fundo laranja claro
            if trav: tp.config(bg='#e4e4e4', state='disabled')
            tp.pack(side='left', padx=2)
            col = ttk.Frame(fr); col.pack(side='left', padx=2, anchor='n')
            ts = None
            if u in self.curtas:
                ts = tk.Text(col, width=30, height=max(2, h(self.curtas[u])), wrap='word', font=('Segoe UI', 10), undo=True); ts.insert('1.0', self.curtas[u]); ts.pack()
                if trav: ts.config(bg='#e4e4e4', state='disabled')
            else:
                ttk.Label(col, text='-', width=30).pack()
            inf = []
            ben = len(core.unesc(en).encode('utf-8')); bpt = len(core.unesc(pt).encode('utf-8'))
            inf.append('EN %d B | PT %d B (%+d%%)' % (ben, bpt, round(100 * (bpt - ben) / max(1, ben))))
            if u in self.curtas: inf.append('short %d B' % len(core.unesc(self.curtas[u]).encode('utf-8')))
            if trav: inf.append('LOCKED (in use by the translation/review)')
            if self.pendente(a, u): inf.append('UNTRANSLATED')
            if (n, u) in self.marcas: inf.append('MARKED for review')
            if u in self.manual: inf.append('edited by you')
            if u in self.banco: inf.append('from database')
            if u in self.fila: inf.append('think queue')
            li = ttk.Label(fr, text='\n'.join(inf), width=24, anchor='nw', justify='left'); li.pack(side='left', anchor='n', padx=4)
            rec = dict(n=n, u=u, en=en, pt=pt, tp=tp, ts=ts, curta=self.curtas.get(u), trav=trav)
            if u in sug:
                bs = ttk.Button(fr, text='DB', width=4, command=lambda r=rec, t=sug[u]: self.usar_sug(r, t)); bs.pack(side='left', anchor='n')
                self.dica(bs, sug[u])
            bt = ttk.Button(fr, text='Think', width=6, command=lambda r=rec: self.refazer_think(r)); bt.pack(side='left', anchor='n', padx=(0, 2))
            self.dica(bt, 'Translate this line again with Think. The result goes into the box on the left;\nnothing is saved until you press Save page.')
            bt2 = ttk.Button(fr, text='Redo', width=6, command=lambda r=rec: self.refazer_think(r, False)); bt2.pack(side='left', anchor='n', padx=(0, 2))
            self.dica(bt2, 'Translate this line again WITHOUT Think (faster). The result goes into the box on the left;\nnothing is saved until you press Save page.')
            rec['bt'] = bt; rec['bt2'] = bt2
            if (n, u) in self.marcas:
                if self.motivos.get((n, u)):
                    ttk.Label(fr, text=self.motivos[(n, u)], wraplength=240, justify='left', foreground='#c62828', font=('Segoe UI', 9, 'bold')).pack(side='left', anchor='n', padx=4)
                bu = ttk.Button(fr, text='Unmark', width=7, command=lambda r=rec: self.desmarcar(r)); bu.pack(side='left', anchor='n', padx=(0, 2))
                ant = self.marcas[(n, u)]
                bv = ttk.Button(fr, text='Was', width=5, command=lambda r=rec, t=ant: self.usar_sug(r, t)); bv.pack(side='left', anchor='n')
                self.dica(bv, 'Put the text from before the review back in the box:\n' + ant)
                if trav: bu.state(['disabled']); bv.state(['disabled'])
            else:
                bm = ttk.Button(fr, text='Mark', width=5, command=lambda r=rec: self.marcar(r)); bm.pack(side='left', anchor='n')
                self.dica(bm, 'Mark this line for the "Marked lines only" review (redone with Think)')
            if trav:
                bt.state(['disabled']); bt2.state(['disabled'])
            tp.bind('<<Modified>>', lambda ev, r=rec: self.mod(r)); 
            if ts is not None: ts.bind('<<Modified>>', lambda ev, r=rec: self.mod(r, True))
            tp.edit_modified(False)
            if ts is not None: ts.edit_modified(False)
            self.linhas_ui.append(rec)
        self.cv.yview_moveto(0)
        self.l_st.config(text='%d line(s) shown.' % len(pag) if pag else 'Nothing to show with this filter/search.')

    def destacar(self, tp, en, pt, chave):
        """Pinta de vermelho, na caixa da traducao, o trecho com erro: palavras da lista de erradas e a primeira citacao do motivo do Reader."""
        try:
            tp.tag_configure('erro', background='#ff9e9e', foreground='#7a0000', font=('Segoe UI', 10, 'bold'))
            tr = []
            rx, _sug = self.ol.palavras_erradas(self.ol.IDIOMA_ATUAL[0])
            if rx and pt != en:
                ja = {m.group(0).lower() for m in rx.finditer(en)}
                tr += [(m.start(), m.end()) for m in rx.finditer(pt) if m.group(0).lower() not in ja]
            mot = self.motivos.get(chave) if chave in self.marcas else None
            q = re.search(r'"([^"]{2,80})"', mot or '')
            if q:
                tr += [(m.start(), m.end()) for m in re.finditer(re.escape(q.group(1)), pt, flags=re.I)]
            for a_, b_ in tr:
                tp.tag_add('erro', '1.0+%dc' % a_, '1.0+%dc' % b_)
        except Exception:
            pass

    def destacar_termos(self, te, en, pt):
        """No texto original, pinta de amarelo os termos do glossario que a traducao nao usa (ex.: Marauder sem Devastador)."""
        try:
            te.tag_configure('termo', background='#ffe066', foreground='#5a4200', font=('Segoe UI', 10, 'bold'))
            if pt == en: return
            for t, v in self.ol.violacoes_linha(self._regras_g, en, pt):
                for m in re.finditer(r'(?<!\w)' + re.escape(t) + r'(?!\w)', en):
                    te.tag_add('termo', '1.0+%dc' % m.start(), '1.0+%dc' % m.end())
        except Exception:
            pass

    def dica(self, w, t):
        def mostra(ev):
            tp = tk.Toplevel(w); tp.wm_overrideredirect(True); tp.geometry('+%d+%d' % (ev.x_root + 10, ev.y_root + 10))
            tk.Label(tp, text=t, justify='left', wraplength=420, background='#ffffe0', relief='solid', borderwidth=1).pack()
            w._tip = tp
        def some(ev):
            t_ = getattr(w, '_tip', None)
            if t_: t_.destroy(); w._tip = None
        w.bind('<Enter>', mostra); w.bind('<Leave>', some)

    def mod(self, rec, curta=False):
        w = rec['ts'] if curta else rec['tp']
        if w.edit_modified():
            self.sujo = True; w.config(bg='#fff4cc'); w.edit_modified(False)

    def refazer_think(self, rec, think=True):
        """Joga so esta frase para o modelo (com ou sem Think) e poe o resultado na caixa; quem salva e o usuario.
        Varias linhas podem ser refeitas ao mesmo tempo (cada botao so trava enquanto a sua propria frase roda)."""
        if not getattr(self.ol, 'CFG_TELA', None):
            messagebox.showinfo('Edit translations', 'The main window is not ready.', parent=self.top); return
        try:
            cfg = self.ol.CFG_TELA()
        except Exception as e:
            messagebox.showerror('Edit translations', 'Could not read the settings: %s' % e, parent=self.top); return
        rot = 'Think' if think else 'Redo'
        bts = [rec['bt'], rec['bt2']]
        for b_ in bts: b_.config(state='disabled')
        rec['bt' if think else 'bt2'].config(text='...')
        self.l_st.config(text='U%07d: translating again (%s) ... the model may take a minute' % (rec['u'], 'with Think' if think else 'without Think'))
        res = {}
        def trab():
            try: res['ok'] = self.ol.retraduzir_think(cfg, rec['en'], think=think)
            except Exception as e: res['erro'] = str(e)
        threading.Thread(target=trab, daemon=True).start()
        def espera():
            if not res:
                try: self.top.after(400, espera)
                except tk.TclError: pass
                return
            try:
                rec['bt'].config(text='Think', state='normal'); rec['bt2'].config(text='Redo', state='normal')
                if 'ok' in res:
                    rec['tp'].delete('1.0', 'end'); rec['tp'].insert('1.0', res['ok'])
                    self.l_st.config(text='U%07d: new translation (%s) is in the box. Press Save page to keep it.' % (rec['u'], rot))
                else:
                    self.l_st.config(text='U%07d: %s failed (%s).' % (rec['u'], rot, res['erro'][:120]))
            except tk.TclError:
                pass
        espera()

    def marcar(self, rec):
        m = self.ol.ler_marcas(); m[(rec['n'], rec['u'])] = rec['pt']
        self.ol.gravar_marcas(m); self.marcas = m
        self.l_st.config(text='U%07d marked. Use Review > "Marked lines only" to redo the marked lines with Think.' % rec['u'])

    def desmarcar(self, rec):
        m = self.ol.ler_marcas(); m.pop((rec['n'], rec['u']), None)
        self.ol.gravar_marcas(m); self.marcas = m
        self.l_st.config(text='U%07d unmarked.' % rec['u'])

    def limpar_marcadas(self):
        """Tira TODAS as marcas (a lista de 'Marked for review'); o texto das linhas nao muda."""
        m = self.ol.ler_marcas()
        if not m:
            self.l_st.config(text='No marked lines.'); return
        if not messagebox.askyesno('Clear marked', 'Remove the mark from all %d marked line(s)?\nThe translations stay as they are.' % len(m), parent=self.top):
            return
        self.ol.gravar_marcas({}); self.marcas = {}
        self.l_st.config(text='%d mark(s) removed.' % len(m))
        self.recarregar(manter=True)

    def usar_sug(self, rec, t):
        rec['tp'].delete('1.0', 'end'); rec['tp'].insert('1.0', t)

    # ------------------------------------------------------------ banco
    def buscar_sug(self, pag):
        falta = [self.arquivo(n)['orig'][u] for n, u in pag]
        pend = [t for t in falta if t not in self.sug]
        if pend:
            try:
                con = sqlite3.connect('file:%s?mode=ro' % self.db.replace('\\', '/'), uri=True); cur = con.cursor()
                for i in range(0, len(pend), 30):
                    blk = pend[i:i + 30]
                    for en, pt in cur.execute('SELECT text_en, text_pt_m FROM Translated WHERE text_en IN (%s)' % ','.join('?' * len(blk)), blk):
                        self.sug.setdefault(en, html.unescape(pt))
                con.close()
            except Exception as e:
                self.log('Database error: %s' % e)
            for t in pend: self.sug.setdefault(t, None)
        return {u: self.sug[self.arquivo(n)['orig'][u]] for n, u in pag if self.sug.get(self.arquivo(n)['orig'][u])}

    def preencher_banco(self):
        if not self.confirmar(): return
        c = self.rev.get(self.v_cat.get(), self.v_cat.get()); ol = self.ol
        self.l_st.config(text='Scanning the database ...'); self.top.config(cursor='watch'); self.top.update_idletasks()
        def trab():
            try:
                precisa = collections.defaultdict(list)             # ingles -> [(arquivo, uid)]
                for n in (sum((self.arqs[k] for k in self.cats), []) if c == TODAS else self.arqs.get(c, [])):
                    a = self.arquivo(n)
                    for u in a['orig']:
                        if self.pendente(a, u) and a['orig'][u].strip(): precisa[a['orig'][u]].append((n, u))
                achou = {}
                con = sqlite3.connect('file:%s?mode=ro' % self.db.replace('\\', '/'), uri=True)
                for en, pt in con.execute('SELECT text_en, text_pt_m FROM Translated'):
                    if en in precisa and en not in achou and pt and pt.strip(): achou[en] = html.unescape(pt)
                con.close()
                bons, ruins = [], 0
                for en, pt in achou.items():
                    if ol.motivo_invalido(en, pt) is None: bons.append((en, pt))
                    else: ruins += 1
                nlin = sum(len(precisa[en]) for en, _ in bons)
                fila_.put(('ok', (c, precisa, bons, nlin, ruins)))
            except Exception as e:
                fila_.put(('erro', str(e)))
        fila_ = queue.Queue()
        threading.Thread(target=trab, daemon=True).start()

        def espera():                                   # a janela so e tocada pela thread principal
            try:
                k, x = fila_.get_nowait()
            except queue.Empty:
                self.top.after(150, espera); return
            if k == 'ok': self.confirmar_preencher(*x)
            else:
                self.top.config(cursor=''); messagebox.showerror('Database', x, parent=self.top)
        self.top.after(150, espera)

    def confirmar_preencher(self, c, precisa, bons, nlin, ruins):
        self.top.config(cursor='')
        pend = sum(len(v) for v in precisa.values())
        if not bons:
            messagebox.showinfo('Database', 'No untranslated line of this part has a usable translation in the database.', parent=self.top); self.recarregar(True); return
        if not messagebox.askyesno('Fill untranslated from database',
                'Part: %s\nUntranslated lines: %d\nWith a usable translation in the database: %d (%d skipped: markers do not match)\n\n'
                'These lines go in WITHOUT review, as "from database". The database has a lot of machine translation and many\n'
                'lines in European Portuguese (you can find them with Show > From database and fix them).\n'
                'Nothing already translated is touched. Continue?' % (c, pend, nlin, ruins), parent=self.top):
            self.recarregar(True); return
        ol = self.ol; por_arq = collections.defaultdict(list); novos = set()
        for en, pt in bons:
            for n, u in precisa[en]:
                por_arq[n].append((u, pt)); novos.add(u)
        for n, lst in por_arq.items():
            a = self.arquivo(n)
            if not a['existe']:
                ol.garantir_copia(n, core.TRAD); a['existe'] = True
            for u, pt in lst:
                i = a['idx'][u]; a['linhas'][i] = ('U', u, pt)
            ol.gravar_arquivo(os.path.join(core.TRAD, n), a['linhas'])
        _anexar_ids(ol.FEITOS, novos); _anexar_ids(BANCO_IMP, novos)
        self.feitos |= novos; self.banco |= novos
        self.log('Filled %d line(s) from the database (%s). They are marked "from database".' % (len(novos), c))
        messagebox.showinfo('Database', '%d lines filled.' % len(novos), parent=self.top)
        self.recarregar(True)

    # ------------------------------------------------------------ salvar
    def salvar(self):
        ol = self.ol; erros = []; por_arq = collections.defaultdict(list); novos = set(); curtas_novas = {}
        for r in self.linhas_ui:
            if self.travado(r['n']):        # a traducao/Review pegou este arquivo: nada daqui e gravado nele
                if not r.get('trav') and (r['tp'].get('1.0', 'end').rstrip('\n').replace('\n', '\\n') != r['pt']
                                          or (r['ts'] is not None and r['ts'].get('1.0', 'end').rstrip('\n').replace('\n', '\\n') != r['curta'])):
                    erros.append('U%07d: file is now in use by the translation/review (wait for it to finish or pause it)' % r['u'])
                continue
            nv = r['tp'].get('1.0', 'end').rstrip('\n').replace('\r', '').replace('\n', '\\n')
            if nv != r['pt']:
                mot = ol.motivo_invalido(r['en'], nv)
                if mot and not mot.startswith('unexpected length'):
                    erros.append('U%07d: %s' % (r['u'], mot)); r['tp'].config(bg='#ffd6d6'); continue
                por_arq[r['n']].append((r['u'], nv)); novos.add(r['u'])
            if r['ts'] is not None:
                sv = r['ts'].get('1.0', 'end').rstrip('\n').replace('\r', '').replace('\n', '\\n')
                if sv != r['curta']:
                    mot = ol.motivo_invalido(r['en'], sv)
                    if mot and not mot.startswith('unexpected length'):
                        erros.append('U%07d (short): %s' % (r['u'], mot)); r['ts'].config(bg='#ffd6d6'); continue
                    curtas_novas[r['u']] = sv
        if not por_arq and not curtas_novas and not erros:
            self.l_st.config(text='Nothing to save.'); self.sujo = False; return
        for n, lst in por_arq.items():
            a = self.arquivo(n)
            if not a['existe']:
                ol.garantir_copia(n, core.TRAD); a['existe'] = True
            for u, nv in lst:
                a['linhas'][a['idx'][u]] = ('U', u, nv)
            ol.gravar_arquivo(os.path.join(core.TRAD, n), a['linhas'])
        if curtas_novas:
            with open(ol.ARQ_CURTAS, 'a', encoding='utf-8', newline='\n') as f:
                for u, sv in curtas_novas.items(): f.write('U%07d\t%s\n' % (u, sv))
            self.curtas.update(curtas_novas)
            ol.fila_think(remover=list(curtas_novas))
            self.fila -= set(curtas_novas)
        novos_all = novos | set(curtas_novas)
        if novos:       # o que voce salvou aqui nao precisa mais ser revisado: sai da lista de marcadas
            m_ = ol.ler_marcas(); ant_ = len(m_)
            for n_, lst_ in por_arq.items():
                for u_, _nv in lst_: m_.pop((n_, u_), None)
            if len(m_) != ant_: ol.gravar_marcas(m_); self.marcas = m_
        _anexar_ids(ol.FEITOS, novos_all); _anexar_ids(ol.REVISADOS, novos_all); _anexar_ids(MANUAIS, novos_all)
        self.feitos |= novos_all; self.manual |= novos_all; self.banco -= novos_all
        self.sujo = False
        if novos and novos_all:
            ol.fila_think(remover=list(novos)) if novos & self.fila else None
            self.fila -= novos
        msg = 'Saved %d line(s)%s.' % (len(novos), (' and %d short version(s)' % len(curtas_novas)) if curtas_novas else '')
        if erros:
            messagebox.showwarning('Edit translations', msg + '\n\nNot saved (fix the red cells):\n' + '\n'.join(erros[:15]), parent=self.top)
            self.sujo = True
        self.mostrar() if not erros else self.l_st.config(text=msg + ' %d with errors.' % len(erros))
        if not erros: self.l_st.config(text=msg)


def _editar_glossario(self):
    """Janela para editar o glossario do idioma de destino atual ('termo = traducao', um por linha)."""
    ol = self.ol
    cam = ol.arq_glossario()
    novo = not os.path.isfile(cam)                        # idioma sem glossario ainda: a janela serve para CRIAR um (so grava ao clicar Create)
    modelo = ''
    if novo:
        try:
            outros = sorted(f for f in os.listdir(ol.GLOSS_DIR) if f.lower().endswith('.txt') and os.path.join(ol.GLOSS_DIR, f) != cam)
            outros.sort(key=lambda f: 0 if f.startswith('Brazilian') else 1)
            if outros:
                linhas = []
                with open(os.path.join(ol.GLOSS_DIR, outros[0]), 'r', encoding='utf-8-sig') as f:
                    for ln in f.read().split('\n'):
                        t_ = ln.strip()
                        if t_.startswith('#') or not t_: linhas.append(t_)
                        elif '=' in t_: linhas.append(t_.split('=', 1)[0].strip() + ' = ')
                modelo = '\n'.join(linhas) + '\n'
        except OSError:
            modelo = ''
        if not modelo: modelo = '# Glossary for %s. One term per line: English term = translation\n' % ol.IDIOMA_ATUAL[0]
    top = tk.Toplevel(self.root); top.title('Glossary - ' + ol.IDIOMA_ATUAL[0]); top.geometry('720x520'); top.transient(self.root)
    if novo:
        ttk.Label(top, text='There is no glossary for %s yet. This is a NEW one, started with the terms of another language.\n'
                            'Write the translation after each "=" (lines left empty are ignored), then click Create.\n'
                            'File: %s' % (ol.IDIOMA_ATUAL[0], cam), justify='left', foreground='#8a4b00').pack(anchor='w', padx=8, pady=6)
    else:
        ttk.Label(top, text='Glossary for %s. One term per line: English term = translation. Lines starting with # are comments.\n'
                            'Used the next time you click Start / Continue. File: %s' % (ol.IDIOMA_ATUAL[0], cam), justify='left').pack(anchor='w', padx=8, pady=6)
    fr = ttk.Frame(top); fr.pack(fill='both', expand=True, padx=8)
    txt = tk.Text(fr, wrap='none', undo=True); sb = ttk.Scrollbar(fr, command=txt.yview); txt.configure(yscrollcommand=sb.set)
    sb.pack(side='right', fill='y'); txt.pack(side='left', fill='both', expand=True)
    if novo:
        txt.insert('1.0', modelo)
    else:
        try:
            with open(cam, 'r', encoding='utf-8-sig') as f: txt.insert('1.0', f.read())
        except OSError:
            pass
    def salvar_():
        dados = txt.get('1.0', 'end-1c').rstrip('\n') + '\n'
        os.makedirs(os.path.dirname(cam), exist_ok=True)
        with open(cam, 'w', encoding='utf-8', newline='\n') as f: f.write(dados)
        self.log('Glossary %s: %s' % ('created' if novo else 'saved', cam))
        top.destroy()
    fb = ttk.Frame(top); fb.pack(pady=8)
    ttk.Button(fb, text='Create' if novo else 'Save', command=salvar_).pack(side='left', padx=6)
    ttk.Button(fb, text='Cancel', command=top.destroy).pack(side='left', padx=6)


Editor.editar_glossario = _editar_glossario


def _editar_erradas(self):
    """Lista de palavras erradas do idioma de destino: o Reader marca e a traducao/Review recusam linhas que usam alguma."""
    ol = self.ol
    ol.palavras_erradas()                       # cria o arquivo com as palavras iniciais, se for portugues e ainda nao existe
    cam = ol.arq_palavras_erradas()
    top = tk.Toplevel(self.root); top.title('Wrong words - ' + ol.IDIOMA_ATUAL[0]); top.geometry('640x460'); top.transient(self.root)
    ttk.Label(top, text='Words the model invents or misspells (one per line). Lines using one are marked by the Reader and refused by translation/review.\n'
                        'word*  = any word starting with it.   word = right form  (optional, only shown in the reason).   # = comment.\nFile: %s' % cam,
              justify='left').pack(anchor='w', padx=8, pady=6)
    fr = ttk.Frame(top); fr.pack(fill='both', expand=True, padx=8)
    txt = tk.Text(fr, wrap='none', undo=True); sb = ttk.Scrollbar(fr, command=txt.yview); txt.configure(yscrollcommand=sb.set)
    sb.pack(side='right', fill='y'); txt.pack(side='left', fill='both', expand=True)
    try:
        with open(cam, 'r', encoding='utf-8-sig') as f: txt.insert('1.0', f.read())
    except OSError:
        pass
    def salvar_():
        os.makedirs(os.path.dirname(cam), exist_ok=True)
        with open(cam, 'w', encoding='utf-8', newline='\n') as f: f.write(txt.get('1.0', 'end-1c').rstrip('\n') + '\n')
        self.log('Wrong words saved: %s' % cam); top.destroy()
    fb = ttk.Frame(top); fb.pack(pady=8)
    ttk.Button(fb, text='Save', command=salvar_).pack(side='left', padx=6)
    ttk.Button(fb, text='Cancel', command=top.destroy).pack(side='left', padx=6)


Editor.editar_erradas = _editar_erradas


def _editar_auto(self):
    """Janela do glossario automatico (aprendido sozinho): ver, mudar, apagar e acrescentar termos."""
    ol = self.ol
    top = tk.Toplevel(self.root); top.title('Auto glossary'); top.geometry('760x560'); top.transient(self.root)
    ttk.Label(top, text='Terms the tool learned by itself from the translations already done (term = translation).\n'
                        'A line with the same text on both sides means "keep in the original language".\n'
                        'Change a line, delete it (it will not be learned again) or add your own: your edits always win.\n'
                        'The list grows while you translate; running tasks pick up your changes within a few minutes.',
              justify='left').pack(anchor='w', padx=8, pady=6)
    fr = ttk.Frame(top); fr.pack(fill='both', expand=True, padx=8)
    txt = tk.Text(fr, wrap='none', undo=True); sb = ttk.Scrollbar(fr, command=txt.yview); txt.configure(yscrollcommand=sb.set)
    sb.pack(side='right', fill='y'); txt.pack(side='left', fill='both', expand=True)
    txt.insert('1.0', ol.auto_texto())
    st = ttk.Label(top, text=''); st.pack(anchor='w', padx=8)
    def refazer():
        """Reconstroi a lista com o que ja esta traduzido (pode levar alguns segundos) e mostra o resultado."""
        if not getattr(ol, 'CFG_TELA', None): return
        try: cfg = ol.CFG_TELA()
        except Exception as e:
            st.config(text='Could not read the settings: %s' % e); return
        bt_re.config(state='disabled'); st.config(text='Building the auto glossary from the translated texts ...')
        res = {}
        def trab():
            try: res['n'] = ol.construir_glossario_auto(cfg, lambda *a: None)['n']
            except Exception as e: res['erro'] = str(e)
        threading.Thread(target=trab, daemon=True).start()
        def espera():
            if not res:
                try: top.after(400, espera)
                except tk.TclError: pass
                return
            try:
                bt_re.config(state='normal')
                if 'n' in res:
                    txt.delete('1.0', 'end'); txt.insert('1.0', ol.auto_texto())
                    st.config(text='Done: %d term(s). Names that appear in other sentences are included.' % res['n'])
                else:
                    st.config(text='Failed: %s' % res['erro'][:150])
            except tk.TclError:
                pass
        espera()
    def salvar_():
        n = ol.auto_salvar(txt.get('1.0', 'end-1c'))
        self.log('Auto glossary saved: %d term(s). Your changes are kept when it is rebuilt.' % n)
        top.destroy()
    fb = ttk.Frame(top); fb.pack(pady=8)
    ttk.Button(fb, text='Save', command=salvar_).pack(side='left', padx=6)
    bt_re = ttk.Button(fb, text='Rebuild now', command=refazer); bt_re.pack(side='left', padx=6)
    ttk.Button(fb, text='Cancel', command=top.destroy).pack(side='left', padx=6)
    if not txt.get('1.0', 'end-1c').strip(): top.after(300, refazer)         # vazio: monta agora, sem esperar o proximo Start/Review


Editor.editar_auto = _editar_auto


def abrir(root, ol, log=print):
    return Editor(root, ol, log)
