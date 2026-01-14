import socket
import threading
import tkinter as tk
from tkinter import ttk, messagebox
import time  #  ajoutÈ pour anti-doublon

from config import TCP_HOST, TCP_PORT
from protocol import send_msg, recv_msg

class ApiClient:
    def __init__(self):
        self.tcp = None
        self.user_id = None

        # UDP listener socket (client side)
        self.udp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.udp.bind(("0.0.0.0", 0))  # port auto
        self.udp_port = self.udp.getsockname()[1]

    def connect(self, host="127.0.0.1", port=TCP_PORT):
        self.tcp = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.tcp.connect((host, port))

    def call(self, payload: dict) -> dict:
        send_msg(self.tcp, payload)
        return recv_msg(self.tcp)

class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("Tirelire - Client")
        self.geometry("800x520")

        # ---- THEME (violet/bleu) ----
        self.configure(bg="#0b0f1f")  # fond global

        style = ttk.Style()
        style.theme_use("clam")

        style.configure("TFrame", background="#0b0f1f")
        style.configure("TLabel", background="#0b0f1f", foreground="white")
        style.configure("TButton", background="#1a2140", foreground="white", padding=8)
        style.map("TButton", background=[("active", "#2a2f6b")])

        style.configure("TEntry", fieldbackground="#101736", foreground="white")
        style.configure("TCombobox", fieldbackground="#101736", foreground="white")

        self.api = ApiClient()
        self.api.connect("127.0.0.1", TCP_PORT)

        self.current_child_id = None

        self.container = ttk.Frame(self)
        self.container.pack(fill="both", expand=True)

        self.frames = {}
        for F in (LoginFrame, HomeFrame, ChildFrame, HistoryFrame, CreateEditChildFrame, AddWithdrawFrame):
            frame = F(self.container, self)
            self.frames[F.__name__] = frame
            frame.grid(row=0, column=0, sticky="nsew")

        self.show("LoginFrame")

        # Anti-doublon UDP (mÈmoire dernier msg)
        self._last_udp_msg = None
        self._last_udp_time = 0.0

        # UDP notifications thread
        threading.Thread(target=self.udp_loop, daemon=True).start()

    def udp_loop(self):
        while True:
            try:
                data, _ = self.api.udp.recvfrom(4096)
                msg = data.decode("utf-8", errors="ignore").strip()

                # Anti-doublon : ignore si mÍme message reÁu trop vite
                now = time.time()
                if msg == self._last_udp_msg and (now - self._last_udp_time) < 1.5:
                    continue
                self._last_udp_msg = msg
                self._last_udp_time = now

                # affichage toast (dans le thread UI)
                self.after(0, lambda m=msg: self.toast(m))
            except Exception:
                pass

    def toast(self, text: str):
        # Toast plus propre : pas 2 labels, fermeture auto
        top = tk.Toplevel(self)
        top.title("Notification UDP")
        top.geometry("420x120")
        top.configure(bg="#0b0f1f")

        lbl = tk.Label(top, text=text, bg="#0b0f1f", fg="white", wraplength=380, justify="left")
        lbl.pack(padx=12, pady=12)

        # Auto-fermeture
        top.after(2200, top.destroy)

    def show(self, name: str):
        self.frames[name].tkraise()

