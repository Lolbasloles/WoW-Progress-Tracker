"""Windows desktop viewer for WoWProgressTracker SavedVariables and Blizzard Character Media."""

from __future__ import annotations

import ctypes
import os
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from typing import Any, Optional

from PIL import Image, ImageDraw, ImageTk

from blizzard_api import CharacterMediaClient, MediaResult, load_config, save_config
from lua_parser import LuaParseError, find_saved_variables_files, parse_wow_saved_variables

# Enable crisp DPI scaling on Windows
try:
    ctypes.windll.shcore.SetProcessDpiAwareness(1)
except Exception:
    pass

BG_DARK = "#0d1117"
BG_PANEL = "#161b22"
BG_CARD = "#1c222b"
BG_INPUT = "#0b0f14"
BORDER_COLOR = "#30363d"
TEXT_PRIMARY = "#e6edf3"
TEXT_MUTED = "#8b949e"
ACCENT_GOLD = "#f0b90b"
ACCENT_BLUE = "#58a6ff"
ACCENT_GREEN = "#3fb950"
ACCENT_RED = "#f85149"

CLASS_COLORS = {
    "DEATHKNIGHT": "#C41E3A",
    "DEMONHUNTER": "#A330C9",
    "DRUID": "#FF7C0A",
    "EVOKER": "#33937F",
    "HUNTER": "#AAD372",
    "MAGE": "#3FC7EB",
    "MONK": "#00FF98",
    "PALADIN": "#F48CBA",
    "PRIEST": "#FFFFFF",
    "ROGUE": "#FFF468",
    "SHAMAN": "#0070DD",
    "WARLOCK": "#8788EE",
    "WARRIOR": "#C69B6D",
}

QUALITY_NAMES = {
    0: "Pobre",
    1: "Común",
    2: "Poco común",
    3: "Raro",
    4: "Épico",
    5: "Legendario",
    6: "Artefacto",
    7: "Reliquia",
}

QUALITY_COLORS = {
    0: "#9d9d9d",
    1: "#ffffff",
    2: "#1eff00",
    3: "#4ea3ff",
    4: "#c678ff",
    5: "#ff8000",
    6: "#e6cc80",
    7: "#00ccff",
}

REACTION_NAMES = {
    1: "Odiado",
    2: "Hostil",
    3: "Adverso",
    4: "Neutral",
    5: "Amistoso",
    6: "Honorable",
    7: "Venerado",
    8: "Exaltado",
}


def fmt_gold(amount: Any) -> str:
    try:
        return f"{int(amount):,}".replace(",", ".") + " g"
    except Exception:
        return "0 g"


def fmt_int(amount: Any) -> str:
    try:
        return f"{int(amount):,}".replace(",", ".")
    except Exception:
        return "0"


def parse_csv_set(raw: Any) -> set[str]:
    if not isinstance(raw, str) or not raw:
        return set()
    return {part.strip() for part in raw.split(",") if part.strip()}


