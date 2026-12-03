"""Немо — прячет персональные данные перед отправкой текста в нейросеть
и возвращает их обратно в ответ. Всё работает локально, без интернета.

Запуск: python app.py
"""
from __future__ import annotations

import os
import sys
import threading
import tkinter as tk
import webbrowser
from urllib.parse import quote
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from tkinter.scrolledtext import ScrolledText

from nemo_core.anonymizer import AI_HINT, RE_TOKEN, Session
from nemo_core import vault
from nemo_core.detectors import NatashaNER
from nemo_core.files import read_text_file
from nemo_core.settings import Settings, journal_write

APP_NAME = "Немо"
VERSION = "1.2.0"
REPO_URL = "https://github.com/wonbix1409/nemo"
CONTACT_EMAIL = "hello@tselikom.ru"
KIND_NAMES = {
    "PER": "Человек", "ORG": "Организация", "LOC": "Место", "ADDR": "Адрес",
    "INN": "ИНН", "SNILS": "СНИЛС", "OGRN": "ОГРН", "KPP": "КПП", "BIK": "БИК",
    "ACCOUNT": "Счёт", "CARD": "Карта", "PHONE": "Телефон", "EMAIL": "Почта",
    "PASSPORT": "Паспорт", "DATE": "Дата", "MONEY": "Сумма", "CUSTOM": "Словарь / вручную",
}

# Палитра
BG = "#0f1720"
PANEL = "#16212d"
FG = "#e6edf3"
MUTED = "#8b9bab"
ACCENT = "#2bb3a3"      # бирюзовый — «вода, глубина»
TOKEN_BG = "#1f4a45"


def data_dir() -> Path:
    base = os.environ.get("APPDATA")
    d = Path(base) / "Nemo" if base else Path.home() / ".nemo"
    d.mkdir(parents=True, exist_ok=True)
    return d


