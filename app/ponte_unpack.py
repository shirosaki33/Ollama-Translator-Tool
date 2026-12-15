# -*- coding: utf-8 -*-
"""SWTOR Ponte - UNPACK. Sem argumentos abre a tela. Com --cli roda no terminal."""
import sys, os, argparse, threading, queue
import ponte_core as core


def cli(args):
    cats = [c.strip() for c in args.cats.split(',')] if args.cats else None
    r = core.desempacotar(modo=args.modo, max_textos=args.max_textos, max_chars=args.max_chars,
                          cats=cats, so_com_letras=not args.incluir_sem_letras, log=print,
                          prog=lambda x: None)
    print(r)


def gui():
    import tkinter as tk
    from tkinter import ttk, messagebox
    root = tk.Tk()
    root.title('Translator tool - Unpack')
    root.geometry('720x640')
    pad = dict(padx=10, pady=4)

    ttk.Label(root, text='Extracts the game texts into the "texto_original" folder.\n'
                         'First it creates the backup (.backup) of the original file, in the game folder itself.',
              justify='left').pack(anchor='w', **pad)

    modo = tk.StringVar(value='split')
    fm = ttk.LabelFrame(root, text='Output format')
    fm.pack(fill='x', **pad)
    ttk.Radiobutton(fm, text='Single file (todos_os_textos.txt)', variable=modo, value='um').pack(anchor='w', padx=8)
    ttk.Radiobutton(fm, text='Files split by category (recommended)', variable=modo, value='split').pack(anchor='w', padx=8)
    fr = ttk.Frame(fm); fr.pack(anchor='w', padx=24, pady=2)
    max_t = tk.IntVar(value=1000); max_c = tk.IntVar(value=40000)
    ttk.Label(fr, text='Max texts per file:').grid(row=0, column=0, sticky='w')
    ttk.Spinbox(fr, from_=50, to=20000, increment=50, textvariable=max_t, width=8).grid(row=0, column=1, padx=6)
    ttk.Label(fr, text='Max characters per file:').grid(row=1, column=0, sticky='w')
    ttk.Spinbox(fr, from_=5000, to=500000, increment=5000, textvariable=max_c, width=8).grid(row=1, column=1, padx=6)

    fc = ttk.LabelFrame(root, text='What to extract')
    fc.pack(fill='x', **pad)
    vc = {}
    for i, (c, nome) in enumerate(core.CAT_NOMES.items()):
        vc[c] = tk.BooleanVar(value=True)
        ttk.Checkbutton(fc, text=nome, variable=vc[c]).grid(row=i // 2, column=i % 2, sticky='w', padx=8, pady=1)
    letras = tk.BooleanVar(value=True)
    ttk.Checkbutton(root, text='Skip texts without letters (numbers, symbols)', variable=letras).pack(anchor='w', **pad)

    pb = ttk.Progressbar(root, maximum=100); pb.pack(fill='x', **pad)
    txt = tk.Text(root, height=12, state='disabled'); txt.pack(fill='both', expand=True, **pad)
    q = queue.Queue()
    btn = ttk.Button(root, text='Back up and extract')
    btn.pack(pady=6)

    def log(m): q.put(('log', m))
    def prog(x): q.put(('p', x))

    def trabalho():
        try:
            cats = [c for c, v in vc.items() if v.get()]
            if not cats:
                raise core.PonteErro('Select at least one category.')
            core.desempacotar(modo=modo.get(), max_textos=max_t.get(), max_chars=max_c.get(), cats=cats,
                              so_com_letras=letras.get(), log=log, prog=prog)
            q.put(('fim', 'Done.'))
        except Exception as e:
            q.put(('erro', str(e)))

    def iniciar():
        btn.state(['disabled'])
        threading.Thread(target=trabalho, daemon=True).start()
        root.after(100, poll)

    def poll():
        try:
            while True:
                k, v = q.get_nowait()
                if k == 'log':
                    txt.configure(state='normal'); txt.insert('end', v + '\n'); txt.see('end'); txt.configure(state='disabled')
                elif k == 'p':
                    pb['value'] = v * 100
                elif k == 'fim':
                    pb['value'] = 100; btn.state(['!disabled']); messagebox.showinfo('SWTOR Ponte', v); return
                elif k == 'erro':
                    btn.state(['!disabled']); messagebox.showerror('SWTOR Ponte', v); return
        except queue.Empty:
            pass
        root.after(100, poll)

    btn.configure(command=iniciar)
    root.mainloop()


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('--cli', action='store_true')
    ap.add_argument('--modo', choices=['um', 'split'], default='split')
    ap.add_argument('--max-textos', type=int, default=1000)
    ap.add_argument('--max-chars', type=int, default=40000)
    ap.add_argument('--cats', default='')
    ap.add_argument('--incluir-sem-letras', action='store_true')
    a = ap.parse_args()
    try:
        if a.cli:
            cli(a)
        else:
            gui()
    except core.PonteErro as e:
        print('ERRO:', e); sys.exit(1)