class WoWProgressApp(tk.Tk):
    """Main desktop application window."""

    def __init__(self) -> None:
        super().__init__()
        self.title("WoW Progress Viewer")
        self.geometry("1340x860")
        self.minsize(1100, 720)
        self.configure(bg=BG_DARK)

        ico_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "app.ico")
        if os.path.exists(ico_path):
            try:
                self.iconbitmap(ico_path)
            except Exception:
                pass

        self.config_data = load_config()
        self.media_client = CharacterMediaClient(self.config_data)
        self.db: dict[str, Any] = {}
        self.characters: dict[str, dict[str, Any]] = {}
        self.account: dict[str, Any] = {}
        self.selected_char_key: Optional[str] = None
        self._photo_refs: dict[str, ImageTk.PhotoImage] = {}
        self._fetching_all = False

        self._setup_styles()
        self._build_ui()
        self.after(50, self._initial_load)

    def _setup_styles(self) -> None:
        style = ttk.Style(self)
        style.theme_use("clam")

        style.configure(".", background=BG_DARK, foreground=TEXT_PRIMARY, font=("Segoe UI", 10))
        style.configure("TFrame", background=BG_DARK)
        style.configure("Panel.TFrame", background=BG_PANEL)
        style.configure("Card.TFrame", background=BG_CARD)

        style.configure("TLabel", background=BG_DARK, foreground=TEXT_PRIMARY, font=("Segoe UI", 10))
        style.configure("Panel.TLabel", background=BG_PANEL, foreground=TEXT_PRIMARY, font=("Segoe UI", 10))
        style.configure("Card.TLabel", background=BG_CARD, foreground=TEXT_PRIMARY, font=("Segoe UI", 10))
        style.configure("Muted.TLabel", background=BG_CARD, foreground=TEXT_MUTED, font=("Segoe UI", 9))
        style.configure("Title.TLabel", background=BG_PANEL, foreground=ACCENT_GOLD, font=("Segoe UI", 14, "bold"))

        style.configure(
            "Accent.TButton",
            background="#21262d",
            foreground=TEXT_PRIMARY,
            bordercolor=BORDER_COLOR,
            padding=(10, 6),
            font=("Segoe UI", 9, "bold"),
        )
        style.map("Accent.TButton", background=[("active", "#30363d")], foreground=[("active", ACCENT_GOLD)])

        style.configure("TNotebook", background=BG_DARK, borderwidth=0, tabmargins=[2, 4, 2, 0])
        style.configure(
            "TNotebook.Tab",
            background=BG_PANEL,
            foreground=TEXT_MUTED,
            padding=(14, 7),
            font=("Segoe UI", 10, "bold"),
            borderwidth=0,
        )
        style.map(
            "TNotebook.Tab",
            background=[("selected", BG_CARD)],
            foreground=[("selected", ACCENT_GOLD)],
        )

        style.configure(
            "Treeview",
            background=BG_INPUT,
            foreground=TEXT_PRIMARY,
            fieldbackground=BG_INPUT,
            rowheight=26,
            borderwidth=0,
            font=("Segoe UI", 9),
        )
        style.configure(
            "Treeview.Heading",
            background=BG_PANEL,
            foreground=ACCENT_GOLD,
            relief="flat",
            font=("Segoe UI", 9, "bold"),
        )
        style.map("Treeview", background=[("selected", "#264f78")], foreground=[("selected", "#ffffff")])
        style.map("Treeview.Heading", background=[("active", BG_CARD)])

        style.configure(
            "TCombobox",
            fieldbackground=BG_INPUT,
            background=BG_CARD,
            foreground=TEXT_PRIMARY,
            arrowcolor=TEXT_PRIMARY,
        )
        style.map("TCombobox", fieldbackground=[("readonly", BG_INPUT)], foreground=[("readonly", TEXT_PRIMARY)])

    def _build_ui(self) -> None:
        # Top header bar
        header = ttk.Frame(self, style="Panel.TFrame", padding=(14, 10))
        header.pack(fill="x", side="top")

        top_row = ttk.Frame(header, style="Panel.TFrame")
        top_row.pack(fill="x")

        self.title_lbl = ttk.Label(top_row, text="WoW Progress Viewer", style="Title.TLabel")
        self.title_lbl.pack(side="left")

        self.version_lbl = ttk.Label(top_row, text="", style="Panel.TLabel", foreground=TEXT_MUTED)
        self.version_lbl.pack(side="left", padx=(12, 0))

        btn_frame = ttk.Frame(top_row, style="Panel.TFrame")
        btn_frame.pack(side="right")

        ttk.Button(btn_frame, text="Config / API Blizzard", style="Accent.TButton", command=self._open_settings).pack(
            side="right", padx=(6, 0)
        )
        self.fetch_all_btn = ttk.Button(
            btn_frame, text="Descargar fotos", style="Accent.TButton", command=self._fetch_all_images
        )
        self.fetch_all_btn.pack(side="right", padx=(6, 0))
        ttk.Button(btn_frame, text="Recargar .lua", style="Accent.TButton", command=self.reload_data).pack(
            side="right"
        )

        # KPI cards row
        kpi_row = ttk.Frame(header, style="Panel.TFrame")
        kpi_row.pack(fill="x", pady=(10, 0))

        self.kpi_vars: dict[str, tk.StringVar] = {}
        kpi_specs = [
            ("total_gold", "Oro Total", ACCENT_GOLD),
            ("warband_gold", "Banco Banda Guerrera", "#e2b93b"),
            ("chars_gold", "Oro en Personajes", TEXT_PRIMARY),
            ("mounts", "Monturas", ACCENT_BLUE),
            ("achievements", "Logros", ACCENT_GREEN),
            ("mentors", "Personajes Nv 80 / 90", "#d2a8ff"),
            ("badges", "Distintivos del Tiempo", "#79c0ff"),
        ]
        for key, label, color in kpi_specs:
            card = ttk.Frame(kpi_row, style="Card.TFrame", padding=(10, 6))
            card.pack(side="left", fill="x", expand=True, padx=(0, 8))
            ttk.Label(card, text=label, style="Muted.TLabel").pack(anchor="w")
            var = tk.StringVar(value="—")
            self.kpi_vars[key] = var
            ttk.Label(card, textvariable=var, style="Card.TLabel", foreground=color, font=("Segoe UI", 12, "bold")).pack(
                anchor="w"
            )

        # Main notebook
        self.notebook = ttk.Notebook(self)
        self.notebook.pack(fill="both", expand=True, padx=10, pady=(8, 4))

        self.tab_chars = ttk.Frame(self.notebook)
        self.tab_banks = ttk.Frame(self.notebook)
        self.tab_goals = ttk.Frame(self.notebook)

        self.notebook.add(self.tab_chars, text="  Personajes  ")
        self.notebook.add(self.tab_banks, text="  Oro y Bancos  ")
        self.notebook.add(self.tab_goals, text="  Progreso y Metas  ")

        self._build_chars_tab()
        self._build_banks_tab()
        self._build_goals_tab()

        # Status bar
        self.status_var = tk.StringVar(value="Listo.")
        status_bar = tk.Label(
            self,
            textvariable=self.status_var,
            bg=BG_PANEL,
            fg=TEXT_MUTED,
            anchor="w",
            padx=12,
            pady=4,
            font=("Segoe UI", 9),
        )
        status_bar.pack(fill="x", side="bottom")

    # ------------------------------------------------------------------
    # Tab 1: Characters
    # ------------------------------------------------------------------
    def _build_chars_tab(self) -> None:
        paned = tk.PanedWindow(
            self.tab_chars, orient="horizontal", bg=BG_DARK, sashwidth=6, sashrelief="flat", bd=0
        )
        paned.pack(fill="both", expand=True, padx=4, pady=4)

        # Left pane: filter + character list
        left = ttk.Frame(paned, style="Panel.TFrame", padding=8)
        paned.add(left, minsize=350, width=410)

        ctrl_row = ttk.Frame(left, style="Panel.TFrame")
        ctrl_row.pack(fill="x", pady=(0, 8))

        self.char_search_var = tk.StringVar()
        self.char_search_var.trace_add("write", lambda *_: self._refresh_char_list())
        search_entry = tk.Entry(
            ctrl_row,
            textvariable=self.char_search_var,
            bg=BG_INPUT,
            fg=TEXT_PRIMARY,
            insertbackground=TEXT_PRIMARY,
            relief="flat",
            font=("Segoe UI", 10),
        )
        search_entry.pack(side="left", fill="x", expand=True, ipady=4, padx=(0, 6))

        self.sort_var = tk.StringVar(value="Nivel ↓")
        sort_box = ttk.Combobox(
            ctrl_row,
            textvariable=self.sort_var,
            values=["Nivel ↓", "ilvl ↓", "Oro ↓", "Nombre A-Z", "Reino"],
            state="readonly",
            width=12,
        )
        sort_box.pack(side="right")
        sort_box.bind("<<ComboboxSelected>>", lambda *_: self._refresh_char_list())

        tree_wrap = ttk.Frame(left, style="Panel.TFrame")
        tree_wrap.pack(fill="both", expand=True)

        cols = ("name", "level", "ilvl", "gold", "realm")
        self.char_tree = ttk.Treeview(tree_wrap, columns=cols, show="headings", selectmode="browse")
        self.char_tree.heading("name", text="Personaje")
        self.char_tree.heading("level", text="Nv")
        self.char_tree.heading("ilvl", text="ilvl")
        self.char_tree.heading("gold", text="Oro")
        self.char_tree.heading("realm", text="Reino")

        self.char_tree.column("name", width=125, anchor="w")
        self.char_tree.column("level", width=42, anchor="center")
        self.char_tree.column("ilvl", width=54, anchor="center")
        self.char_tree.column("gold", width=72, anchor="e")
        self.char_tree.column("realm", width=95, anchor="w")

        for cls_key, color in CLASS_COLORS.items():
            self.char_tree.tag_configure(cls_key, foreground=color)

        vsb = ttk.Scrollbar(tree_wrap, orient="vertical", command=self.char_tree.yview)
        self.char_tree.configure(yscrollcommand=vsb.set)
        self.char_tree.pack(side="left", fill="both", expand=True)
        vsb.pack(side="right", fill="y")

        self.char_tree.bind("<<TreeviewSelect>>", self._on_char_selected)

        # Right pane: hero card + details notebook
        right = ttk.Frame(paned, style="TFrame", padding=(8, 0, 4, 4))
        paned.add(right, minsize=560)

        hero = ttk.Frame(right, style="Card.TFrame", padding=12)
        hero.pack(fill="x", pady=(0, 8))

        # Character image box
        img_box = ttk.Frame(hero, style="Card.TFrame")
        img_box.pack(side="left", padx=(0, 16))

        self.char_img_label = tk.Label(
            img_box,
            bg=BG_INPUT,
            fg=TEXT_MUTED,
            text="Sin imagen",
            width=185,
            height=220,
            compound="center",
            font=("Segoe UI", 9),
        )
        # Keep fixed pixel frame around image label
        img_holder = tk.Frame(img_box, bg=BG_INPUT, width=190, height=225, highlightbackground=BORDER_COLOR, highlightthickness=1)
        img_holder.pack_propagate(False)
        img_holder.pack()
        self.char_img_label = tk.Label(img_holder, bg=BG_INPUT, fg=TEXT_MUTED, text="Selecciona un\npersonaje", font=("Segoe UI", 9))
        self.char_img_label.pack(fill="both", expand=True)

        img_ctrl = ttk.Frame(img_box, style="Card.TFrame")
        img_ctrl.pack(fill="x", pady=(6, 0))
        self.img_source_var = tk.StringVar(value="")
        ttk.Label(img_ctrl, textvariable=self.img_source_var, style="Muted.TLabel").pack(side="left")
        ttk.Button(img_ctrl, text="Actualizar foto", style="Accent.TButton", command=self._refresh_selected_image).pack(
            side="right"
        )

        # Hero metadata
        meta = ttk.Frame(hero, style="Card.TFrame")
        meta.pack(side="left", fill="both", expand=True)

        self.hero_name_var = tk.StringVar(value="Selecciona un personaje")
        self.hero_name_lbl = ttk.Label(
            meta, textvariable=self.hero_name_var, style="Card.TLabel", font=("Segoe UI", 18, "bold")
        )
        self.hero_name_lbl.pack(anchor="w")

        self.hero_sub_var = tk.StringVar(value="")
        ttk.Label(meta, textvariable=self.hero_sub_var, style="Card.TLabel", foreground=TEXT_MUTED, font=("Segoe UI", 11)).pack(
            anchor="w", pady=(2, 10)
        )

        grid = ttk.Frame(meta, style="Card.TFrame")
        grid.pack(fill="x")
        self.detail_vars: dict[str, tk.StringVar] = {}
        detail_fields = [
            ("gold", "Oro"),
            ("ilvl", "Nivel de objeto"),
            ("zone", "Ubicación"),
            ("warmode", "Modo Guerra"),
            ("xp", "Experiencia / Descanso"),
            ("quests", "Misiones completadas"),
            ("updated", "Último escaneo"),
        ]
        for idx, (k, title) in enumerate(detail_fields):
            r, c = divmod(idx, 2)
            cell = ttk.Frame(grid, style="Card.TFrame", padding=(0, 3, 14, 3))
            cell.grid(row=r, column=c, sticky="w")
            ttk.Label(cell, text=f"{title}:", style="Muted.TLabel").pack(anchor="w")
            v = tk.StringVar(value="—")
            self.detail_vars[k] = v
            ttk.Label(cell, textvariable=v, style="Card.TLabel", font=("Segoe UI", 10, "bold")).pack(anchor="w")

        # Details sub-notebook
        self.detail_nb = ttk.Notebook(right)
        self.detail_nb.pack(fill="both", expand=True)

        self.sub_profs = ttk.Frame(self.detail_nb, padding=6)
        self.sub_reps = ttk.Frame(self.detail_nb, padding=6)
        self.sub_quests = ttk.Frame(self.detail_nb, padding=6)
        self.sub_curr_bank = ttk.Frame(self.detail_nb, padding=6)

        self.detail_nb.add(self.sub_profs, text="Profesiones y Concentración")
        self.detail_nb.add(self.sub_reps, text="Reputaciones")
        self.detail_nb.add(self.sub_quests, text="Misiones y Estancias")
        self.detail_nb.add(self.sub_curr_bank, text="Monedas y Banco")

        self._build_subtabs()

    def _make_tree(self, parent: tk.Widget, columns: list[tuple[str, str, int, str]]) -> ttk.Treeview:
        wrap = ttk.Frame(parent)
        wrap.pack(fill="both", expand=True)
        col_ids = [c[0] for c in columns]
        tree = ttk.Treeview(wrap, columns=col_ids, show="headings")
        for cid, label, width, anchor in columns:
            tree.heading(cid, text=label)
            tree.column(cid, width=width, anchor=anchor)
        vsb = ttk.Scrollbar(wrap, orient="vertical", command=tree.yview)
        tree.configure(yscrollcommand=vsb.set)
        tree.pack(side="left", fill="both", expand=True)
        vsb.pack(side="right", fill="y")
        return tree

    def _build_subtabs(self) -> None:
        # Professions
        ttk.Label(self.sub_profs, text="Profesiones principales", foreground=ACCENT_GOLD, font=("Segoe UI", 10, "bold")).pack(
            anchor="w", pady=(0, 4)
        )
        p_wrap = ttk.Frame(self.sub_profs, height=130)
        p_wrap.pack(fill="x", pady=(0, 8))
        p_wrap.pack_propagate(False)
        self.prof_primary_tree = self._make_tree(
            p_wrap,
            [("name", "Profesión", 240, "w"), ("skill", "Nivel", 120, "center"), ("id", "SkillLine ID", 100, "center")],
        )

        ttk.Label(
            self.sub_profs,
            text="Ramas por expansión y Concentración",
            foreground=ACCENT_GOLD,
            font=("Segoe UI", 10, "bold"),
        ).pack(anchor="w", pady=(4, 4))
        self.prof_lines_tree = self._make_tree(
            self.sub_profs,
            [
                ("name", "Especialización / Expansión", 280, "w"),
                ("skill", "Habilidad", 120, "center"),
                ("conc", "Concentración", 140, "center"),
            ],
        )

        # Reputations
        rep_top = ttk.Frame(self.sub_reps)
        rep_top.pack(fill="x", pady=(0, 6))
        ttk.Label(rep_top, text="Filtrar reputación:").pack(side="left", padx=(0, 8))
        self.rep_filter_var = tk.StringVar()
        self.rep_filter_var.trace_add("write", lambda *_: self._populate_reps())
        tk.Entry(
            rep_top,
            textvariable=self.rep_filter_var,
            bg=BG_INPUT,
            fg=TEXT_PRIMARY,
            insertbackground=TEXT_PRIMARY,
            relief="flat",
        ).pack(side="left", fill="x", expand=True, ipady=3)

        self.rep_tree = self._make_tree(
            self.sub_reps,
            [
                ("name", "Facción", 280, "w"),
                ("standing", "Nivel / Renombre", 140, "center"),
                ("progress", "Progreso", 150, "center"),
                ("id", "ID", 70, "center"),
            ],
        )

        # Quests & Saved Instances
        self.bop_char_var = tk.StringVar(value="Balance of Power: —")
        ttk.Label(self.sub_quests, textvariable=self.bop_char_var, foreground=ACCENT_GOLD, font=("Segoe UI", 10, "bold")).pack(
            anchor="w", pady=(0, 6)
        )
        ttk.Label(self.sub_quests, text="Bloqueos semanales de bandas / mazmorras:", foreground=TEXT_MUTED).pack(anchor="w")
        inst_wrap = ttk.Frame(self.sub_quests, height=110)
        inst_wrap.pack(fill="x", pady=(2, 8))
        inst_wrap.pack_propagate(False)
        self.inst_tree = self._make_tree(
            inst_wrap,
            [
                ("name", "Estancia", 240, "w"),
                ("diff", "Dificultad", 120, "center"),
                ("prog", "Jefes", 90, "center"),
                ("status", "Estado", 110, "center"),
            ],
        )

        ttk.Label(self.sub_quests, text="Misiones activas:", foreground=TEXT_MUTED).pack(anchor="w")
        self.quest_tree = self._make_tree(
            self.sub_quests,
            [("id", "ID", 80, "center"), ("title", "Misión", 350, "w"), ("status", "Estado", 110, "center")],
        )

        # Currencies & Personal Bank
        split = tk.PanedWindow(self.sub_curr_bank, orient="horizontal", bg=BG_DARK, sashwidth=6, bd=0)
        split.pack(fill="both", expand=True)

        c_frame = ttk.Frame(split, padding=(0, 0, 4, 0))
        b_frame = ttk.Frame(split, padding=(4, 0, 0, 0))
        split.add(c_frame, minsize=280)
        split.add(b_frame, minsize=300)

        ttk.Label(c_frame, text="Monedas (saldo > 0)", foreground=ACCENT_GOLD, font=("Segoe UI", 10, "bold")).pack(
            anchor="w", pady=(0, 4)
        )
        self.curr_tree = self._make_tree(
            c_frame,
            [("name", "Moneda", 210, "w"), ("qty", "Cantidad", 90, "e"), ("max", "Máx", 80, "e")],
        )

        self.bank_header_var = tk.StringVar(value="Banco personal")
        ttk.Label(b_frame, textvariable=self.bank_header_var, foreground=ACCENT_GOLD, font=("Segoe UI", 10, "bold")).pack(
            anchor="w", pady=(0, 4)
        )
        self.char_bank_tree = self._make_tree(
            b_frame,
            [("name", "Objeto", 230, "w"), ("count", "Cant.", 65, "e"), ("quality", "Calidad", 95, "center")],
        )
        for q, col in QUALITY_COLORS.items():
            self.char_bank_tree.tag_configure(f"q{q}", foreground=col)

    # ------------------------------------------------------------------
    # Tab 2: Gold & Global Bank Search
    # ------------------------------------------------------------------
    def _build_banks_tab(self) -> None:
        paned = tk.PanedWindow(self.tab_banks, orient="horizontal", bg=BG_DARK, sashwidth=6, bd=0)
        paned.pack(fill="both", expand=True, padx=6, pady=6)

        left = ttk.Frame(paned, style="Panel.TFrame", padding=8)
        right = ttk.Frame(paned, style="Panel.TFrame", padding=8)
        paned.add(left, minsize=380, width=450)
        paned.add(right, minsize=500)

        ttk.Label(left, text="Desglose de Oro (Cuenta + Personajes)", style="Title.TLabel").pack(anchor="w", pady=(0, 8))
        self.gold_tree = self._make_tree(
            left,
            [
                ("entity", "Origen", 170, "w"),
                ("realm", "Reino", 105, "w"),
                ("faction", "Facción", 80, "center"),
                ("gold", "Oro", 90, "e"),
            ],
        )

        ttk.Label(right, text="Buscador Global de Bancos (Personal + Banda Guerrera)", style="Title.TLabel").pack(
            anchor="w", pady=(0, 6)
        )
        search_row = ttk.Frame(right, style="Panel.TFrame")
        search_row.pack(fill="x", pady=(0, 8))
        ttk.Label(search_row, text="Buscar objeto:", style="Panel.TLabel").pack(side="left", padx=(0, 8))
        self.bank_search_var = tk.StringVar()
        self.bank_search_var.trace_add("write", lambda *_: self._populate_global_bank())
        tk.Entry(
            search_row,
            textvariable=self.bank_search_var,
            bg=BG_INPUT,
            fg=TEXT_PRIMARY,
            insertbackground=TEXT_PRIMARY,
            relief="flat",
            font=("Segoe UI", 10),
        ).pack(side="left", fill="x", expand=True, ipady=4)

        self.global_bank_tree = self._make_tree(
            right,
            [
                ("name", "Objeto", 260, "w"),
                ("count", "Cantidad", 80, "e"),
                ("owner", "Ubicación", 180, "w"),
                ("quality", "Calidad", 95, "center"),
                ("id", "Item ID", 80, "center"),
            ],
        )
        for q, col in QUALITY_COLORS.items():
            self.global_bank_tree.tag_configure(f"q{q}", foreground=col)

    # ------------------------------------------------------------------
    # Tab 3: Progress & Goals
    # ------------------------------------------------------------------
    def _build_goals_tab(self) -> None:
        container = ttk.Frame(self.tab_goals, padding=10)
        container.pack(fill="both", expand=True)

        self.goals_text = tk.Text(
            container,
            bg=BG_PANEL,
            fg=TEXT_PRIMARY,
            insertbackground=TEXT_PRIMARY,
            relief="flat",
            font=("Consolas", 10),
            padx=14,
            pady=12,
            wrap="word",
        )
        self.goals_text.pack(fill="both", expand=True)
        self.goals_text.tag_configure("h1", foreground=ACCENT_GOLD, font=("Segoe UI", 13, "bold"))
        self.goals_text.tag_configure("ok", foreground=ACCENT_GREEN, font=("Consolas", 10, "bold"))
        self.goals_text.tag_configure("warn", foreground="#d29922", font=("Consolas", 10, "bold"))
        self.goals_text.tag_configure("muted", foreground=TEXT_MUTED)
        self.goals_text.configure(state="disabled")

    # ------------------------------------------------------------------
    # Data Loading & UI Population
    # ------------------------------------------------------------------
    def _initial_load(self) -> None:
        saved_path = self.config_data.get("saved_vars_path", "").strip()
        if not saved_path or not os.path.exists(saved_path):
            detected = find_saved_variables_files()
            if detected:
                saved_path = detected[0]
                self.config_data["saved_vars_path"] = saved_path
                save_config(self.config_data)

        if saved_path and os.path.exists(saved_path):
            self.reload_data()
        else:
            self.status_var.set("No se encontró WoWProgressTracker.lua. Pulsa 'Config / API Blizzard' para seleccionarlo.")
            self._open_settings()

    def reload_data(self) -> None:
        path = self.config_data.get("saved_vars_path", "").strip()
        if not path or not os.path.exists(path):
            messagebox.showwarning("Archivo no encontrado", "Selecciona un archivo WoWProgressTracker.lua válido.")
            return
        try:
            self.db = parse_wow_saved_variables(path)
        except (OSError, LuaParseError) as exc:
            messagebox.showerror("Error leyendo SavedVariables", str(exc))
            return

        chars = self.db.get("characters")
        self.characters = chars if isinstance(chars, dict) else {}
        acc = self.db.get("account")
        self.account = acc if isinstance(acc, dict) else {}

        self._update_header_kpis()
        self._refresh_char_list()
        self._populate_gold_and_banks()
        self._populate_goals()

        last_upd = self.account.get("lastUpdated", "—")
        self.status_var.set(f"Cargado: {path} · {len(self.characters)} personajes · Última cuenta: {last_upd}")

    def _update_header_kpis(self) -> None:
        ver = self.account.get("gameVersion", "?")
        build = self.account.get("gameBuild", "?")
        self.version_lbl.configure(text=f"Retail {ver} (build {build})")

        chars_gold = sum(int((c.get("basic") or {}).get("gold", 0) or 0) for c in self.characters.values())
        wb_gold = int(self.account.get("warbandGold", 0) or 0)
        total_gold = chars_gold + wb_gold

        lv80_plus = sum(1 for c in self.characters.values() if int((c.get("basic") or {}).get("level", 0) or 0) >= 80)
        lv90 = sum(1 for c in self.characters.values() if int((c.get("basic") or {}).get("level", 0) or 0) >= 90)

        badges_total = 0
        for cdata in self.characters.values():
            currs = cdata.get("currencies") or []
            if isinstance(currs, list):
                for cur in currs:
                    if isinstance(cur, dict) and cur.get("currencyID") == 1166:
                        badges_total += int(cur.get("quantity", 0) or 0)

        self.kpi_vars["total_gold"].set(fmt_gold(total_gold))
        self.kpi_vars["warband_gold"].set(fmt_gold(wb_gold))
        self.kpi_vars["chars_gold"].set(fmt_gold(chars_gold))
        self.kpi_vars["mounts"].set(fmt_int(self.account.get("mountsCollected", 0)))
        self.kpi_vars["achievements"].set(fmt_int(self.account.get("completedAchievementsCount", 0)))
        self.kpi_vars["mentors"].set(f"{lv80_plus} al 80+  |  {lv90} al 90")
        self.kpi_vars["badges"].set(fmt_int(badges_total))

    def _refresh_char_list(self) -> None:
        query = self.char_search_var.get().strip().lower()
        sort_mode = self.sort_var.get()

        items: list[tuple[str, dict[str, Any]]] = []
        for k, v in self.characters.items():
            basic = v.get("basic") or {}
            text = f"{k} {basic.get('class', '')} {basic.get('race', '')} {basic.get('faction', '')}".lower()
            if query and query not in text:
                continue
            items.append((k, v))

        if sort_mode == "Nivel ↓":
            items.sort(key=lambda kv: (int((kv[1].get("basic") or {}).get("level", 0) or 0), float((kv[1].get("basic") or {}).get("ilvlAvg", 0) or 0)), reverse=True)
        elif sort_mode == "ilvl ↓":
            items.sort(key=lambda kv: float((kv[1].get("basic") or {}).get("ilvlAvg", 0) or 0), reverse=True)
        elif sort_mode == "Oro ↓":
            items.sort(key=lambda kv: int((kv[1].get("basic") or {}).get("gold", 0) or 0), reverse=True)
        elif sort_mode == "Reino":
            items.sort(key=lambda kv: ((kv[1].get("basic") or {}).get("realm", ""), kv[0]))
        else:
            items.sort(key=lambda kv: kv[0])

        self.char_tree.delete(*self.char_tree.get_children())
        for k, v in items:
            basic = v.get("basic") or {}
            cls_file = basic.get("classFile", "")
            tags = (cls_file,) if cls_file in CLASS_COLORS else ()
            self.char_tree.insert(
                "",
                "end",
                iid=k,
                values=(
                    basic.get("name", k),
                    basic.get("level", 0),
                    f"{float(basic.get('ilvlAvg', 0) or 0):.1f}",
                    fmt_gold(basic.get("gold", 0)),
                    basic.get("realm", ""),
                ),
                tags=tags,
            )

        if items:
            target = self.selected_char_key if self.selected_char_key in dict(items) else items[0][0]
            self.char_tree.selection_set(target)
            self.char_tree.focus(target)
            self._show_character(target)

    def _on_char_selected(self, _event: Any = None) -> None:
        sel = self.char_tree.selection()
        if sel:
            self._show_character(sel[0])

    def _show_character(self, char_key: str) -> None:
        self.selected_char_key = char_key
        cdata = self.characters.get(char_key, {})
        basic = cdata.get("basic") or {}
        cls_file = basic.get("classFile", "")
        cls_color = CLASS_COLORS.get(cls_file, TEXT_PRIMARY)

        self.hero_name_var.set(char_key)
        self.hero_name_lbl.configure(foreground=cls_color)
        faction = "Alianza" if basic.get("faction") == "Alliance" else "Horda"
        self.hero_sub_var.set(f"Nivel {basic.get('level', 0)} · {basic.get('race', '')} · {basic.get('class', '')} · {faction}")

        self.detail_vars["gold"].set(fmt_gold(basic.get("gold", 0)))
        self.detail_vars["ilvl"].set(f"{basic.get('ilvlAvg', 0)} (equipado {basic.get('ilvlEquipped', 0)})")
        zone = basic.get("zone") or "—"
        subz = basic.get("subZone") or ""
        self.detail_vars["zone"].set(f"{zone} ({subz})" if subz else zone)
        self.detail_vars["warmode"].set("Activado (+15 %)" if basic.get("warMode") else "Desactivado")
        self.detail_vars["xp"].set(f"{fmt_int(basic.get('xp', 0))} / {fmt_int(basic.get('xpMax', 0))}  (Descanso: {fmt_int(basic.get('restedXP', 0))})")
        quests = cdata.get("quests") or {}
        self.detail_vars["quests"].set(fmt_int(quests.get("completedCount", 0)))
        self.detail_vars["updated"].set(basic.get("lastUpdated", "—"))

        self._populate_professions(cdata)
        self._populate_reps()
        self._populate_quests_and_instances(cdata)
        self._populate_currencies_and_bank(cdata)
        self._load_character_image(basic.get("realm", ""), basic.get("name", ""), cls_file, force_refresh=False)

    def _populate_professions(self, cdata: dict[str, Any]) -> None:
        self.prof_primary_tree.delete(*self.prof_primary_tree.get_children())
        self.prof_lines_tree.delete(*self.prof_lines_tree.get_children())

        profs = cdata.get("professions") or {}
        primary = profs.get("primary") or []
        if isinstance(primary, list):
            for p in primary:
                if isinstance(p, dict):
                    self.prof_primary_tree.insert(
                        "",
                        "end",
                        values=(p.get("name", ""), f"{p.get('skillLevel', 0)} / {p.get('maxSkillLevel', 0)}", p.get("skillLineID", "")),
                    )

        lines = profs.get("skillLines") or []
        if isinstance(lines, list):
            for sl in lines:
                if isinstance(sl, dict):
                    conc = "—"
                    if sl.get("concentrationMax"):
                        conc = f"{sl.get('concentration', 0)} / {sl.get('concentrationMax', 0)}"
                    self.prof_lines_tree.insert(
                        "",
                        "end",
                        values=(
                            sl.get("professionName", ""),
                            f"{sl.get('skillLevel', 0)} / {sl.get('maxSkillLevel', 0)}",
                            conc,
                        ),
                    )

    def _populate_reps(self) -> None:
        self.rep_tree.delete(*self.rep_tree.get_children())
        if not self.selected_char_key:
            return
        cdata = self.characters.get(self.selected_char_key, {})
        reps = cdata.get("reputations") or []
        filt = self.rep_filter_var.get().strip().lower()
        if not isinstance(reps, list):
            return

        # Prioritize key Legion BoP & Renown factions at top when no filter
        priority_ids = {1900, 1948, 1859}
        sorted_reps = sorted(
            [r for r in reps if isinstance(r, dict)],
            key=lambda r: (0 if r.get("factionID") in priority_ids else 1, -(int(r.get("renownLevel") or 0)), r.get("name", "")),
        )

        for r in sorted_reps:
            name = r.get("name", "")
            if filt and filt not in name.lower():
                continue
            renown = r.get("renownLevel")
            if renown:
                standing = f"Renombre {renown}"
                prog = f"{r.get('currentStanding', 0)} / {r.get('nextThreshold', 0)}"
            else:
                react = r.get("reaction", 4)
                standing = REACTION_NAMES.get(react, str(react))
                bottom = int(r.get("atBottom") or 0)
                cur = int(r.get("currentStanding") or 0) - bottom
                nxt = int(r.get("nextThreshold") or 0) - bottom
                prog = f"{cur} / {nxt}" if nxt > 0 else "Máximo"
            self.rep_tree.insert("", "end", values=(name, standing, prog, r.get("factionID", "")))

    def _populate_quests_and_instances(self, cdata: dict[str, Any]) -> None:
        self.inst_tree.delete(*self.inst_tree.get_children())
        self.quest_tree.delete(*self.quest_tree.get_children())

        quests = cdata.get("quests") or {}
        bop = quests.get("balanceOfPower") or {}
        comp_ids = parse_csv_set(quests.get("completedIDs", ""))
        azsuna_done = "42756" in comp_ids
        p_within = "Sí" if bop.get("powerWithinCompleted") else "No"
        b_final = "Sí" if bop.get("finalQuestCompleted") else "No"
        az_str = "Sí" if azsuna_done else "No"
        self.bop_char_var.set(
            f"Balance of Power → Azsuna (42756): {az_str}  |  El poder interior (43496): {p_within}  |  Final (43533): {b_final}"
        )

        insts = cdata.get("savedInstances") or []
        if isinstance(insts, list):
            for inst in insts:
                if isinstance(inst, dict):
                    state = "Ampliada" if inst.get("extended") else ("Bloqueada" if inst.get("locked") else "Libre")
                    self.inst_tree.insert(
                        "",
                        "end",
                        values=(
                            inst.get("name", ""),
                            inst.get("difficultyName", ""),
                            inst.get("progress", ""),
                            state,
                        ),
                    )

        active = quests.get("active") or []
        if isinstance(active, list):
            for q in active:
                if isinstance(q, dict):
                    st = "Completada" if q.get("isComplete") else "En curso"
                    self.quest_tree.insert("", "end", values=(q.get("questID", ""), q.get("title", ""), st))

    def _populate_currencies_and_bank(self, cdata: dict[str, Any]) -> None:
        self.curr_tree.delete(*self.curr_tree.get_children())
        self.char_bank_tree.delete(*self.char_bank_tree.get_children())

        currs = cdata.get("currencies") or []
        if isinstance(currs, list):
            for cur in sorted([c for c in currs if isinstance(c, dict)], key=lambda c: c.get("quantity", 0), reverse=True):
                mx = cur.get("maxQuantity") or "—"
                self.curr_tree.insert("", "end", values=(cur.get("name", ""), fmt_int(cur.get("quantity", 0)), fmt_int(mx) if mx != "—" else "—"))

        bank = cdata.get("bank") or {}
        items = bank.get("items") or []
        upd = bank.get("lastUpdated", "No escaneado (abre el banco en el juego)")
        self.bank_header_var.set(f"Banco personal ({len(items) if isinstance(items, list) else 0} objetos) · {upd}")
        if isinstance(items, list):
            for it in items:
                if isinstance(it, dict):
                    q = int(it.get("quality", 1) or 1)
                    self.char_bank_tree.insert(
                        "",
                        "end",
                        values=(it.get("name", ""), fmt_int(it.get("count", 1)), QUALITY_NAMES.get(q, str(q))),
                        tags=(f"q{q}",),
                    )

    def _populate_gold_and_banks(self) -> None:
        self.gold_tree.delete(*self.gold_tree.get_children())
        wb_gold = int(self.account.get("warbandGold", 0) or 0)
        self.gold_tree.insert("", "end", values=("Banco de Banda Guerrera", "Cuenta", "Todas", fmt_gold(wb_gold)))

        sorted_chars = sorted(
            self.characters.items(),
            key=lambda kv: int((kv[1].get("basic") or {}).get("gold", 0) or 0),
            reverse=True,
        )
        for k, v in sorted_chars:
            b = v.get("basic") or {}
            fac = "Alianza" if b.get("faction") == "Alliance" else "Horda"
            self.gold_tree.insert("", "end", values=(b.get("name", k), b.get("realm", ""), fac, fmt_gold(b.get("gold", 0))))

        self._populate_global_bank()

    def _populate_global_bank(self) -> None:
        self.global_bank_tree.delete(*self.global_bank_tree.get_children())
        query = self.bank_search_var.get().strip().lower()

        rows: list[tuple[str, int, str, int, Any]] = []
        wb = (self.account.get("warbandBank") or {}).get("items") or []
        if isinstance(wb, list):
            for it in wb:
                if isinstance(it, dict):
                    rows.append((it.get("name", ""), int(it.get("count", 1) or 1), "Banco Banda Guerrera", int(it.get("quality", 1) or 1), it.get("itemID", "")))

        for k, v in self.characters.items():
            items = (v.get("bank") or {}).get("items") or []
            if isinstance(items, list):
                for it in items:
                    if isinstance(it, dict):
                        rows.append((it.get("name", ""), int(it.get("count", 1) or 1), k, int(it.get("quality", 1) or 1), it.get("itemID", "")))

        rows.sort(key=lambda r: r[1], reverse=True)
        for name, count, owner, qual, item_id in rows:
            if query and query not in f"{name} {owner} {item_id}".lower():
                continue
            self.global_bank_tree.insert(
                "",
                "end",
                values=(name, fmt_int(count), owner, QUALITY_NAMES.get(qual, str(qual)), item_id),
                tags=(f"q{qual}",),
            )

    def _populate_goals(self) -> None:
        self.goals_text.configure(state="normal")
        self.goals_text.delete("1.0", "end")

        ach_ids = parse_csv_set(self.account.get("completedAchievementsIDs", ""))
        lv80 = [k for k, v in self.characters.items() if int((v.get("basic") or {}).get("level", 0) or 0) >= 80]
        lv90 = [k for k, v in self.characters.items() if int((v.get("basic") or {}).get("level", 0) or 0) >= 90]

        def add(text: str, tag: Optional[str] = None) -> None:
            if tag:
                self.goals_text.insert("end", text, tag)
            else:
                self.goals_text.insert("end", text)

        add("1. Mentores de Banda Guerrera (+25 % XP)\n", "h1")
        add(f"  • Personajes al 80+: {len(lv80)} / 5  -> ", None)
        add("COMPLETADO\n" if len(lv80) >= 5 else "PENDIENTE\n", "ok" if len(lv80) >= 5 else "warn")
        add(f"  • Personajes al 90 : {len(lv90)} / 5  -> ", None)
        add("COMPLETADO\n\n" if len(lv90) >= 5 else "EN PROCESO\n\n", "ok" if len(lv90) >= 5 else "warn")

        add("2. Equilibrio de Poder (Balance of Power)\n", "h1")
        checks = [
            ("Logro 10994 (Una campaña gloriosa - Sede de Clase)", "10994" in ach_ids),
            ("Logro 11162 (Maestro de piedra angular M+ -> tinte M+)", "11162" in ach_ids),
            ("Logro 11788 (Monstruosidades desatadas -> tinte Jefes Mundo)", "11788" in ach_ids),
            ("Logro 11163 (Gloria del héroe de Legion -> tinte Mazmorras)", "11163" in ach_ids),
            ("Logro 10459 / BoP cuenta (Mejorando la historia)", bool(self.account.get("improvingOnHistory")) or "10459" in ach_ids),
        ]
        for label, done in checks:
            add(f"  • {label}: ")
            add("COMPLETADO\n" if done else "PENDIENTE\n", "ok" if done else "warn")

        # Shared Legion BoP reputations from first character that has them
        for fid, fname, req_react, req_label in [
            (1900, "Corte de Farondis", 6, "Honorable"),
            (1859, "Los Caídos de la Noche", 7, "Venerado"),
            (1948, "Valarjar", 7, "Venerado"),
        ]:
            rep_entry = None
            for v in self.characters.values():
                for r in v.get("reputations") or []:
                    if isinstance(r, dict) and r.get("factionID") == fid:
                        rep_entry = r
                        break
                if rep_entry:
                    break
            if rep_entry:
                react = int(rep_entry.get("reaction") or 4)
                rname = REACTION_NAMES.get(react, str(react))
                ok = react >= req_react
                add(f"  • Reputación {fname} (pide {req_label}): {rname} ({rep_entry.get('currentStanding', 0)}/{rep_entry.get('nextThreshold', 0)}) -> ")
                add("CUMPLE\n" if ok else "FALTA SUBIR\n", "ok" if ok else "warn")

        add("\n3. Distintivos del Tiempo por Personaje (Warbound)\n", "h1")
        total_badges = 0
        for k, v in sorted(self.characters.items()):
            for cur in v.get("currencies") or []:
                if isinstance(cur, dict) and cur.get("currencyID") == 1166 and int(cur.get("quantity", 0) or 0) > 0:
                    qty = int(cur["quantity"])
                    total_badges += qty
                    add(f"  • {k:<24} {fmt_int(qty)}\n")
        add(f"  TOTAL DISPONIBLE EN CUENTA: {fmt_int(total_badges)} Distintivos\n", "ok")

        self.goals_text.configure(state="disabled")

    # ------------------------------------------------------------------
    # Character Image Rendering & Background Fetch
    # ------------------------------------------------------------------
    def _draw_placeholder_image(self, char_name: str, cls_file: str) -> ImageTk.PhotoImage:
        w, h = 186, 220
        img = Image.new("RGBA", (w, h), (15, 19, 26, 255))
        draw = ImageDraw.Draw(img)
        hex_col = CLASS_COLORS.get(cls_file, "#8b949e").lstrip("#")
        rgb = tuple(int(hex_col[i : i + 2], 16) for i in (0, 2, 4))
        draw.ellipse((43, 35, 143, 135), outline=rgb, width=4, fill=(28, 34, 43, 255))
        initials = (char_name[:2] or "?").upper()
        draw.text((w // 2, 85), initials, fill=rgb, anchor="mm")
        draw.text((w // 2, 165), "Sin foto en caché", fill=(139, 148, 158), anchor="mm")
        draw.text((w // 2, 185), "Pulsa 'Actualizar foto'", fill=(139, 148, 158), anchor="mm")
        return ImageTk.PhotoImage(img)

    def _display_media_result(self, char_key: str, res: MediaResult, cls_file: str, char_name: str) -> None:
        if self.selected_char_key != char_key:
            return
        img_path = res.render_path or res.avatar_path
        if img_path and os.path.exists(img_path):
            try:
                pil = Image.open(img_path).convert("RGBA")
                pil.thumbnail((186, 220), Image.Resampling.LANCZOS)
                tk_img = ImageTk.PhotoImage(pil)
                self._photo_refs["current_hero"] = tk_img
                self.char_img_label.configure(image=tk_img, text="")
                self.img_source_var.set(res.source or "OK")
                return
            except Exception:
                pass

        placeholder = self._draw_placeholder_image(char_name, cls_file)
        self._photo_refs["current_hero"] = placeholder
        self.char_img_label.configure(image=placeholder, text="")
        self.img_source_var.set(res.error[:32] if res.error else "Sin imagen")

    def _load_character_image(self, realm: str, name: str, cls_file: str, force_refresh: bool = False) -> None:
        char_key = f"{name}-{realm}"
        if not force_refresh:
            cached = self.media_client.get_cached_media(realm, name)
            if cached.render_path or cached.avatar_path:
                self._display_media_result(char_key, cached, cls_file, name)
                return

        placeholder = self._draw_placeholder_image(name, cls_file)
        self._photo_refs["current_hero"] = placeholder
        self.char_img_label.configure(image=placeholder, text="")
        self.img_source_var.set("Cargando foto...")

        def worker() -> None:
            res = self.media_client.fetch_media(realm, name, force_refresh=force_refresh)
            self.after(0, lambda: self._display_media_result(char_key, res, cls_file, name))

        threading.Thread(target=worker, daemon=True).start()

    def _refresh_selected_image(self) -> None:
        if not self.selected_char_key:
            return
        basic = (self.characters.get(self.selected_char_key) or {}).get("basic") or {}
        self._load_character_image(
            basic.get("realm", ""), basic.get("name", ""), basic.get("classFile", ""), force_refresh=True
        )

    def _fetch_all_images(self) -> None:
        if self._fetching_all or not self.characters:
            return
        self._fetching_all = True
        self.fetch_all_btn.configure(state="disabled")
        targets = [
            (k, (v.get("basic") or {}).get("realm", ""), (v.get("basic") or {}).get("name", ""), (v.get("basic") or {}).get("classFile", ""))
            for k, v in self.characters.items()
        ]

        def worker() -> None:
            ok_count = 0
            for idx, (ckey, realm, name, cls_file) in enumerate(targets, start=1):
                self.after(0, lambda i=idx, n=ckey: self.status_var.set(f"Descargando fotos ({i}/{len(targets)}): {n}..."))
                res = self.media_client.fetch_media(realm, name, force_refresh=True)
                if res.render_path or res.avatar_path:
                    ok_count += 1
                    if self.selected_char_key == ckey:
                        self.after(0, lambda ck=ckey, r=res, cf=cls_file, nm=name: self._display_media_result(ck, r, cf, nm))
            self.after(0, lambda: self._finish_fetch_all(ok_count, len(targets)))

        threading.Thread(target=worker, daemon=True).start()

    def _finish_fetch_all(self, ok_count: int, total: int) -> None:
        self._fetching_all = False
        self.fetch_all_btn.configure(state="normal")
        self.status_var.set(f"Descarga completada: {ok_count}/{total} personajes con imagen.")

    # ------------------------------------------------------------------
    # Settings / Blizzard API Dialog
    # ------------------------------------------------------------------
    def _open_settings(self) -> None:
        win = tk.Toplevel(self)
        win.title("Configuración y API de Blizzard")
        win.geometry("620x470")
        win.configure(bg=BG_PANEL)
        win.transient(self)
        win.grab_set()

        frame = ttk.Frame(win, style="Panel.TFrame", padding=16)
        frame.pack(fill="both", expand=True)

        ttk.Label(frame, text="Archivo SavedVariables (WoWProgressTracker.lua)", style="Panel.TLabel", font=("Segoe UI", 10, "bold")).pack(anchor="w")
        path_row = ttk.Frame(frame, style="Panel.TFrame")
        path_row.pack(fill="x", pady=(4, 12))

        path_var = tk.StringVar(value=self.config_data.get("saved_vars_path", ""))
        tk.Entry(path_row, textvariable=path_var, bg=BG_INPUT, fg=TEXT_PRIMARY, insertbackground=TEXT_PRIMARY, relief="flat").pack(
            side="left", fill="x", expand=True, ipady=4, padx=(0, 6)
        )

        def browse() -> None:
            chosen = filedialog.askopenfilename(
                parent=win,
                title="Seleccionar WoWProgressTracker.lua",
                filetypes=[("Lua SavedVariables", "*.lua"), ("Todos", "*.*")],
            )
            if chosen:
                path_var.set(chosen)

        def autodetect() -> None:
            found = find_saved_variables_files()
            if found:
                path_var.set(found[0])
            else:
                messagebox.showinfo("Auto-detección", "No se encontró WoWProgressTracker.lua automáticamente.", parent=win)

        ttk.Button(path_row, text="Buscar...", style="Accent.TButton", command=browse).pack(side="left", padx=(0, 4))
        ttk.Button(path_row, text="Auto", style="Accent.TButton", command=autodetect).pack(side="left")

        ttk.Label(frame, text="API oficial de Blizzard (para fotos de todos tus personajes)", style="Panel.TLabel", foreground=ACCENT_GOLD, font=("Segoe UI", 10, "bold")).pack(anchor="w", pady=(6, 4))

        reg_row = ttk.Frame(frame, style="Panel.TFrame")
        reg_row.pack(fill="x", pady=4)
        ttk.Label(reg_row, text="Región:", style="Panel.TLabel", width=16).pack(side="left")
        reg_var = tk.StringVar(value=self.config_data.get("region", "eu"))
        ttk.Combobox(reg_row, textvariable=reg_var, values=["eu", "us", "kr", "tw"], state="readonly", width=10).pack(side="left")

        cid_row = ttk.Frame(frame, style="Panel.TFrame")
        cid_row.pack(fill="x", pady=4)
        ttk.Label(cid_row, text="Client ID:", style="Panel.TLabel", width=16).pack(side="left")
        cid_var = tk.StringVar(value=self.config_data.get("blizzard_client_id", ""))
        tk.Entry(cid_row, textvariable=cid_var, bg=BG_INPUT, fg=TEXT_PRIMARY, insertbackground=TEXT_PRIMARY, relief="flat").pack(
            side="left", fill="x", expand=True, ipady=4
        )

        sec_row = ttk.Frame(frame, style="Panel.TFrame")
        sec_row.pack(fill="x", pady=4)
        ttk.Label(sec_row, text="Client Secret:", style="Panel.TLabel", width=16).pack(side="left")
        sec_var = tk.StringVar(value=self.config_data.get("blizzard_client_secret", ""))
        tk.Entry(sec_row, textvariable=sec_var, show="*", bg=BG_INPUT, fg=TEXT_PRIMARY, insertbackground=TEXT_PRIMARY, relief="flat").pack(
            side="left", fill="x", expand=True, ipady=4
        )

        help_text = (
            "Cómo obtener credenciales gratis en 1 minuto (opcional; sin ellas usa Raider.IO para Nv 80/90):\n"
            "1. Entra en https://develop.battle.net/access/clients con tu cuenta de Battle.net.\n"
            "2. Pulsa '+ Create Client' (pon cualquier nombre y Redirect URL: http://localhost).\n"
            "3. Copia el Client ID y Client Secret aquí arriba y pulsa 'Probar conexión'.\n"
            "   (Se guardan solo en tu PC en %LOCALAPPDATA%\\WoWProgressApp\\config.json)."
        )
        tk.Label(frame, text=help_text, bg=BG_CARD, fg=TEXT_MUTED, justify="left", anchor="w", padx=10, pady=8, font=("Segoe UI", 9)).pack(
            fill="x", pady=(10, 12)
        )

        btn_row = ttk.Frame(frame, style="Panel.TFrame")
        btn_row.pack(fill="x", side="bottom")

        def test_api() -> None:
            tmp_cfg = {
                "region": reg_var.get().strip(),
                "blizzard_client_id": cid_var.get().strip(),
                "blizzard_client_secret": sec_var.get().strip(),
                "saved_vars_path": path_var.get().strip(),
            }
            tester = CharacterMediaClient(tmp_cfg)
            ok, msg = tester.test_blizzard_credentials()
            if ok:
                messagebox.showinfo("API Blizzard", msg, parent=win)
            else:
                messagebox.showerror("API Blizzard", msg, parent=win)

        def save_and_close() -> None:
            self.config_data = {
                "region": reg_var.get().strip() or "eu",
                "blizzard_client_id": cid_var.get().strip(),
                "blizzard_client_secret": sec_var.get().strip(),
                "saved_vars_path": path_var.get().strip(),
            }
            save_config(self.config_data)
            self.media_client.update_config(self.config_data)
            win.destroy()
            self.reload_data()

        ttk.Button(btn_row, text="Probar conexión API", style="Accent.TButton", command=test_api).pack(side="left")
        ttk.Button(btn_row, text="Cancelar", style="Accent.TButton", command=win.destroy).pack(side="right", padx=(6, 0))
        ttk.Button(btn_row, text="Guardar y recargar", style="Accent.TButton", command=save_and_close).pack(side="right")


if __name__ == "__main__":
    app = WoWProgressApp()
    app.mainloop()