class LoginFrame(ttk.Frame):
    def __init__(self, parent, app: App):
        super().__init__(parent)
        self.app = app

        ttk.Label(self, text="Connexion", font=("Arial", 20)).pack(pady=18)

        form = ttk.Frame(self)
        form.pack(pady=8)

        ttk.Label(form, text="Username").grid(row=0, column=0, sticky="w", padx=6, pady=6)
        ttk.Label(form, text="Password").grid(row=1, column=0, sticky="w", padx=6, pady=6)

        self.username = ttk.Entry(form, width=30)
        self.password = ttk.Entry(form, width=30, show="*")
        self.username.grid(row=0, column=1, padx=6, pady=6)
        self.password.grid(row=1, column=1, padx=6, pady=6)

        btns = ttk.Frame(self)
        btns.pack(pady=10)

        ttk.Button(btns, text="Login", command=self.do_login).grid(row=0, column=0, padx=6)
        ttk.Button(btns, text="Register", command=self.do_register).grid(row=0, column=1, padx=6)

        ttk.Label(self, text=f"UDP port client: {self.app.api.udp_port}").pack(pady=6)

    def do_register(self):
        r = self.app.api.call({
            "action": "REGISTER",
            "username": self.username.get().strip(),
            "password": self.password.get()
        })
        if r.get("ok"):
            messagebox.showinfo("OK", "Compte crÈÈ. Tu peux te connecter.")
        else:
            messagebox.showerror("Erreur", r.get("error"))

    def do_login(self):
        r = self.app.api.call({
            "action": "LOGIN",
            "username": self.username.get().strip(),
            "password": self.password.get(),
            "udp_port": self.app.api.udp_port
        })
        if r.get("ok"):
            self.app.api.user_id = r["user_id"]
            self.app.frames["HomeFrame"].refresh()
            self.app.show("HomeFrame")
        else:
            messagebox.showerror("Erreur", r.get("error"))


class HomeFrame(ttk.Frame):
    def __init__(self, parent, app: App):
        super().__init__(parent)
        self.app = app

        header = ttk.Frame(self)
        header.pack(fill="x", pady=10, padx=10)
        ttk.Label(header, text="Accueil - Profils enfants", font=("Arial", 18)).pack(side="left")
        ttk.Button(header, text="CrÈer un profil enfant", command=self.create_child).pack(side="right")

        self.listbox = tk.Listbox(self, height=14)
        self.listbox.pack(fill="both", expand=True, padx=12, pady=12)

        btns = ttk.Frame(self)
        btns.pack(pady=8)
        ttk.Button(btns, text="Ouvrir profil", command=self.open_child).grid(row=0, column=0, padx=6)
        ttk.Button(btns, text="RafraÓchir", command=self.refresh).grid(row=0, column=1, padx=6)

        self.children_cache = []

    def refresh(self):
        self.listbox.delete(0, tk.END)
        r = self.app.api.call({"action": "LIST_CHILDREN"})
        if not r.get("ok"):
            messagebox.showerror("Erreur", r.get("error"))
            return
        self.children_cache = r["children"]
        for c in self.children_cache:
            self.listbox.insert(tk.END, f"{c['id']} - {c['first_name']} | Solde: {c['balance_eur']:.2f}¨")

    def open_child(self):
        sel = self.listbox.curselection()
        if not sel:
            return
        child = self.children_cache[sel[0]]
        self.app.current_child_id = child["id"]
        self.app.frames["ChildFrame"].load_child(child["id"])
        self.app.show("ChildFrame")

    def create_child(self):
        f = self.app.frames["CreateEditChildFrame"]
        f.set_mode_create()
        self.app.show("CreateEditChildFrame")

