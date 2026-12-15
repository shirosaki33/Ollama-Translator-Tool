# -*- coding: utf-8 -*-
"""SWTOR Ponte - REPACK. Sem argumentos abre a tela. Com --cli roda no terminal."""
import sys, os, argparse, threading, queue
import ponte_core as core


def gui():
    import tkinter as tk
    from tkinter import ttk, messagebox, filedialog
    root = tk.Tk()
    root.title('Translator tool - Repack')
    root.geometry('720x560')
    pad = dict(padx=10, pady=4)
    ttk.Label(root, text='Reads the folder with the translated texts and rewrites the game file\n'
                         '(always starting from the original .backup). Close the game, the launcher and Steam first.',
              justify='left').pack(anchor='w', **pad)
    fp = ttk.Frame(root); fp.pack(fill='x', **pad)
    pasta = tk.StringVar(value=core.TRAD)
    ttk.Label(fp, text='Translated folder:').pack(side='left')
    ttk.Entry(fp, textvariable=pasta).pack(side='left', fill='x', expand=True, padx=6)
    def procurar():
        d = filedialog.askdirectory(initialdir=pasta.get() or core.AQUI)
        if d: pasta.set(d)
    ttk.Button(fp, text='Browse...', command=procurar).pack(side='left')
    validar = tk.BooleanVar(value=True)
    ttk.Checkbutton(root, text='Validate <<1>> placeholders (if a translation changes one, the original is kept)', variable=validar).pack(anchor='w', **pad)
    forcar = tk.BooleanVar(value=False)
    ttk.Checkbutton(root, text='Ignore the "game file changed" warning (only if you know what you are doing)', variable=forcar).pack(anchor='w', **pad)
    pb = ttk.Progressbar(root, maximum=100); pb.pack(fill='x', **pad)
    txt = tk.Text(root, height=12, state='disabled'); txt.pack(fill='both', expand=True, **pad)
    q = queue.Queue()
    fb = ttk.Frame(root); fb.pack(pady=6)
    b1 = ttk.Button(fb, text='Install translation'); b1.pack(side='left', padx=6)
    b2 = ttk.Button(fb, text='Restore original'); b2.pack(side='left', padx=6)

    def log(m): q.put(('log', m))
    def prog(x): q.put(('p', x))

    def trab_inst():
        try:
            core.empacotar(pasta_trad=pasta.get(), validar=validar.get(), forcar=forcar.get(), log=log, prog=prog)
            q.put(('fim', 'Translation installed.'))
        except Exception as e:
            q.put(('erro', str(e)))

    def trab_rest():
        try:
            core.restaurar(log=log)
            q.put(('fim', 'Original restored.'))
        except Exception as e:
            q.put(('erro', str(e)))

    def iniciar(alvo, confirmar=None):
        if confirmar and not messagebox.askyesno('Translator tool', confirmar):
            return
        b1.state(['disabled']); b2.state(['disabled'])
        threading.Thread(target=alvo, daemon=True).start()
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
                    pb['value'] = 100; b1.state(['!disabled']); b2.state(['!disabled']); messagebox.showinfo('Translator tool', v); return
                elif k == 'erro':
                    b1.state(['!disabled']); b2.state(['!disabled']); messagebox.showerror('Translator tool', v); return
        except queue.Empty:
            pass
        root.after(100, poll)

    b1.configure(command=lambda: iniciar(trab_inst))
    b2.configure(command=lambda: iniciar(trab_rest, 'Put the original game file back (.backup)?'))
    root.mainloop()


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('--cli', action='store_true')
    ap.add_argument('--restaurar', action='store_true')
    ap.add_argument('--pasta', default=core.TRAD)
    ap.add_argument('--sem-validar', action='store_true')
    ap.add_argument('--forcar', action='store_true')
    a = ap.parse_args()
    try:
        if a.restaurar:
            core.restaurar()
        elif a.cli:
            core.empacotar(pasta_trad=a.pasta, validar=not a.sem_validar, forcar=a.forcar)
        else:
            gui()
    except core.PonteErro as e:
        print('ERROR:', e); sys.exit(1)