class NemoApp:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.dir = data_dir()
        self.settings_path = self.dir / "settings.json"
        self.settings = Settings.load(self.settings_path)
        self.session_path = self.settings.session_path(self.dir)
        self.journal_path = self.dir / "journal.csv"
        self.dict_path = self.dir / "dictionary.txt"
        if not self.dict_path.exists():
            self.dict_path.write_text(
                "# Словарь Немо: по одной фразе в строке — она будет скрываться всегда.\n"
                "# Например, названия ваших клиентов, проектов, внутренние коды.\n",
                encoding="utf-8",
            )
        self.ner = NatashaNER()
        self.hint_var = tk.BooleanVar(value=True)
        self.status_var = tk.StringVar(value="Загружаю модель распознавания имён…")
        self.session = self._open_session()

        self._build_style()
        self._build_ui()
        self._refresh_table()
        threading.Thread(target=self._load_ner, daemon=True).start()

    # ------------------------------------------------------------------ вид
    def _build_style(self):
        r = self.root
        r.title(f"{APP_NAME} {VERSION} — ваши данные остаются у вас")
        self._set_icon()
        r.geometry("1180x760")
        r.minsize(900, 560)
        r.configure(bg=BG)
        st = ttk.Style(r)
        st.theme_use("clam")
        base = ("Segoe UI", 10)
        st.configure(".", background=BG, foreground=FG, font=base, fieldbackground=PANEL)
        st.configure("TFrame", background=BG)
        st.configure("Panel.TFrame", background=PANEL)
        st.configure("TLabel", background=BG, foreground=FG)
        st.configure("Muted.TLabel", foreground=MUTED)
        st.configure("Title.TLabel", font=("Segoe UI Semibold", 20), foreground=ACCENT)
        st.configure("Cap.TLabel", font=("Segoe UI Semibold", 10), foreground=MUTED)
        st.configure("TButton", background=PANEL, foreground=FG, borderwidth=0, padding=(12, 6))
        st.map("TButton", background=[("active", "#22313f")])
        st.configure("Accent.TButton", background=ACCENT, foreground="#05201d",
                     font=("Segoe UI Semibold", 10), padding=(14, 7))
        st.map("Accent.TButton", background=[("active", "#3cc9b8")])
        st.configure("TCheckbutton", background=BG, foreground=FG)
        st.map("TCheckbutton", background=[("active", BG)])
        st.configure("TNotebook", background=BG, borderwidth=0)
        st.configure("TNotebook.Tab", background=PANEL, foreground=MUTED, padding=(16, 7))
        st.map("TNotebook.Tab", background=[("selected", BG)], foreground=[("selected", ACCENT)])
        st.configure("Treeview", background=PANEL, fieldbackground=PANEL, foreground=FG,
                     rowheight=24, borderwidth=0)
        st.configure("Treeview.Heading", background=BG, foreground=MUTED,
                     font=("Segoe UI Semibold", 9))

    def _text(self, parent) -> ScrolledText:
        t = ScrolledText(parent, wrap="word", undo=True, font=("Segoe UI", 10),
                         bg=PANEL, fg=FG, insertbackground=FG, relief="flat",
                         padx=10, pady=8, selectbackground="#2d4f6c", borderwidth=0)
        t.tag_configure("token", background=TOKEN_BG, foreground="#9ff3e6")
        t.tag_configure("restored", background="#3a3320", foreground="#ffe7a3")
        t.tag_configure("suspect", background="#4a1f1f", foreground="#ffb4ad", underline=True)
        return t

    def _build_ui(self):
        top = ttk.Frame(self.root, padding=(16, 12, 16, 4))
        top.pack(fill="x")
        ttk.Label(top, text="◖ Немо", style="Title.TLabel").pack(side="left")
        ttk.Label(top, text="  прячет ФИО, реквизиты и контакты перед отправкой в нейросеть",
                  style="Muted.TLabel").pack(side="left", pady=(8, 0))

        bar = ttk.Frame(self.root, padding=(16, 4))
        bar.pack(fill="x")
        ttk.Button(bar, text="Открыть файл…", command=self.open_file).pack(side="left")
        ttk.Button(bar, text="Словарь…", command=self.edit_dictionary).pack(side="left", padx=6)
        ttk.Button(bar, text="Новый сеанс", command=self.new_session).pack(side="left")
        ttk.Button(bar, text="Настройки…", command=self.edit_settings).pack(side="left", padx=6)
        ttk.Button(bar, text="О программе", command=self.about).pack(side="right")
        ttk.Checkbutton(bar, text="Добавлять подсказку для нейросети",
                        variable=self.hint_var).pack(side="left", padx=16)

        nb = ttk.Notebook(self.root)
        nb.pack(fill="both", expand=True, padx=16, pady=8)
        self.nb = nb

        # --- вкладка 1: скрыть
        t1 = ttk.Frame(nb, padding=8)
        nb.add(t1, text="① Скрыть")
        panes = ttk.PanedWindow(t1, orient="horizontal")
        panes.pack(fill="both", expand=True)
        left, right = ttk.Frame(panes), ttk.Frame(panes)
        panes.add(left, weight=1)
        panes.add(right, weight=1)
        ttk.Label(left, text="ИСХОДНЫЙ ТЕКСТ — вставьте документ или письмо",
                  style="Cap.TLabel").pack(anchor="w", pady=(0, 4))
        self.src = self._text(left)
        self.src.pack(fill="both", expand=True, padx=(0, 6))
        ttk.Label(right, text="ТЕКСТ ДЛЯ НЕЙРОСЕТИ — данные заменены метками",
                  style="Cap.TLabel").pack(anchor="w", pady=(0, 4))
        self.masked = self._text(right)
        self.masked.pack(fill="both", expand=True, padx=(6, 0))

        b1 = ttk.Frame(t1)
        b1.pack(fill="x", pady=(8, 0))
        ttk.Button(b1, text="Вставить из буфера",
                   command=lambda: self._paste(self.src)).pack(side="left")
        ttk.Button(b1, text="Скрыть выделенное", command=self.hide_selection).pack(side="left", padx=6)
        ttk.Button(b1, text="Очистить",
                   command=lambda: [self._set(w, "") for w in (self.src, self.masked)]).pack(side="left")
        ttk.Button(b1, text="Скопировать для нейросети", style="Accent.TButton",
                   command=self.copy_masked).pack(side="right")
        ttk.Button(b1, text="Скрыть данные  →  (Ctrl+Enter)", style="Accent.TButton",
                   command=self.anonymize).pack(side="right", padx=6)

        # --- вкладка 2: вернуть
        t2 = ttk.Frame(nb, padding=8)
        nb.add(t2, text="② Вернуть")
        panes2 = ttk.PanedWindow(t2, orient="horizontal")
        panes2.pack(fill="both", expand=True)
        l2, r2 = ttk.Frame(panes2), ttk.Frame(panes2)
        panes2.add(l2, weight=1)
        panes2.add(r2, weight=1)
        ttk.Label(l2, text="ОТВЕТ НЕЙРОСЕТИ — вставьте сюда",
                  style="Cap.TLabel").pack(anchor="w", pady=(0, 4))
        self.answer = self._text(l2)
        self.answer.pack(fill="both", expand=True, padx=(0, 6))
        ttk.Label(r2, text="РЕЗУЛЬТАТ — с настоящими данными",
                  style="Cap.TLabel").pack(anchor="w", pady=(0, 4))
        self.result = self._text(r2)
        self.result.pack(fill="both", expand=True, padx=(6, 0))

        b2 = ttk.Frame(t2)
        b2.pack(fill="x", pady=(8, 0))
        ttk.Button(b2, text="Вставить из буфера",
                   command=lambda: (self._paste(self.answer), self.restore())).pack(side="left")
        ttk.Button(b2, text="Очистить",
                   command=lambda: [self._set(w, "") for w in (self.answer, self.result)]).pack(side="left", padx=6)
        ttk.Button(b2, text="Скопировать результат", style="Accent.TButton",
                   command=self.copy_result).pack(side="right")
        ttk.Button(b2, text="Вернуть данные  →", style="Accent.TButton",
                   command=self.restore).pack(side="right", padx=6)

        # --- вкладка 3: таблица меток
        t3 = ttk.Frame(nb, padding=8)
        nb.add(t3, text="Метки сеанса")
        cols = ("token", "kind", "value", "variants")
        tv = ttk.Treeview(t3, columns=cols, show="headings")
        for c, title, w in (("token", "Метка", 160), ("kind", "Тип", 140),
                            ("value", "Подставится обратно", 320), ("variants", "Как встречалось", 420)):
            tv.heading(c, text=title)
            tv.column(c, width=w, anchor="w")
        tv.pack(fill="both", expand=True)
        self.table = tv
        self.store_var = tk.StringVar(value=self._store_note())
        ttk.Label(t3, textvariable=self.store_var, style="Muted.TLabel").pack(anchor="w", pady=(6, 0))

        status = ttk.Frame(self.root, padding=(16, 2, 16, 8))
        status.pack(fill="x")
        ttk.Label(status, textvariable=self.status_var, style="Muted.TLabel").pack(side="left")
        ttk.Label(status, text=f"v{VERSION} · локально, без интернета",
                  style="Muted.TLabel").pack(side="right")

        self.root.bind("<Control-Return>", lambda e: self.anonymize())

    # ------------------------------------------------------------------ логика
    def _load_ner(self):
        ok = self.ner.load()
        msg = ("Готово. Имена, организации и адреса распознаются." if ok else
               "Модель имён не загрузилась — работают только шаблоны (ИНН, телефоны, счета…).")
        self.root.after(0, self.status_var.set, msg)

    def _custom_words(self) -> list[str]:
        try:
            lines = self.dict_path.read_text(encoding="utf-8").splitlines()
        except OSError:
            return []
        return [l.strip() for l in lines if l.strip() and not l.lstrip().startswith("#")]

    def _set(self, widget: ScrolledText, text: str):
        widget.delete("1.0", "end")
        widget.insert("1.0", text)

    def _highlight(self, widget: ScrolledText, tag: str, spans: list[tuple[int, int]]):
        widget.tag_remove(tag, "1.0", "end")
        for a, b in spans:
            widget.tag_add(tag, f"1.0+{a}c", f"1.0+{b}c")

    def _paste(self, widget: ScrolledText):
        try:
            self._set(widget, self.root.clipboard_get())
        except tk.TclError:
            pass

    def _copy(self, text: str, what: str):
        self.root.clipboard_clear()
        self.root.clipboard_append(text)
        self.status_var.set(f"Скопировано: {what}.")

    def anonymize(self):
        text = self.src.get("1.0", "end-1c")
        if not text.strip():
            self.status_var.set("Вставьте текст слева.")
            return
        ner = self.ner if self.ner.ready else None
        masked, ents = self.session.anonymize(text, ner=ner, custom_words=self._custom_words(),
                                              optional=set(self.settings.optional_kinds))
        self._set(self.masked, masked)
        self._highlight(self.masked, "token",
                        [(m.start(), m.end()) for m in RE_TOKEN.finditer(masked)])
        self._save_session()
        self._journal("скрытие", [e.kind for e in ents])
        self._refresh_table()
        note = "" if ner else " (модель имён ещё не готова — скрыты только шаблоны)"
        self.status_var.set(f"Скрыто фрагментов: {len(ents)}.{note} Проверьте текст справа перед отправкой.")
        return masked

    def hide_selection(self):
        try:
            sel = self.src.get("sel.first", "sel.last").strip()
        except tk.TclError:
            self.status_var.set("Выделите слово или фразу в исходном тексте.")
            return
        if len(sel) < 2:
            return
        if sel not in self.session.manual:
            self.session.manual.append(sel)
        self.anonymize()

    def copy_masked(self):
        text = self.masked.get("1.0", "end-1c")
        if not text.strip():
            text = self.anonymize() or ""
        if self.hint_var.get() and text:
            text = AI_HINT + text
        self._copy(text, "текст для нейросети")
        self.nb.select(1)

    def restore(self):
        text = self.answer.get("1.0", "end-1c")
        out, n, missing = self.session.restore(text, ner=self.ner if self.ner.ready else None)
        self._set(self.result, out)
        self._highlight(self.result, "restored", self.session.last_spans)
        self._highlight(self.result, "suspect", self.session.last_suspect)
        self._journal("возврат", [it.kind for it in self._restored_items(text)])
        msg = f"Возвращено значений: {n}."
        if self.session.last_suspect:
            msg += (f" Подчёркнуто ФИО: {len(self.session.last_suspect)}. "
                    "Склонение не сошлось с исходным, проверьте.")
        if missing:
            msg += f" Не нашлось в сеансе: {', '.join(sorted(set(missing))[:5])}."
        self.status_var.set(msg)

    def copy_result(self):
        self._copy(self.result.get("1.0", "end-1c"), "результат")

    def _refresh_table(self):
        self.table.delete(*self.table.get_children())
        for it in self.session.items.values():
            self.table.insert("", "end", values=(
                it.token, KIND_NAMES.get(it.kind, it.kind), it.value, " | ".join(it.variants)))

    def new_session(self):
        if self.session.items and not messagebox.askyesno(
                APP_NAME, "Начать новый сеанс? Старые метки забудутся, и вернуть по ним данные "
                          "в старых ответах нейросети будет нельзя."):
            return
        self.session = Session()
        Session.wipe(self.session_path)
        for w in (self.src, self.masked, self.answer, self.result):
            self._set(w, "")
        self._refresh_table()
        self.status_var.set("Новый сеанс начат.")

    def open_file(self):
        path = filedialog.askopenfilename(
            title="Открыть документ",
            filetypes=[("Документы", "*.docx *.txt *.md *.csv"), ("Все файлы", "*.*")])
        if not path:
            return
        try:
            self._set(self.src, read_text_file(path))
        except Exception as e:
            messagebox.showerror(APP_NAME, f"Не удалось открыть файл:\n{e}")
            return
        self.nb.select(0)
        if Path(path).resolve().parent == self.session_path.parent.resolve():
            messagebox.showwarning(APP_NAME, "Документ лежит в той же папке, что и таблица меток. "
                                   "Ключ лучше хранить отдельно от документов — "
                                   "папку таблицы можно сменить в «Настройках».")
        self.anonymize()

    def _set_icon(self):
        base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
        try:
            if sys.platform == "win32" and (base / "assets" / "nemo.ico").exists():
                self.root.iconbitmap(default=str(base / "assets" / "nemo.ico"))
            elif (base / "assets" / "nemo.png").exists():
                self._icon_img = tk.PhotoImage(file=str(base / "assets" / "nemo.png")).subsample(16, 16)
                self.root.iconphoto(True, self._icon_img)
        except Exception:
            pass

    # ------------------------------------------------------------------ сеанс и настройки
    def _open_session(self) -> Session:
        """Загружает сеанс с учётом настроек; переносит старый незашифрованный session.json."""
        legacy = self.dir / "session.json"
        if legacy.exists():
            old = Session.load(legacy)
            if self.settings.keep_session and old.items and not self.session_path.exists():
                old.save(self.session_path)
            Session.wipe(legacy)
        if not self.settings.keep_session:
            Session.wipe(self.session_path)
            return Session()
        s = Session.load(self.session_path)
        ttl = self.settings.session_ttl_days
        if s.items and ttl and s.age_days() > ttl:
            Session.wipe(self.session_path)
            self.status_var.set(f"Сеанс старше {ttl} дн. очищен автоматически.")
            return Session()
        return s

    def _save_session(self):
        if self.settings.keep_session:
            try:
                self.session.save(self.session_path)
            except OSError as e:
                messagebox.showerror(APP_NAME, f"Не удалось сохранить таблицу меток:\n{e}")

    def _store_note(self) -> str:
        if not self.settings.keep_session:
            return "Таблица меток только в памяти: при закрытии Немо она исчезнет."
        how = "зашифрована ключом вашей учётной записи Windows" if vault.available() else "без шифрования"
        ttl = self.settings.session_ttl_days
        tail = f", очищается через {ttl} дн." if ttl else ""
        return f"Таблица меток: {self.session_path} — {how}{tail}"

    def _restored_items(self, text: str):
        out = []
        for m in RE_TOKEN.finditer(text):
            found = self.session._lookup(m.group("l1") or m.group("l2"), m.group("n1") or m.group("n2"))
            if found:
                out.append(found[0])
        return out

    def _journal(self, action: str, kinds: list[str]):
        if self.settings.journal and kinds:
            try:
                journal_write(self.journal_path, action, kinds)
            except OSError:
                pass

    def edit_settings(self):
        win = tk.Toplevel(self.root)
        win.title("Настройки Немо")
        win.configure(bg=BG)
        win.resizable(False, False)
        box = ttk.Frame(win, padding=20)
        box.pack(fill="both")
        st = self.settings

        ttk.Label(box, text="ДОПОЛНИТЕЛЬНО СКРЫВАТЬ", style="Cap.TLabel").pack(anchor="w")
        v_date = tk.BooleanVar(value="DATE" in st.optional_kinds)
        v_money = tk.BooleanVar(value="MONEY" in st.optional_kinds)
        ttk.Checkbutton(box, text="Даты (05.03.2026, «5» марта 2026 г.)", variable=v_date).pack(anchor="w")
        ttk.Checkbutton(box, text="Суммы (1 250 000 руб., сумма прописью)", variable=v_money).pack(anchor="w")
        ttk.Label(box, style="Muted.TLabel", justify="left", text=(
            "Даты и суммы вместе с контекстом могут указать на человека. Но если нейросеть\n"
            "должна считать сроки или проверять суммы, без них она этого не сделает.")
                  ).pack(anchor="w", pady=(2, 12))

        ttk.Label(box, text="ТАБЛИЦА МЕТОК (КЛЮЧ)", style="Cap.TLabel").pack(anchor="w")
        v_keep = tk.BooleanVar(value=st.keep_session)
        ttk.Checkbutton(box, text="Сохранять между запусками (зашифрованной)",
                        variable=v_keep).pack(anchor="w")
        row = ttk.Frame(box)
        row.pack(anchor="w", pady=4)
        ttk.Label(row, text="Очищать, если сеанс старше (дней, 0 — никогда):").pack(side="left")
        v_ttl = tk.StringVar(value=str(st.session_ttl_days))
        ttk.Spinbox(row, from_=0, to=365, width=5, textvariable=v_ttl).pack(side="left", padx=6)
        v_dir = tk.StringVar(value=st.session_dir)
        row2 = ttk.Frame(box)
        row2.pack(anchor="w", fill="x", pady=4)
        ttk.Label(row2, text="Папка:").pack(side="left")
        ttk.Label(row2, textvariable=v_dir, style="Muted.TLabel", width=46).pack(side="left", padx=6)

        def pick():
            d = filedialog.askdirectory(title="Папка для таблицы меток")
            if d:
                v_dir.set(d)

        ttk.Button(row2, text="Выбрать…", command=pick).pack(side="left")
        ttk.Button(row2, text="По умолчанию", command=lambda: v_dir.set("")).pack(side="left", padx=4)
        ttk.Label(box, style="Muted.TLabel", justify="left", text=(
            "Пусто — папка Немо в профиле Windows. Ключ лучше хранить отдельно от документов,\n"
            "например на отдельном или зашифрованном диске.")).pack(anchor="w", pady=(0, 12))

        ttk.Label(box, text="ЖУРНАЛ", style="Cap.TLabel").pack(anchor="w")
        v_journal = tk.BooleanVar(value=st.journal)
        ttk.Checkbutton(box, text="Вести журнал операций (время, пользователь, сколько и чего скрыто —\n"
                                  "без самих данных)", variable=v_journal).pack(anchor="w")
        ttk.Label(box, text=str(self.journal_path), style="Muted.TLabel").pack(anchor="w", pady=(0, 12))

        def save():
            try:
                ttl = max(0, int(v_ttl.get()))
            except ValueError:
                ttl = st.session_ttl_days
            old_path = self.session_path
            st.optional_kinds = [k for k, v in (("DATE", v_date), ("MONEY", v_money)) if v.get()]
            st.keep_session = v_keep.get()
            st.session_ttl_days = ttl
            st.session_dir = v_dir.get()
            st.journal = v_journal.get()
            st.save(self.settings_path)
            self.session_path = st.session_path(self.dir)
            if self.session_path != old_path or not st.keep_session:
                Session.wipe(old_path)
            self._save_session()
            self.store_var.set(self._store_note())
            self.status_var.set("Настройки сохранены.")
            win.destroy()

        ttk.Button(box, text="Сохранить", style="Accent.TButton", command=save).pack(anchor="e")

    def about(self):
        win = tk.Toplevel(self.root)
        win.title(f"О программе {APP_NAME}")
        win.configure(bg=BG)
        win.resizable(False, False)
        box = ttk.Frame(win, padding=24)
        box.pack()
        ttk.Label(box, text=f"◖ {APP_NAME} {VERSION}", style="Title.TLabel").pack(anchor="w")
        ttk.Label(box, justify="left", text=(
            "Прячет ФИО, организации, адреса, реквизиты и контакты\n"
            "перед отправкой текста в нейросеть и возвращает их в ответ —\n"
            "с нужным падежом.\n\n"
            "Всё работает на этом компьютере, без интернета.\n"
            f"Таблица меток: {self._store_note()}\n\n"
            "Немо заменяет данные метками (метод введения идентификаторов).\n"
            "Это снижает риск, но текст с метками по закону остаётся\n"
            "персональными данными: даты, суммы и контекст могут указать\n"
            "на человека. Перед отправкой проверьте правую панель.\n\n"
            f"По вопросам продукта для компаний: {CONTACT_EMAIL}\n"
            "Лицензия AGPL-3.0."),
            style="Muted.TLabel").pack(anchor="w", pady=(8, 12))
        row = ttk.Frame(box)
        row.pack(anchor="w")
        ttk.Button(row, text="Написать о версии для компании",
                   command=lambda: webbrowser.open(
                       f"mailto:{CONTACT_EMAIL}?subject={quote('Немо для компании')}")
                   ).pack(side="left")
        ttk.Button(row, text="Исходный код на GitHub",
                   command=lambda: webbrowser.open(REPO_URL)).pack(side="left", padx=6)

    def edit_dictionary(self):
        win = tk.Toplevel(self.root)
        win.title("Словарь Немо")
        win.geometry("560x460")
        win.configure(bg=BG)
        ttk.Label(win, text="Фразы, которые скрываются всегда (по одной в строке):",
                  padding=(12, 10, 12, 4)).pack(anchor="w")
        t = self._text(win)
        t.pack(fill="both", expand=True, padx=12)
        t.insert("1.0", self.dict_path.read_text(encoding="utf-8"))

        def save():
            self.dict_path.write_text(t.get("1.0", "end-1c"), encoding="utf-8")
            self.status_var.set("Словарь сохранён.")
            win.destroy()

        ttk.Button(win, text="Сохранить", style="Accent.TButton", command=save).pack(pady=10)