class ChildFrame(ttk.Frame):
    def __init__(self, parent, app: App):
        super().__init__(parent)
        self.app = app
        self.child = None

        top = ttk.Frame(self)
        top.pack(fill="x", padx=10, pady=10)
        ttk.Button(top, text="ê Retour", command=self.back).pack(side="left")
        self.title_lbl = ttk.Label(top, text="Profil", font=("Arial", 18))
        self.title_lbl.pack(side="left", padx=12)

        self.balance_lbl = ttk.Label(self, text="Solde: --", font=("Arial", 16))
        self.balance_lbl.pack(pady=10)

        btns = ttk.Frame(self)
        btns.pack(pady=10)

        ttk.Button(btns, text="AJOUT", command=lambda: self.money("add")).grid(row=0, column=0, padx=6, pady=6)
        ttk.Button(btns, text="RETRAIT", command=lambda: self.money("withdraw")).grid(row=0, column=1, padx=6, pady=6)
        ttk.Button(btns, text="HISTORIQUE", command=self.history).grid(row=0, column=2, padx=6, pady=6)
        ttk.Button(btns, text="EDITER", command=self.edit).grid(row=0, column=3, padx=6, pady=6)

    def load_child(self, child_id: int):
        r = self.app.api.call({"action": "GET_CHILD", "child_id": child_id})
        if not r.get("ok"):
            messagebox.showerror("Erreur", r.get("error"))
            return
        self.child = r["child"]
        self.title_lbl.config(text=f"Profil - {self.child['first_name']}")
        self.balance_lbl.config(text=f"Solde: {self.child['balance_eur']:.2f}¨")

    def back(self):
        self.app.frames["HomeFrame"].refresh()
        self.app.show("HomeFrame")

    def history(self):
        self.app.frames["HistoryFrame"].load(self.child["id"])
        self.app.show("HistoryFrame")

    def edit(self):
        f = self.app.frames["CreateEditChildFrame"]
        f.set_mode_edit(self.child)
        self.app.show("CreateEditChildFrame")

    def money(self, mode: str):
        f = self.app.frames["AddWithdrawFrame"]
        f.set_mode(mode, self.child)
        self.app.show("AddWithdrawFrame")

class HistoryFrame(ttk.Frame):
    def __init__(self, parent, app: App):
        super().__init__(parent)
        self.app = app

        top = ttk.Frame(self)
        top.pack(fill="x", padx=14, pady=12)

        ttk.Button(top, text="ê Retour", command=lambda: self.app.show("ChildFrame")).pack(side="left")
        ttk.Label(top, text="Historique", font=("Arial", 22, "bold")).pack(side="left", padx=14)

        table_frame = ttk.Frame(self)
        table_frame.pack(fill="both", expand=True, padx=14, pady=(0, 14))

        cols = ("date", "type", "montant", "methode")
        self.tree = ttk.Treeview(table_frame, columns=cols, show="headings", height=14)

        self.tree.heading("date", text="Date")
        self.tree.heading("type", text="Type")
        self.tree.heading("montant", text="Montant")
        self.tree.heading("methode", text="MÈthode")

        self.tree.column("date", width=230, anchor="w")
        self.tree.column("type", width=120, anchor="center")
        self.tree.column("montant", width=120, anchor="e")
        self.tree.column("methode", width=120, anchor="center")

        self.tree.tag_configure("pos", foreground="#50fa7b")
        self.tree.tag_configure("neg", foreground="#ff5555")

        scrollbar = ttk.Scrollbar(table_frame, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=scrollbar.set)

        self.tree.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")

    def load(self, child_id: int):
        # clear
        for item in self.tree.get_children():
            self.tree.delete(item)

        r = self.app.api.call({"action": "HISTORY", "child_id": child_id})
        if not r.get("ok"):
            messagebox.showerror("Erreur", r.get("error"))
            return

        for it in r["history"]:
            raw_dt = str(it["created_at"]).replace("T", " ")
            raw_dt = raw_dt.split(".")[0]

            typ = it["label"]
            meth = it["method"]

            amt = float(it["amount_eur"])
            sign = "+" if amt >= 0 else ""
            amt_txt = f"{sign}{amt:.2f} ¨"

            tag = "pos" if amt >= 0 else "neg"
            self.tree.insert("", "end", values=(raw_dt, typ, amt_txt, meth), tags=(tag,))


