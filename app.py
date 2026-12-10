import os
import sys
import math
import ctypes
import threading
import subprocess
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
from typing import Optional, List, Dict
from pypdf import PdfReader
from PIL import Image, ImageTk, ImageDraw

# Importação do TkinterDnD2 (mecanismo OLE nativo no Windows)
try:
    from tkinterdnd2 import DND_FILES, TkinterDnD
    HAS_TKINTERDND = True
except ImportError:
    HAS_TKINTERDND = False
    TkinterDnD = None

# Fallback suplementar windnd
try:
    import windnd
    HAS_WINDND = True
except ImportError:
    HAS_WINDND = False

from pdf_core import (
    parse_page_ranges,
    extract_pdf_pages,
    render_page_thumbnail,
    indices_to_range_string
)


def apply_windows_dark_title_bar(root: tk.Tk, bg_hex="#0D1424", text_hex="#F8FAFC"):
    """
    Força a barra de título e a moldura da janela nativa do Windows 10/11 a usarem Dark Mode
    com a cor hexadecimal exata do aplicativo (#0D1424).
    """
    if sys.platform == "win32":
        try:
            root.update_idletasks()
            hwnd = ctypes.windll.user32.GetParent(root.winfo_id())
            if not hwnd:
                hwnd = root.winfo_id()

            # Ativa modo escuro (DWMWA_USE_IMMERSIVE_DARK_MODE = 20 para Win11 / 19 para Win10 20H1+)
            for dark_attr in (20, 19):
                value = ctypes.c_int(1)
                ctypes.windll.dwmapi.DwmSetWindowAttribute(
                    hwnd, dark_attr, ctypes.byref(value), ctypes.sizeof(value)
                )

            def hex_to_bgr(h_str):
                h_str = h_str.lstrip('#')
                r, g, b = int(h_str[0:2], 16), int(h_str[2:4], 16), int(h_str[4:6], 16)
                return (b << 16) | (g << 8) | r

            # Define cor do fundo do título no Windows 11 (DWMWA_CAPTION_COLOR = 35)
            caption_color = ctypes.c_int(hex_to_bgr(bg_hex))
            ctypes.windll.dwmapi.DwmSetWindowAttribute(
                hwnd, 35, ctypes.byref(caption_color), ctypes.sizeof(caption_color)
            )

            # Define cor do texto no Windows 11 (DWMWA_TEXT_COLOR = 36)
            text_color = ctypes.c_int(hex_to_bgr(text_hex))
            ctypes.windll.dwmapi.DwmSetWindowAttribute(
                hwnd, 36, ctypes.byref(text_color), ctypes.sizeof(text_color)
            )

            # Define cor das bordas da janela no Windows 11 (DWMWA_BORDER_COLOR = 34)
            border_color = ctypes.c_int(hex_to_bgr("#1E2A44"))
            ctypes.windll.dwmapi.DwmSetWindowAttribute(
                hwnd, 34, ctypes.byref(border_color), ctypes.sizeof(border_color)
            )
        except Exception as e:
            print(f"Aviso ao aplicar Dark Mode na janela: {e}")