def _fix_frozen_paths():
    """В собранном .exe pymorphy2 не видит словари через entry points — подсказываем путь."""
    base = getattr(sys, "_MEIPASS", None)
    if base:
        dicts = Path(base) / "pymorphy2_dicts_ru" / "data"
        if dicts.exists():
            os.environ.setdefault("PYMORPHY2_DICT_PATH", str(dicts))


def selftest() -> int:
    """python app.py --selftest — проверка без окна (удобно после сборки)."""
    lines = []

    def out(*a):
        lines.append(" ".join(str(x) for x in a))
        print(*a)

    ner = NatashaNER()
    ok = ner.load()
    out("Модель имён:", "OK" if ok else f"НЕ ЗАГРУЖЕНА {ner.error}")
    s = Session()
    text = ("ООО «Ромашка» (ИНН 7707083893) в лице директора Иванова Ивана Петровича, "
            "тел. +7 912 345-67-89, г. Пермь, ул. Ленина, д. 50.")
    masked, _ = s.anonymize(text, ner=ner if ok else None)
    out("Скрыто:  ", masked)
    out("Обратно: ", s.restore(masked, ner=ner if ok else None)[0])
    secret = "Иванов Иван Петрович".encode("utf-8")
    try:
        sealed = vault.seal(secret)
        enc_ok = vault.unseal(sealed) == secret and (secret not in sealed)
        out("Шифрование таблицы:", ("DPAPI" if vault.is_sealed(sealed) else "нет (не Windows)"),
            "OK" if enc_ok else "ОШИБКА")
    except Exception as e:
        enc_ok = False
        out("Шифрование таблицы: ОШИБКА", e)
    ok = ok and enc_ok
    log = data_dir() / "selftest.log"
    log.write_text("\n".join(lines), encoding="utf-8")
    print("Лог:", log)
    return 0 if ok else 1


def _utf8_console():
    """Консоль Windows по умолчанию в cp1252/cp866 — русский текст падает с UnicodeEncodeError."""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:  # None в оконной сборке или старый поток
            pass


def main():
    _utf8_console()
    _fix_frozen_paths()
    if "--selftest" in sys.argv:
        sys.exit(selftest())
    if sys.platform == "win32":
        try:  # чёткие шрифты на экранах с масштабированием
            import ctypes
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:
            pass
    root = tk.Tk()
    NemoApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