class CreateEditChildFrame(ttk.Frame):
    def __init__(self, parent, app: App):
        super().__init__(parent)
        self.app = app
        self.mode = "create"
        self.child_id = None

        top = ttk.Frame(self)
        top.pack(fill="x", padx=10, pady=10)
        ttk.Button(top, text="ê Retour", command=lambda: self.app.show("HomeFrame")).pack(side="left")
        self.title_lbl = ttk.Label(top, text="CrÈer enfant", font=("Arial", 18))
        self.title_lbl.pack(side="left", padx=12)

        form = ttk.Frame(self)
        form.pack(padx=12, pady=12)

        ttk.Label(form, text="PrÈnom").grid(row=0, column=0, sticky="w", pady=6)
        ttk.Label(form, text="Montant de dÈpart (¨)").grid(row=1, column=0, sticky="w", pady=6)
        ttk.Label(form, text="Argent de poche (¨)").grid(row=2, column=0, sticky="w", pady=6)
        ttk.Label(form, text="FrÈquence").grid(row=3, column=0, sticky="w", pady=6)
        ttk.Label(form, text="Paypal (optionnel)").grid(row=4, column=0, sticky="w", pady=6)
        ttk.Label(form, text="IBAN (optionnel)").grid(row=5, column=0, sticky="w", pady=6)

        self.first_name = ttk.Entry(form, width=30)
        self.start_eur = ttk.Entry(form, width=30)
        self.pocket_eur = ttk.Entry(form, width=30)
        self.freq = ttk.Combobox(form, values=["weekly", "monthly"], state="readonly", width=27)
        self.freq.set("weekly")
        self.paypal = ttk.Entry(form, width=30)
        self.iban = ttk.Entry(form, width=30)

        self.first_name.grid(row=0, column=1, pady=6, padx=8)
        self.start_eur.grid(row=1, column=1, pady=6, padx=8)
        self.pocket_eur.grid(row=2, column=1, pady=6, padx=8)
        self.freq.grid(row=3, column=1, pady=6, padx=8)
        self.paypal.grid(row=4, column=1, pady=6, padx=8)
        self.iban.grid(row=5, column=1, pady=6, padx=8)

        #  Boutons (Valider + Supprimer)
        btns = ttk.Frame(self)
        btns.pack(pady=10)

        ttk.Button(btns, text="Valider", command=self.submit).grid(row=0, column=0, padx=6)

        self.delete_btn = ttk.Button(btns, text="Supprimer lenfant", command=self.delete_child)
        self.delete_btn.grid(row=0, column=1, padx=6)
        self.delete_btn.grid_remove()  # cachÈ par dÈfaut (mode crÈation)

    def set_mode_create(self):
        self.mode = "create"
        self.child_id = None
        self.title_lbl.config(text="CrÈer un profil enfant")
        self.first_name.delete(0, tk.END)
        self.start_eur.delete(0, tk.END)
        self.pocket_eur.delete(0, tk.END)
        self.freq.set("weekly")
        self.paypal.delete(0, tk.END)
        self.iban.delete(0, tk.END)
        self.delete_btn.grid_remove()  #  pas de suppression en crÈation

    def set_mode_edit(self, child: dict):
        self.mode = "edit"
        self.child_id = child["id"]
        self.title_lbl.config(text=f"…diter - {child['first_name']}")
        self.first_name.delete(0, tk.END); self.first_name.insert(0, child["first_name"])
        self.start_eur.delete(0, tk.END); self.start_eur.insert(0, "0")  # non utilisÈ en edit
        self.pocket_eur.delete(0, tk.END); self.pocket_eur.insert(0, str(child["pocket_eur"]))
        self.freq.set(child["frequency"])
        self.paypal.delete(0, tk.END); self.paypal.insert(0, child["paypal"] or "")
        self.iban.delete(0, tk.END); self.iban.insert(0, child["iban"] or "")
        self.delete_btn.grid()  #  afficher bouton suppression

    def submit(self):
        try:
            first = self.first_name.get().strip()
            if not first:
                raise ValueError("PrÈnom vide")

            if self.mode == "create":
                payload = {
                    "action": "CREATE_CHILD",
                    "first_name": first,
                    "start_eur": float(self.start_eur.get()),
                    "pocket_eur": float(self.pocket_eur.get()),
                    "frequency": self.freq.get(),
                    "paypal": self.paypal.get().strip() or None,
                    "iban": self.iban.get().strip() or None
                }
                r = self.app.api.call(payload)
                if r.get("ok"):
                    messagebox.showinfo("OK", "Profil enfant crÈÈ.")
                    self.app.frames["HomeFrame"].refresh()
                    self.app.show("HomeFrame")
                else:
                    messagebox.showerror("Erreur", r.get("error"))
            else:
                payload = {
                    "action": "EDIT_CHILD",
                    "child_id": self.child_id,
                    "first_name": first,
                    "pocket_eur": float(self.pocket_eur.get()),
                    "frequency": self.freq.get(),
                    "paypal": self.paypal.get().strip() or None,
                    "iban": self.iban.get().strip() or None
                }
                r = self.app.api.call(payload)
                if r.get("ok"):
                    messagebox.showinfo("OK", "Modifications enregistrÈes.")
                    self.app.frames["ChildFrame"].load_child(self.child_id)
                    self.app.show("ChildFrame")
                else:
                    messagebox.showerror("Erreur", r.get("error"))

        except Exception as e:
            messagebox.showerror("Erreur", str(e))

    def delete_child(self):
        if not self.child_id:
            return

        confirm = messagebox.askyesno(
            "Confirmation",
            "Voulez-vous vraiment supprimer cet enfant ?\nCette action est irrÈversible."
        )
        if not confirm:
            return

        r = self.app.api.call({
            "action": "DELETE_CHILD",
            "child_id": self.child_id
        })

        if r.get("ok"):
            messagebox.showinfo("SupprimÈ", "Profil enfant supprimÈ.")
            self.app.frames["HomeFrame"].refresh()
            self.app.show("HomeFrame")
        else:
            messagebox.showerror("Erreur", r.get("error"))


    def set_mode_create(self):
        self.mode = "create"
        self.child_id = None
        self.title_lbl.config(text="CrÈer un profil enfant")
        self.first_name.delete(0, tk.END)
        self.start_eur.delete(0, tk.END)
        self.pocket_eur.delete(0, tk.END)
        self.freq.set("weekly")
        self.paypal.delete(0, tk.END)
        self.iban.delete(0, tk.END)

    def set_mode_edit(self, child: dict):
        self.mode = "edit"
        self.child_id = child["id"]
        self.title_lbl.config(text=f"…diter - {child['first_name']}")
        self.first_name.delete(0, tk.END); self.first_name.insert(0, child["first_name"])
        self.start_eur.delete(0, tk.END); self.start_eur.insert(0, "0")  # inutilisÈ en edit
        self.pocket_eur.delete(0, tk.END); self.pocket_eur.insert(0, str(child["pocket_eur"]))
        self.freq.set(child["frequency"])
        self.paypal.delete(0, tk.END); self.paypal.insert(0, child["paypal"] or "")
        self.iban.delete(0, tk.END); self.iban.insert(0, child["iban"] or "")

    def submit(self):
        try:
            first = self.first_name.get().strip()
            if not first:
                raise ValueError("PrÈnom vide")

            if self.mode == "create":
                payload = {
                    "action": "CREATE_CHILD",
                    "first_name": first,
                    "start_eur": float(self.start_eur.get()),
                    "pocket_eur": float(self.pocket_eur.get()),
                    "frequency": self.freq.get(),
                    "paypal": self.paypal.get().strip() or None,
                    "iban": self.iban.get().strip() or None
                }
                r = self.app.api.call(payload)
                if r.get("ok"):
                    messagebox.showinfo("OK", "Profil enfant crÈÈ.")
                    self.app.frames["HomeFrame"].refresh()
                    self.app.show("HomeFrame")
                else:
                    messagebox.showerror("Erreur", r.get("error"))
            else:
                payload = {
                    "action": "EDIT_CHILD",
                    "child_id": self.child_id,
                    "first_name": first,
                    "pocket_eur": float(self.pocket_eur.get()),
                    "frequency": self.freq.get(),
                    "paypal": self.paypal.get().strip() or None,
                    "iban": self.iban.get().strip() or None
                }
                r = self.app.api.call(payload)
                if r.get("ok"):
                    messagebox.showinfo("OK", "Modifications enregistrÈes.")
                    self.app.frames["ChildFrame"].load_child(self.child_id)
                    self.app.show("ChildFrame")
                else:
                    messagebox.showerror("Erreur", r.get("error"))

        except Exception as e:
            messagebox.showerror("Erreur", str(e))
        # ---- OVERRIDE FINAL (corrige les mÈthodes dupliquÈes sans supprimer du code) ----
    def set_mode_create(self):
        self.mode = "create"
        self.child_id = None
        self.title_lbl.config(text="CrÈer un profil enfant")
        self.first_name.delete(0, tk.END)
        self.start_eur.delete(0, tk.END)
        self.pocket_eur.delete(0, tk.END)
        self.freq.set("weekly")
        self.paypal.delete(0, tk.END)
        self.iban.delete(0, tk.END)

        #  pas de suppression en crÈation
        try:
            self.delete_btn.grid_remove()
        except Exception:
            pass

    def set_mode_edit(self, child: dict):
        self.mode = "edit"
        self.child_id = child["id"]
        self.title_lbl.config(text=f"…diter - {child['first_name']}")
        self.first_name.delete(0, tk.END); self.first_name.insert(0, child["first_name"])
        self.start_eur.delete(0, tk.END); self.start_eur.insert(0, "0")
        self.pocket_eur.delete(0, tk.END); self.pocket_eur.insert(0, str(child["pocket_eur"]))
        self.freq.set(child["frequency"])
        self.paypal.delete(0, tk.END); self.paypal.insert(0, child["paypal"] or "")
        self.iban.delete(0, tk.END); self.iban.insert(0, child["iban"] or "")

        #  afficher bouton suppression en Èdition
        try:
            self.delete_btn.grid()
        except Exception:
            pass