class PDFExtractorApp:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.root.title("Extractor PDF Pro")
        self.root.geometry("1180x760")
        self.root.minsize(1040, 680)

        # Paleta de Cores (Deep Space / Dark Modern Theme baseado na referência)
        self.colors = {
            "bg": "#0B101D",
            "header_bg": "#0D1424",
            "card_bg": "#121A2D",
            "card_border": "#1E2A44",
            "card_hover": "#1A253D",
            "dropzone_bg": "#0E1628",
            "dropzone_border": "#2563EB",
            "accent": "#2563EB",
            "accent_hover": "#1D4ED8",
            "accent_light": "#3B82F6",
            "text": "#F8FAFC",
            "text_muted": "#94A3B8",
            "text_dim": "#64748B",
            "entry_bg": "#090E1A",
            "entry_border": "#1E2A44",
            "success": "#10B981",
            "error": "#EF4444",
            "preset_bg": "#1A243B",
            "preset_hover": "#2563EB",
            "selected_card": "#152443",
            "selected_border": "#2563EB",
            "badge_blue": "#2563EB"
        }

        self.root.configure(bg=self.colors["bg"])

        # Estado da janela
        self.is_maximized = False
        self._x = 0
        self._y = 0

        # Estado da aplicação
        self.pdf_path: Optional[str] = None
        self.total_pages: int = 0
        self.file_size_mb: float = 0.0
        self.parsed_pages: List[int] = []
        self.is_processing: bool = False
        
        # Estado do visualizador principal e galeria
        self.active_page_idx: int = 0  # Página ativa exibida no centro (base 0)
        self.items_per_page: int = 12
        self.thumbnail_cache: Dict[int, ImageTk.PhotoImage] = {}
        self.main_view_cache: Dict[int, ImageTk.PhotoImage] = {}
        self.tile_widgets: Dict[int, Dict] = {}
        self.current_zoom_pct: int = 100

        self.setup_styles()
        self.create_widgets()
        self.setup_keyboard_shortcuts()
        self.setup_drag_and_drop()

    def setup_styles(self):
        style = ttk.Style()
        style.theme_use("clam")

        style.configure(
            "Custom.Horizontal.TProgressbar",
            troughcolor=self.colors["entry_bg"],
            background=self.colors["accent"],
            thickness=8,
            bordercolor=self.colors["card_border"]
        )

    def setup_keyboard_shortcuts(self):
        """Atalhos globais de teclado (Ctrl+O, Ctrl+A, Ctrl+S, Esc)."""
        self.root.bind("<Control-o>", lambda e: self.select_pdf_file())
        self.root.bind("<Control-O>", lambda e: self.select_pdf_file())
        self.root.bind("<Control-a>", lambda e: self.shortcut_select_all(e))
        self.root.bind("<Control-A>", lambda e: self.shortcut_select_all(e))
        self.root.bind("<Control-s>", lambda e: self.shortcut_extract(e))
        self.root.bind("<Control-S>", lambda e: self.shortcut_extract(e))
        self.root.bind("<Escape>", lambda e: self.clear_selection())

    def shortcut_select_all(self, event=None):
        if self.root.focus_get() != self.entry_pages:
            self.preset_all()
            return "break"

    def shortcut_extract(self, event=None):
        if self.btn_extract["state"] == tk.NORMAL:
            self.start_extraction()
            return "break"

    def setup_drag_and_drop(self):
        """Configura os ouvintes de Drag & Drop OLE (TkinterDnD) e WM_DROPFILES (windnd)."""
        dnd_active = False

        if HAS_TKINTERDND:
            try:
                self.root.drop_target_register(DND_FILES)
                self.root.dnd_bind('<<Drop>>', self.on_tkinterdnd_drop)
                if hasattr(self, 'dropzone_frame'):
                    self.dropzone_frame.drop_target_register(DND_FILES)
                    self.dropzone_frame.dnd_bind('<<Drop>>', self.on_tkinterdnd_drop)
                dnd_active = True
            except Exception as e:
                print(f"Aviso TkinterDnD: {e}")

        if HAS_WINDND:
            try:
                windnd.hook_dropfiles(self.root, func=self.on_windnd_drop)
                dnd_active = True
            except Exception as e:
                print(f"Aviso windnd: {e}")

        if not dnd_active:
            print("Drag & Drop não disponível no ambiente.")

    def on_tkinterdnd_drop(self, event):
        if not event.data:
            return
        try:
            files = self.root.tk.splitlist(event.data)
            for item in files:
                path = item.strip('{}').strip('"')
                if os.path.isfile(path) and path.lower().endswith('.pdf'):
                    self.load_pdf_from_path(path)
                    break
        except Exception as e:
            print(f"Erro no drop: {e}")

    def on_windnd_drop(self, files):
        if not files:
            return
        for item in files:
            path = item.decode('utf-8', errors='ignore') if isinstance(item, bytes) else str(item)
            if os.path.isfile(path) and path.lower().endswith('.pdf'):
                self.load_pdf_from_path(path)
                break

    # ------------------- LÓGICA DE MOVER & MAXIMIZAR JANELA -------------------
    def start_move(self, event):
        self._x = event.x
        self._y = event.y

    def do_move(self, event):
        deltax = event.x - self._x
        deltay = event.y - self._y
        x = self.root.winfo_x() + deltax
        y = self.root.winfo_y() + deltay
        self.root.geometry(f"+{x}+{y}")

    def toggle_maximize(self):
        if self.is_maximized:
            self.root.state('normal')
            self.is_maximized = False
            if hasattr(self, 'btn_max'):
                self.btn_max.config(text="□")
        else:
            self.root.state('zoomed')
            self.is_maximized = True
            if hasattr(self, 'btn_max'):
                self.btn_max.config(text="🗗")

    def create_widgets(self):
        # ------------------- 1. BARRA DE CABEÇALHO SUPERIOR (HEADER INTEGRADO) -------------------
        top_bar = tk.Frame(self.root, bg=self.colors["header_bg"], height=52)
        top_bar.pack(fill=tk.X, side=tk.TOP)
        top_bar.pack_propagate(False)

        # Suporte para arrastar janela pelo cabeçalho
        top_bar.bind("<ButtonPress-1>", self.start_move)
        top_bar.bind("<B1-Motion>", self.do_move)

        brand_frame = tk.Frame(top_bar, bg=self.colors["header_bg"], padx=16)
        brand_frame.pack(side=tk.LEFT, fill=tk.Y)
        brand_frame.bind("<ButtonPress-1>", self.start_move)
        brand_frame.bind("<B1-Motion>", self.do_move)

        # Ícone de Documento azul no cabeçalho
        lbl_app_icon = tk.Label(
            brand_frame,
            text="📄",
            font=("Segoe UI Emoji", 15),
            fg=self.colors["accent_light"],
            bg=self.colors["header_bg"]
        )
        lbl_app_icon.pack(side=tk.LEFT, padx=(0, 8))

        lbl_app_title = tk.Label(
            brand_frame,
            text="Extractor",
            font=("Segoe UI", 13, "bold"),
            fg=self.colors["text"],
            bg=self.colors["header_bg"]
        )
        lbl_app_title.pack(side=tk.LEFT)

        lbl_app_title_suffix = tk.Label(
            brand_frame,
            text="PDF Pro",
            font=("Segoe UI", 13, "bold"),
            fg=self.colors["accent_light"],
            bg=self.colors["header_bg"]
        )
        lbl_app_title_suffix.pack(side=tk.LEFT, padx=(4, 16))

        # Divisor vertical
        lbl_sep = tk.Label(
            brand_frame,
            text="|",
            font=("Segoe UI", 12),
            fg=self.colors["card_border"],
            bg=self.colors["header_bg"]
        )
        lbl_sep.pack(side=tk.LEFT, padx=(0, 16))

        lbl_subtitle = tk.Label(
            brand_frame,
            text="Extraia e visualize páginas de qualquer arquivo PDF.",
            font=("Segoe UI", 9),
            fg=self.colors["text_muted"],
            bg=self.colors["header_bg"]
        )
        lbl_subtitle.pack(side=tk.LEFT)

        # Controles do Lado Direito (Configurações ⚙)
        right_header = tk.Frame(top_bar, bg=self.colors["header_bg"])
        right_header.pack(side=tk.RIGHT, fill=tk.Y)

        btn_settings = tk.Button(
            right_header,
            text="⚙",
            font=("Segoe UI Symbol", 12),
            fg=self.colors["text_muted"],
            bg=self.colors["header_bg"],
            activebackground=self.colors["card_bg"],
            activeforeground=self.colors["text"],
            bd=0,
            cursor="hand2",
            padx=12,
            command=self.show_about_dialog
        )
        btn_settings.pack(side=tk.RIGHT, fill=tk.Y)

        # ------------------- 2. BARRA DE STATUS INFERIOR -------------------
        self.status_bar = tk.Frame(self.root, bg=self.colors["header_bg"], height=34, padx=16)
        self.status_bar.pack(fill=tk.X, side=tk.BOTTOM)
        self.status_bar.pack_propagate(False)

        self.lbl_status_indicator = tk.Label(
            self.status_bar,
            text="⚪  Nenhum PDF carregado",
            font=("Segoe UI", 8, "bold"),
            fg=self.colors["text_muted"],
            bg=self.colors["header_bg"]
        )
        self.lbl_status_indicator.pack(side=tk.LEFT, pady=8)

        lbl_shortcuts = tk.Label(
            self.status_bar,
            text="Atalhos:  Ctrl + O Abrir  |  Ctrl + A Selecionar todas  |  Ctrl + S Extrair  |  Esc Cancelar",
            font=("Segoe UI", 8),
            fg=self.colors["text_dim"],
            bg=self.colors["header_bg"]
        )
        lbl_shortcuts.pack(side=tk.RIGHT, pady=8)

        # ------------------- 3. CONTAINER PRINCIPAL (3 PAINÉIS) -------------------
        main_container = tk.Frame(self.root, bg=self.colors["bg"], padx=16, pady=14)
        main_container.pack(fill=tk.BOTH, expand=True)

        # PAINEL ESQUERDO (Controles & Seleção) - Largura Fixa ~330px
        left_panel = tk.Frame(main_container, bg=self.colors["bg"], width=330)
        left_panel.pack(side=tk.LEFT, fill=tk.BOTH, expand=False, padx=(0, 14))
        left_panel.pack_propagate(False)

        # --- A. DROPZONE DE ARQUIVO ---
        self.dropzone_frame = tk.Frame(
            left_panel,
            bg=self.colors["dropzone_bg"],
            highlightbackground=self.colors["dropzone_border"],
            highlightthickness=1,
            padx=16,
            pady=20,
            cursor="hand2"
        )
        self.dropzone_frame.pack(fill=tk.X, pady=(0, 12))
        self.dropzone_frame.bind("<Button-1>", lambda e: self.select_pdf_file())

        lbl_dz_icon = tk.Label(
            self.dropzone_frame,
            text="📄➕",
            font=("Segoe UI Emoji", 26),
            fg=self.colors["accent_light"],
            bg=self.colors["dropzone_bg"],
            cursor="hand2"
        )
        lbl_dz_icon.pack(pady=(0, 4))
        lbl_dz_icon.bind("<Button-1>", lambda e: self.select_pdf_file())

        lbl_dz_title = tk.Label(
            self.dropzone_frame,
            text="Arraste seu PDF aqui",
            font=("Segoe UI", 11, "bold"),
            fg=self.colors["text"],
            bg=self.colors["dropzone_bg"],
            cursor="hand2"
        )
        lbl_dz_title.pack(pady=(0, 2))
        lbl_dz_title.bind("<Button-1>", lambda e: self.select_pdf_file())

        lbl_dz_sub = tk.Label(
            self.dropzone_frame,
            text="ou clique para selecionar um arquivo",
            font=("Segoe UI", 8),
            fg=self.colors["text_muted"],
            bg=self.colors["dropzone_bg"],
            cursor="hand2"
        )
        lbl_dz_sub.pack(pady=(0, 6))
        lbl_dz_sub.bind("<Button-1>", lambda e: self.select_pdf_file())

        lbl_dz_tag = tk.Label(
            self.dropzone_frame,
            text="PDF • Máx. 100 MB",
            font=("Segoe UI", 7, "bold"),
            fg=self.colors["text_dim"],
            bg=self.colors["dropzone_bg"],
            cursor="hand2"
        )
        lbl_dz_tag.pack()
        lbl_dz_tag.bind("<Button-1>", lambda e: self.select_pdf_file())

        # --- B. CARD DO ARQUIVO CARREGADO ---
        self.file_info_card = tk.Frame(
            left_panel,
            bg=self.colors["card_bg"],
            highlightbackground=self.colors["card_border"],
            highlightthickness=1,
            padx=12,
            pady=12
        )
        self.file_info_card.pack(fill=tk.X, pady=(0, 12))

        file_card_inner = tk.Frame(self.file_info_card, bg=self.colors["card_bg"])
        file_card_inner.pack(fill=tk.X)

        # Badge vermelho PDF
        lbl_pdf_badge = tk.Label(
            file_card_inner,
            text="PDF",
            font=("Segoe UI", 8, "bold"),
            fg="#FFFFFF",
            bg="#EF4444",
            padx=6,
            pady=4
        )
        lbl_pdf_badge.pack(side=tk.LEFT, padx=(0, 10))

        file_meta_frame = tk.Frame(file_card_inner, bg=self.colors["card_bg"])
        file_meta_frame.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

        self.lbl_file_name = tk.Label(
            file_meta_frame,
            text="Nenhum arquivo",
            font=("Segoe UI", 9, "bold"),
            fg=self.colors["text"],
            bg=self.colors["card_bg"],
            anchor="w"
        )
        self.lbl_file_name.pack(fill=tk.X)

        self.lbl_file_meta = tk.Label(
            file_meta_frame,
            text="0 páginas • 0 MB",
            font=("Segoe UI", 8),
            fg=self.colors["text_muted"],
            bg=self.colors["card_bg"],
            anchor="w"
        )
        self.lbl_file_meta.pack(fill=tk.X, pady=(2, 0))

        btn_change_pdf = tk.Button(
            file_card_inner,
            text="⇄ Trocar PDF",
            font=("Segoe UI", 8, "bold"),
            fg=self.colors["text"],
            bg=self.colors["preset_bg"],
            activebackground=self.colors["accent"],
            activeforeground="#FFFFFF",
            bd=0,
            padx=8,
            pady=4,
            cursor="hand2",
            command=self.select_pdf_file
        )
        btn_change_pdf.pack(side=tk.RIGHT)

        # --- C. SEÇÃO SELEÇÃO DE PÁGINAS ---
        selection_card = tk.Frame(
            left_panel,
            bg=self.colors["card_bg"],
            highlightbackground=self.colors["card_border"],
            highlightthickness=1,
            padx=14,
            pady=14
        )
        selection_card.pack(fill=tk.X, pady=(0, 12))

        lbl_select_header = tk.Label(
            selection_card,
            text="⛶ Selecionar páginas",
            font=("Segoe UI", 10, "bold"),
            fg=self.colors["text"],
            bg=self.colors["card_bg"],
            anchor="w"
        )
        lbl_select_header.pack(fill=tk.X, pady=(0, 10))

        # Campo de entrada de números de páginas
        entry_box = tk.Frame(
            selection_card,
            bg=self.colors["entry_bg"],
            highlightbackground=self.colors["entry_border"],
            highlightthickness=1
        )
        entry_box.pack(fill=tk.X, pady=(0, 10))

        self.entry_pages = tk.Entry(
            entry_box,
            font=("Consolas", 10),
            bg=self.colors["entry_bg"],
            fg=self.colors["text"],
            insertbackground=self.colors["text"],
            bd=0,
            relief=tk.FLAT
        )
        self.entry_pages.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=8, ipady=6)
        self.entry_pages.bind("<KeyRelease>", self.on_range_typed)

        btn_clear_entry = tk.Button(
            entry_box,
            text="✕",
            font=("Segoe UI", 9, "bold"),
            fg=self.colors["text_muted"],
            bg=self.colors["entry_bg"],
            activebackground=self.colors["entry_bg"],
            activeforeground=self.colors["error"],
            bd=0,
            cursor="hand2",
            padx=8,
            command=self.clear_selection
        )
        btn_clear_entry.pack(side=tk.RIGHT)

        # Chips de presets
        presets_frame = tk.Frame(selection_card, bg=self.colors["card_bg"])
        presets_frame.pack(fill=tk.X, pady=(0, 12))

        presets = [
            ("Todas", self.preset_all),
            ("Pares", self.preset_even),
            ("Ímpares", self.preset_odd),
            ("1ª Metade", self.preset_first_half),
            ("2ª Metade", self.preset_second_half)
        ]

        for text, cmd in presets:
            btn_chip = tk.Button(
                presets_frame,
                text=text,
                font=("Segoe UI", 8),
                fg=self.colors["text"],
                bg=self.colors["preset_bg"],
                activebackground=self.colors["accent"],
                activeforeground="#FFFFFF",
                bd=0,
                padx=6,
                pady=3,
                cursor="hand2",
                command=cmd
            )
            btn_chip.pack(side=tk.LEFT, padx=(0, 4), pady=2)

        # Status da seleção (Contador + Botão Limpar)
        sel_summary_frame = tk.Frame(selection_card, bg=self.colors["card_bg"])
        sel_summary_frame.pack(fill=tk.X)

        self.lbl_selected_count = tk.Label(
            sel_summary_frame,
            text="✔ 0 páginas selecionadas",
            font=("Segoe UI", 8, "bold"),
            fg=self.colors["accent_light"],
            bg=self.colors["card_bg"],
            anchor="w"
        )
        self.lbl_selected_count.pack(side=tk.LEFT)

        btn_clear_all = tk.Button(
            sel_summary_frame,
            text="🗑 Limpar seleção",
            font=("Segoe UI", 8),
            fg=self.colors["text_muted"],
            bg=self.colors["card_bg"],
            activebackground=self.colors["card_bg"],
            activeforeground=self.colors["error"],
            bd=0,
            cursor="hand2",
            command=self.clear_selection
        )
        btn_clear_all.pack(side=tk.RIGHT)

        # --- D. BOTÃO PRINCIPAL DE EXTRAÇÃO ---
        action_area = tk.Frame(left_panel, bg=self.colors["bg"])
        action_area.pack(fill=tk.X, side=tk.BOTTOM, pady=(10, 0))

        self.btn_extract = tk.Button(
            action_area,
            text="⚡ Extrair páginas →",
            font=("Segoe UI", 11, "bold"),
            fg="#FFFFFF",
            bg=self.colors["accent"],
            activebackground=self.colors["accent_hover"],
            activeforeground="#FFFFFF",
            bd=0,
            pady=12,
            cursor="hand2",
            state=tk.DISABLED,
            command=self.start_extraction
        )
        self.btn_extract.pack(fill=tk.X, pady=(0, 6))

        self.progress_bar = ttk.Progressbar(
            action_area,
            style="Custom.Horizontal.TProgressbar",
            orient="horizontal",
            mode="determinate"
        )
        self.progress_bar.pack(fill=tk.X, pady=(0, 4))

        self.lbl_action_status = tk.Label(
            action_area,
            text="Carregue um arquivo PDF para iniciar.",
            font=("Segoe UI", 8),
            fg=self.colors["text_dim"],
            bg=self.colors["bg"],
            anchor="w"
        )
        self.lbl_action_status.pack(fill=tk.X)

        # ------------------- PAINEL CENTRAL (VISUALIZADOR DA PÁGINA ATIVA) -------------------
        center_panel = tk.Frame(
            main_container,
            bg=self.colors["card_bg"],
            highlightbackground=self.colors["card_border"],
            highlightthickness=1,
            padx=14,
            pady=14
        )
        center_panel.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=(0, 14))

        # Cabeçalho do Visualizador Central
        viewer_header = tk.Frame(center_panel, bg=self.colors["card_bg"])
        viewer_header.pack(fill=tk.X, pady=(0, 12))

        lbl_viewer_title = tk.Label(
            viewer_header,
            text="📑 Visualizador de Miniaturas",
            font=("Segoe UI", 10, "bold"),
            fg=self.colors["text"],
            bg=self.colors["card_bg"]
        )
        lbl_viewer_title.pack(side=tk.LEFT)

        # Controles de Navegação Central (< Anterior | 3 de 42 | Próxima > | 100%)
        center_nav_frame = tk.Frame(viewer_header, bg=self.colors["card_bg"])
        center_nav_frame.pack(side=tk.RIGHT)

        self.btn_prev_page = tk.Button(
            center_nav_frame,
            text="‹ Anterior",
            font=("Segoe UI", 8, "bold"),
            fg=self.colors["text"],
            bg=self.colors["preset_bg"],
            activebackground=self.colors["accent"],
            activeforeground="#FFFFFF",
            bd=0,
            padx=8,
            pady=3,
            cursor="hand2",
            state=tk.DISABLED,
            command=self.show_prev_page
        )
        self.btn_prev_page.pack(side=tk.LEFT, padx=3)

        self.lbl_page_indicator = tk.Label(
            center_nav_frame,
            text="0 de 0",
            font=("Consolas", 9, "bold"),
            fg=self.colors["text"],
            bg=self.colors["entry_bg"],
            padx=10,
            pady=3
        )
        self.lbl_page_indicator.pack(side=tk.LEFT, padx=3)

        self.btn_next_page = tk.Button(
            center_nav_frame,
            text="Próxima ›",
            font=("Segoe UI", 8, "bold"),
            fg=self.colors["text"],
            bg=self.colors["preset_bg"],
            activebackground=self.colors["accent"],
            activeforeground="#FFFFFF",
            bd=0,
            padx=8,
            pady=3,
            cursor="hand2",
            state=tk.DISABLED,
            command=self.show_next_page
        )
        self.btn_next_page.pack(side=tk.LEFT, padx=3)

        # Dropdown / Botão Zoom
        self.lbl_zoom = tk.Label(
            center_nav_frame,
            text="🔍 100% ˅",
            font=("Segoe UI", 8, "bold"),
            fg=self.colors["text_muted"],
            bg=self.colors["preset_bg"],
            padx=8,
            pady=3
        )
        self.lbl_zoom.pack(side=tk.LEFT, padx=(8, 0))

        # Área Principal de Exibição do Documento PDF
        self.main_view_container = tk.Frame(
            center_panel,
            bg=self.colors["entry_bg"],
            highlightbackground=self.colors["card_border"],
            highlightthickness=1
        )
        self.main_view_container.pack(fill=tk.BOTH, expand=True)

        self.main_doc_label = tk.Label(
            self.main_view_container,
            text="Nenhum PDF carregado.\nArraste ou selecione um arquivo para visualizar.",
            font=("Segoe UI", 10),
            fg=self.colors["text_muted"],
            bg=self.colors["entry_bg"]
        )
        self.main_doc_label.pack(expand=True)

        # ------------------- PAINEL DIREITO (GALERIA DE MINIATURAS EM GRADE) -------------------
        right_panel = tk.Frame(
            main_container,
            bg=self.colors["card_bg"],
            highlightbackground=self.colors["card_border"],
            highlightthickness=1,
            width=240,
            padx=10,
            pady=10
        )
        right_panel.pack(side=tk.RIGHT, fill=tk.BOTH, expand=False)
        right_panel.pack_propagate(False)

        # Container Rolável para as miniaturas
        self.gallery_canvas = tk.Canvas(
            right_panel,
            bg=self.colors["card_bg"],
            bd=0,
            highlightthickness=0
        )
        self.gallery_scrollbar = ttk.Scrollbar(
            right_panel,
            orient="vertical",
            command=self.gallery_canvas.yview
        )

        self.gallery_inner = tk.Frame(self.gallery_canvas, bg=self.colors["card_bg"])
        self.gallery_inner.bind(
            "<Configure>",
            lambda e: self.gallery_canvas.configure(scrollregion=self.gallery_canvas.bbox("all"))
        )
        self.gallery_canvas.create_window((0, 0), window=self.gallery_inner, anchor="nw")
        self.gallery_canvas.configure(yscrollcommand=self.gallery_scrollbar.set)

        self.gallery_canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        self.gallery_scrollbar.pack(side=tk.RIGHT, fill=tk.Y)

        # Suporte a rolagem com o scroll da roda do mouse
        self.gallery_canvas.bind_all("<MouseWheel>", self._on_mousewheel)

    def _on_mousewheel(self, event):
        if self.pdf_path and self.gallery_canvas.winfo_exists():
            self.gallery_canvas.yview_scroll(int(-1 * (event.delta / 120)), "units")

    # ------------------- LÓGICA DE CARREGAMENTO & NAVEGAÇÃO -------------------

    def select_pdf_file(self):
        file_path = filedialog.askopenfilename(
            title="Selecionar arquivo PDF",
            filetypes=[("Arquivos PDF (*.pdf)", "*.pdf"), ("Todos os arquivos", "*.*")]
        )
        if file_path:
            self.load_pdf_from_path(file_path)

    def load_pdf_from_path(self, file_path: str):
        try:
            reader = PdfReader(file_path)
            self.total_pages = len(reader.pages)
            self.pdf_path = file_path
            self.file_size_mb = os.path.getsize(file_path) / (1024 * 1024)
            file_name = os.path.basename(file_path)

            # Reseta caches e estados
            self.clear_gallery_widgets()
            self.main_view_cache.clear()
            self.active_page_idx = 0

            # Atualiza informações do arquivo nos cards
            self.lbl_file_name.config(text=file_name)
            self.lbl_file_meta.config(text=f"{self.total_pages} páginas • {self.file_size_mb:.1f} MB")

            # Atualiza barra de status
            self.lbl_status_indicator.config(
                text=f"🟢 PDF carregado • {self.total_pages} páginas",
                fg=self.colors["success"]
            )
            self.lbl_action_status.config(
                text="Pronto para extração. Escolha as páginas desejadas.",
                fg=self.colors["text_muted"]
            )

            # Seleciona por padrão todas as páginas
            self.entry_pages.delete(0, tk.END)
            self.entry_pages.insert(0, f"1-{self.total_pages}")
            self.validate_range()

            # Renderiza galeria lateral e página central ativa
            self.render_main_page_viewer(self.active_page_idx)
            self.render_gallery()

        except Exception as e:
            messagebox.showerror("Erro ao Abrir PDF", f"Não foi possível abrir o arquivo PDF:\n{str(e)}")

    def render_main_page_viewer(self, page_idx: int):
        """Renderiza a página atual em alta qualidade no painel central."""
        if not self.pdf_path or self.total_pages == 0:
            return

        self.active_page_idx = max(0, min(page_idx, self.total_pages - 1))
        
        # Atualiza controles de navegação
        self.lbl_page_indicator.config(text=f"{self.active_page_idx + 1} de {self.total_pages}")
        self.btn_prev_page.config(state=tk.NORMAL if self.active_page_idx > 0 else tk.DISABLED)
        self.btn_next_page.config(state=tk.NORMAL if self.active_page_idx < self.total_pages - 1 else tk.DISABLED)

        # Se já estiver em cache, aplica direto
        if self.active_page_idx in self.main_view_cache:
            photo = self.main_view_cache[self.active_page_idx]
            self.main_doc_label.config(image=photo, text="")
            self.main_doc_label.image = photo
            return

        self.main_doc_label.config(image="", text="Carregando visualização...")

        target_path = self.pdf_path
        target_idx = self.active_page_idx

        def load_main_async():
            img = render_page_thumbnail(target_path, target_idx, target_width=440, target_height=600)
            if img:
                draw = ImageDraw.Draw(img)
                tag_text = f"{target_idx + 1} / {self.total_pages}"
                w, h = img.size
                draw.text((w - 55, h - 25), tag_text, fill=(100, 116, 139))
                
                self.root.after(
                    0,
                    lambda: self.apply_main_view_image(target_idx, img, target_path)
                )

        threading.Thread(target=load_main_async, daemon=True).start()

    def apply_main_view_image(self, page_idx: int, img: Image.Image, target_path: str):
        if self.pdf_path != target_path or self.active_page_idx != page_idx:
            return
        try:
            photo = ImageTk.PhotoImage(img, master=self.root)
            self.main_view_cache[page_idx] = photo
            self.main_doc_label.config(image=photo, text="")
            self.main_doc_label.image = photo
        except Exception as e:
            print(f"Erro ao aplicar imagem principal: {e}")

    def show_prev_page(self):
        if self.active_page_idx > 0:
            self.active_page_idx -= 1
            self.render_main_page_viewer(self.active_page_idx)

    def show_next_page(self):
        if self.active_page_idx < self.total_pages - 1:
            self.active_page_idx += 1
            self.render_main_page_viewer(self.active_page_idx)

    # ------------------- GALERIA LATERAL DIREITA DE MINIATURAS -------------------

    def clear_gallery_widgets(self):
        for widget in self.gallery_inner.winfo_children():
            for child in widget.winfo_children():
                if isinstance(child, tk.Label):
                    child.config(image="")
                    child.image = None
            widget.destroy()
        self.tile_widgets.clear()
        self.thumbnail_cache.clear()

    def render_gallery(self):
        if not self.pdf_path or self.total_pages == 0:
            return

        self.clear_gallery_widgets()

        cols = 2
        current_pdf_path = self.pdf_path

        for idx in range(self.total_pages):
            row = idx // cols
            col = idx % cols

            is_selected = idx in self.parsed_pages
            bg_color = self.colors["selected_card"] if is_selected else self.colors["card_bg"]
            border_color = self.colors["selected_border"] if is_selected else self.colors["card_border"]

            tile_frame = tk.Frame(
                self.gallery_inner,
                bg=bg_color,
                highlightbackground=border_color,
                highlightthickness=2,
                padx=4,
                pady=4,
                cursor="hand2"
            )
            tile_frame.grid(row=row, column=col, padx=4, pady=6, sticky="nsew")

            thumb_container = tk.Frame(tile_frame, bg=bg_color)
            thumb_container.pack()

            img_label = tk.Label(thumb_container, bg=bg_color, text="...", fg=self.colors["text_dim"])
            img_label.pack()

            badge_lbl = tk.Label(
                thumb_container,
                text="✓" if is_selected else "",
                font=("Segoe UI", 7, "bold"),
                fg="#FFFFFF",
                bg=self.colors["badge_blue"] if is_selected else bg_color
            )
            badge_lbl.place(relx=1.0, rely=0.0, anchor="ne", x=-2, y=2)
            if not is_selected:
                badge_lbl.place_forget()

            lbl_num = tk.Label(
                tile_frame,
                text=str(idx + 1),
                font=("Segoe UI", 9, "bold"),
                fg=self.colors["accent_light"] if is_selected else self.colors["text_muted"],
                bg=bg_color
            )
            lbl_num.pack(pady=(2, 0))

            self.tile_widgets[idx] = {
                "frame": tile_frame,
                "badge": badge_lbl,
                "lbl_num": lbl_num,
                "img_label": img_label
            }

            for w in (tile_frame, thumb_container, img_label, lbl_num, badge_lbl):
                w.bind("<Button-1>", lambda e, p=idx: self.on_tile_clicked(p))

            threading.Thread(
                target=self.load_thumbnail_async,
                args=(idx, img_label, current_pdf_path),
                daemon=True
            ).start()

    def load_thumbnail_async(self, page_idx: int, img_label: tk.Label, target_pdf_path: str):
        img = render_page_thumbnail(target_pdf_path, page_idx, target_width=85, target_height=115)
        if img:
            self.root.after(
                0,
                lambda: self.apply_thumbnail_main_thread(page_idx, img, img_label, target_pdf_path)
            )

    def apply_thumbnail_main_thread(self, page_idx: int, img: Image.Image, img_label: tk.Label, target_pdf_path: str):
        if self.pdf_path != target_pdf_path or not img_label.winfo_exists():
            return
        try:
            photo = ImageTk.PhotoImage(img, master=self.root)
            self.thumbnail_cache[page_idx] = photo
            img_label.config(image=photo, text="")
            img_label.image = photo
        except Exception as e:
            print(f"Erro ao aplicar miniatura {page_idx}: {e}")

    def on_tile_clicked(self, page_idx: int):
        self.render_main_page_viewer(page_idx)
        self.toggle_page_selection(page_idx)

    def toggle_page_selection(self, page_idx: int):
        if page_idx in self.parsed_pages:
            self.parsed_pages.remove(page_idx)
        else:
            self.parsed_pages.append(page_idx)
            self.parsed_pages.sort()

        new_range_str = indices_to_range_string(self.parsed_pages)
        self.entry_pages.delete(0, tk.END)
        self.entry_pages.insert(0, new_range_str)
        self.validate_range()

    def update_gallery_highlights(self):
        for idx, tile in self.tile_widgets.items():
            if not tile["frame"].winfo_exists():
                continue
            is_selected = idx in self.parsed_pages
            bg_color = self.colors["selected_card"] if is_selected else self.colors["card_bg"]
            border_color = self.colors["selected_border"] if is_selected else self.colors["card_border"]

            tile["frame"].config(bg=bg_color, highlightbackground=border_color)
            tile["lbl_num"].config(
                bg=bg_color,
                fg=self.colors["accent_light"] if is_selected else self.colors["text_muted"]
            )
            tile["img_label"].config(bg=bg_color)
            
            if is_selected:
                tile["badge"].config(text="✓", bg=self.colors["badge_blue"])
                tile["badge"].place(relx=1.0, rely=0.0, anchor="ne", x=-2, y=2)
            else:
                tile["badge"].place_forget()

    # ------------------- LÓGICA DE VALIDAÇÃO DE SELEÇÃO -------------------

    def validate_range(self):
        if not self.pdf_path or self.total_pages == 0:
            self.lbl_selected_count.config(text="✔ 0 páginas selecionadas", fg=self.colors["text_muted"])
            self.btn_extract.config(state=tk.DISABLED)
            return False

        range_str = self.entry_pages.get()
        try:
            pages = parse_page_ranges(range_str, self.total_pages)
            self.parsed_pages = pages
            count = len(pages)

            self.lbl_selected_count.config(
                text=f"✔ {count} páginas selecionadas",
                fg=self.colors["accent_light"]
            )
            self.btn_extract.config(state=tk.NORMAL)
            self.update_gallery_highlights()
            return True
        except ValueError:
            self.parsed_pages = []
            self.lbl_selected_count.config(text="❌ Seleção inválida", fg=self.colors["error"])
            self.btn_extract.config(state=tk.DISABLED)
            self.update_gallery_highlights()
            return False

    def on_range_typed(self, event=None):
        self.validate_range()

    def clear_selection(self):
        self.entry_pages.delete(0, tk.END)
        self.validate_range()

    # PRESETS DE SELEÇÃO RÁPIDA
    def preset_all(self):
        if self.total_pages > 0:
            self.entry_pages.delete(0, tk.END)
            self.entry_pages.insert(0, f"1-{self.total_pages}")
            self.validate_range()

    def preset_even(self):
        if self.total_pages > 0:
            evens = [str(p) for p in range(2, self.total_pages + 1, 2)]
            self.entry_pages.delete(0, tk.END)
            self.entry_pages.insert(0, ", ".join(evens))
            self.validate_range()

    def preset_odd(self):
        if self.total_pages > 0:
            odds = [str(p) for p in range(1, self.total_pages + 1, 2)]
            self.entry_pages.delete(0, tk.END)
            self.entry_pages.insert(0, ", ".join(odds))
            self.validate_range()

    def preset_first_half(self):
        if self.total_pages > 0:
            half = max(1, self.total_pages // 2)
            self.entry_pages.delete(0, tk.END)
            self.entry_pages.insert(0, f"1-{half}")
            self.validate_range()

    def preset_second_half(self):
        if self.total_pages > 0:
            half = max(1, self.total_pages // 2)
            start = half + 1 if self.total_pages > 1 else 1
            self.entry_pages.delete(0, tk.END)
            self.entry_pages.insert(0, f"{start}-{self.total_pages}")
            self.validate_range()

    # ------------------- PROCESSO DE EXTRAÇÃO E SALVAMENTO -------------------

    def start_extraction(self):
        if self.is_processing or not self.pdf_path or not self.parsed_pages:
            return

        base_name = os.path.splitext(os.path.basename(self.pdf_path))[0]
        default_out_name = f"{base_name}_extraido.pdf"

        output_path = filedialog.asksaveasfilename(
            title="Salvar PDF Extraído como...",
            initialfile=default_out_name,
            defaultextension=".pdf",
            filetypes=[("Arquivo PDF (*.pdf)", "*.pdf")]
        )

        if not output_path:
            return

        self.is_processing = True
        self.btn_extract.config(state=tk.DISABLED)
        self.progress_bar["value"] = 0
        self.lbl_action_status.config(text="Processando extração de páginas...", fg=self.colors["accent_light"])

        threading.Thread(
            target=self.run_extraction_thread,
            args=(self.pdf_path, output_path, self.parsed_pages),
            daemon=True
        ).start()

    def run_extraction_thread(self, input_path: str, output_path: str, page_indices: List[int]):
        def progress_cb(current, total_steps):
            percent = int((current / total_steps) * 100)
            self.root.after(0, self.update_progress, percent, current, total_steps)

        success, message = extract_pdf_pages(input_path, output_path, page_indices, progress_callback=progress_cb)

        self.root.after(0, self.on_extraction_complete, success, message, output_path)

    def update_progress(self, percent: int, current: int, total: int):
        self.progress_bar["value"] = percent
        self.lbl_action_status.config(text=f"Processando página {current} de {total} ({percent}%)...")

    def on_extraction_complete(self, success: bool, message: str, output_path: str):
        self.is_processing = False
        self.validate_range()

        if success:
            self.progress_bar["value"] = 100
            self.lbl_action_status.config(text=f"✔ {message}", fg=self.colors["success"])

            res = messagebox.askyesno(
                "Extração Concluída",
                f"{message}\n\nDeseja abrir a pasta onde o arquivo foi salvo?"
            )
            if res:
                folder = os.path.dirname(os.path.abspath(output_path))
                if sys.platform == "win32":
                    os.startfile(folder)
                elif sys.platform == "darwin":
                    subprocess.Popen(["open", folder])
                else:
                    subprocess.Popen(["xdg-open", folder])
        else:
            self.lbl_action_status.config(text=f"❌ {message}", fg=self.colors["error"])
            messagebox.showerror("Erro na Extração", message)

    def show_about_dialog(self):
        messagebox.showinfo(
            "Extractor PDF Pro",
            "Extractor PDF Pro v2.0\n\nFerramenta de alta performance para extração e visualização de páginas em documentos PDF."
        )


def main():
    if HAS_TKINTERDND:
        root = TkinterDnD.Tk()
    else:
        root = tk.Tk()

    # Define o ícone da janela e da barra de tarefas
    icon_path = os.path.join(os.path.dirname(__file__), "icon.ico")
    if getattr(sys, 'frozen', False) and hasattr(sys, '_MEIPASS'):
        icon_path = os.path.join(sys._MEIPASS, "icon.ico")

    if os.path.exists(icon_path):
        try:
            root.iconbitmap(icon_path)
        except Exception as e:
            print(f"Aviso ao carregar ícone: {e}")

    app = PDFExtractorApp(root)
    apply_windows_dark_title_bar(root, "#0D1424", "#F8FAFC")
    root.mainloop()


if __name__ == "__main__":
    main()
