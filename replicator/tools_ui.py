"""Small tool windows of the desktop app: site check and change history."""
from __future__ import annotations

import threading
import time
import tkinter as tk
from tkinter import messagebox, ttk

from . import health, theme
from .store import Archive


class HealthDialog(tk.Toplevel):
    def __init__(self, app, archive: Archive):
        super().__init__(app)
        self.app, self.archive = app, archive
        self.result: dict | None = None
        self.title(f"Check site - {archive.name}")
        self.geometry("720x500")
        self.minsize(560, 380)
        self.configure(bg=theme.INK)
        wrap = ttk.Frame(self, padding=14)
        wrap.pack(fill="both", expand=True)
        self.head = ttk.Label(wrap, text="Opening the offline copy in a hidden browser...", font=app.fonts["bold"])
        self.head.pack(anchor="w", pady=(0, 8))
        bar = ttk.Frame(wrap)
        bar.pack(side="bottom", fill="x", pady=(10, 0))
        self.btn_fetch = ttk.Button(bar, text="Download missing files", style="Accent.TButton",
                                    command=self.fetch, state="disabled")
        self.btn_fetch.pack(side="left")
        self.btn_repair = ttk.Button(bar, text="Repair page", command=self.repair, state="disabled")
        self.btn_repair.pack(side="left", padx=6)
        self.btn_again = ttk.Button(bar, text="Check again", command=self.run, state="disabled")
        self.btn_again.pack(side="left")
        ttk.Button(bar, text="Close", command=self.destroy).pack(side="right")
        self.box = tk.Text(wrap, font=app.fonts["mono"], wrap="word", state="disabled", padx=10, pady=8,
                           borderwidth=0, highlightthickness=0)
        self.box.pack(fill="both", expand=True)
        self.run()

    def _work(self, job, done):
        for b in (self.btn_fetch, self.btn_repair, self.btn_again):
            b.configure(state="disabled")

        def run():
            try:
                out = job()
                self.after(0, lambda: self.winfo_exists() and done(out))
            except Exception as e:
                message = str(e)
                self.app.log(f"Check failed: {message}")
                self.after(0, lambda: self.winfo_exists() and self._failed(message))

        threading.Thread(target=run, daemon=True).start()

    def _failed(self, message: str):
        self.head.configure(text="The check could not finish.")
        self._write(message)
        self.btn_again.configure(state="normal")

    def _write(self, text: str):
        self.box.configure(state="normal")
        self.box.delete("1.0", "end")
        self.box.insert("1.0", text)
        self.box.configure(state="disabled")

    def run(self):
        self.head.configure(text="Opening the offline copy in a hidden browser...")
        self._write("")
        self._work(lambda: health.check_site(self.archive, self.app.log), self.show)

    def show(self, r: dict):
        self.result = r
        self.head.configure(text=health.summary(r))
        self.app.log(health.summary(r))
        lines = [f"Pages checked: {r['pages']}", f"3D objects found: {r['objects_3d']}", ""]
        for title, key in (("Damaged page data", "damaged"), ("Page errors", "errors"), ("Missing files", "missing"),
                           ("Over the size limit (raise Max asset MB and replicate again)", "too_big"),
                           ("Harmless notes", "notes"), ("Not needed offline (analytics and similar)", "optional")):
            if r[key]:
                lines += [f"{title}:"] + [f"  {x}" for x in r[key][:200]] + [""]
        if r["ok"]:
            lines.append("Everything the page asked for was found.")
        self._write("\n".join(lines))
        self.btn_again.configure(state="normal")
        if r["missing"] or r["too_big"]:
            self.btn_fetch.configure(state="normal")
        if r["damaged"]:
            self.btn_repair.configure(state="normal")

    def fetch(self):
        urls = self.result["missing"] + self.result["too_big"]
        if not messagebox.askyesno("Download missing files", f"Download {len(urls)} file(s) from the live website "
                                                             "into this copy?", parent=self):
            return
        self.head.configure(text="Downloading...")
        self._work(lambda: health.fetch_missing(self.archive, urls, self.app.log), lambda _n: self.run())

    def repair(self):
        self.head.configure(text="Repairing...")
        self._work(lambda: health.repair_pages(self.archive, self.app.log), lambda _n: self.run())


class HistoryDialog(tk.Toplevel):
    def __init__(self, app, archive: Archive):
        super().__init__(app)
        self.app, self.archive = app, archive
        self.title(f"History - {archive.name}")
        self.geometry("720x460")
        self.minsize(520, 320)
        self.configure(bg=theme.INK)
        wrap = ttk.Frame(self, padding=14)
        wrap.pack(fill="both", expand=True)
        ttk.Label(wrap, text="Pick a change to go back to how the site was just before it.",
                  font=app.fonts["bold"]).pack(anchor="w", pady=(0, 8))
        bar = ttk.Frame(wrap)
        bar.pack(side="bottom", fill="x", pady=(10, 0))
        ttk.Button(bar, text="Go back to before this", style="Accent.TButton", command=self.restore).pack(side="left")
        ttk.Button(bar, text="Close", command=self.destroy).pack(side="right")
        self.tree = ttk.Treeview(wrap, columns=("what",), show="tree headings", selectmode="browse")
        self.tree.heading("#0", text="  WHEN", anchor="w")
        self.tree.heading("what", text="WHAT CHANGED", anchor="w")
        self.tree.column("#0", width=170, stretch=False)
        self.tree.pack(fill="both", expand=True)
        self.fill()

    def fill(self):
        self.tree.delete(*self.tree.get_children())
        self.points = {}
        for i, p in enumerate(self.archive.history_points()):
            names = ", ".join(p["names"][:4]) + (f" and {len(p['names']) - 4} more" if len(p["names"]) > 4 else "")
            when = time.strftime("%d.%m  %H:%M:%S", time.localtime(p["at"]))
            self.points[str(i)] = p
            self.tree.insert("", "end", iid=str(i), text="  " + when, values=(names,))
        if not self.points:
            self.tree.insert("", "end", iid="none", text="  No changes yet", values=("",))

    def restore(self):
        sel = self.tree.selection()
        point = self.points.get(sel[0]) if sel else None
        if not point:
            return
        if not messagebox.askyesno("Go back", "Undo this change and everything after it?\n\n"
                                              "You can undo this too, it is added to the history.", parent=self):
            return
        count = self.archive.restore_point(point["at"])
        self.app.after_restore(self.archive)
        self.app.log(f"Went back: {count} item(s) restored in '{self.archive.name}'.")
        self.fill()