class AddWithdrawFrame(ttk.Frame):
    def __init__(self, parent, app: App):
        super().__init__(parent)
        self.app = app
        self.mode = "add"
        self.child = None

        top = ttk.Frame(self)
        top.pack(fill="x", padx=10, pady=10)
        ttk.Button(top, text="ê Retour", command=lambda: self.app.show("ChildFrame")).pack(side="left")
        self.title_lbl = ttk.Label(top, text="AJOUT / RETRAIT", font=("Arial", 18))
        self.title_lbl.pack(side="left", padx=12)

        form = ttk.Frame(self)
        form.pack(padx=12, pady=18)

        ttk.Label(form, text="Montant (¨)").grid(row=0, column=0, sticky="w", pady=6)
        self.amount = ttk.Entry(form, width=30)
        self.amount.grid(row=0, column=1, padx=8, pady=6)
        ttk.Label(form, text="MÈthode").grid(row=1, column=0, sticky="w", pady=6)
        self.method = ttk.Combobox(form, values=["cash", "paypal", "bank"], state="readonly", width=27)
        self.method.set("cash")
        self.method.grid(row=1, column=1, padx=8, pady=6)

        ttk.Button(self, text="Valider", command=self.submit).pack(pady=10)

    def set_mode(self, mode: str, child: dict):
        self.mode = mode
        self.child = child
        self.amount.delete(0, tk.END)
        self.method.set("cash")
        if mode == "add":
           self.title_lbl.config(text=f"AJOUT - {child['first_name']}")
           self.method.config(state="disabled")
        else:
            self.title_lbl.config(text=f"RETRAIT - {child['first_name']}")
            self.method.config(state="readonly")


    def submit(self):
        try:
            amt = float(self.amount.get())
            if self.mode == "add":
                r = self.app.api.call({"action": "ADD_MONEY", "child_id": self.child["id"], "amount_eur": amt})
            else:
                r = self.app.api.call({
                    "action": "WITHDRAW",
                    "child_id": self.child["id"],
                    "amount_eur": amt,
                    "method": self.method.get()
                })

            if r.get("ok"):
                self.app.frames["ChildFrame"].load_child(self.child["id"])
                self.app.show("ChildFrame")
            else:
                messagebox.showerror("Erreur", r.get("error"))
        except Exception as e:
            messagebox.showerror("Erreur", str(e))

if __name__ == "__main__":
    App().mainloop()
