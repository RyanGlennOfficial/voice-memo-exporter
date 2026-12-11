"""Local GUI for Voice Memo Exporter."""
import contextlib, io, queue, threading, subprocess, sys
from pathlib import Path
from datetime import datetime
import tkinter as tk
from tkinter import ttk, filedialog, simpledialog, messagebox
from export_memos import ROOT, plist, export

class Log(io.TextIOBase):
    def __init__(self,q):self.q=q
    def write(self,s):
        if s:self.q.put(('log',s))
        return len(s)
    def flush(self):pass

class App:
    def __init__(self,root):
        self.root=root;self.q=queue.Queue();self.running=False
        root.title('Voice Memo Exporter');root.geometry('700x510');root.minsize(610,440)
        root.protocol('WM_DELETE_WINDOW',self.close)
        f=ttk.Frame(root,padding=22);f.pack(fill='both',expand=True)
        ttk.Label(f,text='Voice Memo Exporter',font=('TkDefaultFont',24,'bold')).pack(anchor='w')
        ttk.Label(f,text='Export original recordings and metadata from a local iPhone backup.',wraplength=640).pack(anchor='w',pady=(5,16))
        ttk.Button(f,text='1. Open Finder to back up iPhone',command=lambda:subprocess.Popen(['/usr/bin/open','-a','Finder'])).pack(anchor='w')
        ttk.Label(f,text='Connect and unlock your iPhone. In Finder, select it and click Back Up Now. Wait for it to finish.',wraplength=630).pack(anchor='w',pady=(4,12))
        self.backup=tk.StringVar();self.dest=tk.StringVar()
        for label,var,command in [('2. iPhone backup folder',self.backup,self.pick_backup),('3. Export destination',self.dest,self.pick_dest)]:
            ttk.Label(f,text=label).pack(anchor='w');r=ttk.Frame(f);r.pack(fill='x',pady=(4,10))
            ttk.Entry(r,textvariable=var).pack(side='left',fill='x',expand=True);ttk.Button(r,text='Choose…',command=command).pack(side='left',padx=(8,0))
        self.go=ttk.Button(f,text='Export Voice Memos',command=self.start);self.go.pack(anchor='w',pady=(2,8))
        self.bar=ttk.Progressbar(f,mode='indeterminate');self.bar.pack(fill='x')
        self.log=tk.Text(f,height=8,wrap='word',state='disabled');self.log.pack(fill='both',expand=True,pady=(8,0))
        self.root.after(100,self.poll)
        try:
            options=sorted((p for p in ROOT.iterdir() if (p/'Manifest.plist').is_file()),key=lambda p:p.stat().st_mtime,reverse=True)
            if len(options)==1:self.backup.set(str(options[0]))
        except OSError:pass
        self.dest.set(str(Path.home()/'Desktop'))
    def pick_backup(self):
        p=filedialog.askdirectory(title='Choose individual backup folder containing Manifest.plist',initialdir=str(ROOT if ROOT.is_dir() else Path.home()))
        if p:self.backup.set(p)
    def pick_dest(self):
        p=filedialog.askdirectory(title='Choose export destination',initialdir=self.dest.get() or str(Path.home()))
        if p:self.dest.set(p)
    def start(self):
        if self.running:return
        try:
            if not self.backup.get().strip() or not self.dest.get().strip():raise ValueError('Select both folders.')
            path=Path(self.backup.get()).expanduser().resolve();dest=Path(self.dest.get()).expanduser().resolve()
            if not (path/'Manifest.plist').is_file():raise ValueError('Select an individual Finder backup containing Manifest.plist. If access is denied, give this app Full Disk Access in System Settings and reopen it.')
            if not dest.is_dir():raise ValueError('Select an existing export destination.')
            if path==dest or path in dest.parents or dest==ROOT.resolve() or ROOT.resolve() in dest.parents:raise ValueError('Choose a destination outside the iPhone backup.')
            if (path/'Status.plist').is_file():
                state=plist(path/'Status.plist').get('SnapshotState')
                if state and str(state).lower()!='finished':raise ValueError('Backup appears incomplete. Finish it in Finder first.')
            password=None
            if plist(path/'Manifest.plist').get('IsEncrypted'):
                password=simpledialog.askstring('Encrypted backup','Enter your existing Finder backup password (not your iPhone passcode):',show='•',parent=self.root)
                if password is None:return
            out=dest/('Voice Memos '+datetime.now().strftime('%Y-%m-%d %H.%M.%S.%f'))
        except Exception as e:messagebox.showerror('Cannot export',str(e));return
        self.running=True;self.go.configure(state='disabled');self.bar.start(12)
        threading.Thread(target=self.worker,args=(path,password,out),daemon=True).start()
    def worker(self,path,password,out):
        try:
            from ios_backup_core.backup import open_local_backup
            from ios_backup_core.extractors.voice_memos import VoiceMemoExtractor
            b=open_local_backup(str(path),password=password);del password
            try:
                with contextlib.redirect_stdout(Log(self.q)):counts=export(b,VoiceMemoExtractor(),out)
            finally:
                conn=getattr(b,'_manifest_conn',None)
                try:
                    if conn is not None:conn.close()
                finally:b.cleanup()
            self.q.put(('done',(out,counts)))
        except Exception as e:self.q.put(('error',str(e)))
    def poll(self):
        try:
            while True:
                kind,val=self.q.get_nowait()
                if kind=='log':
                    self.log.configure(state='normal');self.log.insert('end',val);self.log.see('end');self.log.configure(state='disabled')
                else:
                    self.running=False;self.go.configure(state='normal');self.bar.stop()
                    if kind=='error':messagebox.showerror('Export stopped',val+'\nCheck any partial export folder.')
                    else:
                        out,counts=val
                        msg='\n'.join(f'{k}: {v}' for k,v in counts.items())+'\n\nCheck the CSV and play sample recordings before deleting any originals.'
                        if any(k!='exported' for k in counts):messagebox.showwarning('Export completed with missing or failed files',msg)
                        else:messagebox.showinfo('Export completed',msg)
                        subprocess.Popen(['/usr/bin/open',str(out)])
        except queue.Empty:pass
        self.root.after(100,self.poll)
    def close(self):
        if self.running:messagebox.showinfo('Export running','Allow the current export to finish before closing.');return
        self.root.destroy()

if __name__=='__main__':
    if '--self-test' in sys.argv:
        from ios_backup_core.backup import open_local_backup
        from ios_backup_core.extractors.voice_memos import VoiceMemoExtractor
        from export_memos import copy_verified
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            p=Path(d);(p/'a').write_bytes(b'test')
            assert copy_verified(p/'a',p/'b',None)[1]==4
        r=tk.Tk();r.withdraw();r.update();r.destroy();sys.exit(0)
    root=tk.Tk();App(root);root.mainloop()
