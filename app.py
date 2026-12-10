import os
import sys
import subprocess
from dataclasses import dataclass
from typing import Dict, List, Optional, Set

from PySide6.QtCore import Qt, QThread, Signal, QSize
from PySide6.QtGui import QIcon, QImage, QPixmap, QShortcut, QKeySequence, QDragEnterEvent, QDropEvent
from PySide6.QtWidgets import (
    QApplication,
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QGridLayout,
    QLabel,
    QFileDialog,
    QListWidgetItem,
    QAbstractItemView,
    QSizePolicy,
    QFrame,
)
from qfluentwidgets import (
    FluentWindow,
    NavigationItemPosition,
    FluentIcon,
    Theme,
    setTheme,
    setThemeColor,
    toggleTheme,
    isDarkTheme,
    qconfig,
    CardWidget,
    SimpleCardWidget,
    PrimaryPushButton,
    PushButton,
    LineEdit,
    ListWidget,
    ProgressBar,
    SmoothScrollArea,
    FlowLayout,
    InfoBar,
    InfoBarPosition,
    TitleLabel,
    SubtitleLabel,
    BodyLabel,
    CaptionLabel,
    StrongBodyLabel,
    MessageBox,
)

from pdf_core import (
    parse_page_ranges,
    extract_pdf_pages,
    render_page_thumbnail,
    indices_to_range_string,
    merge_pdfs,
    get_pdf_page_count,
)


def resource_path(relative_path: str) -> str:
    """Resolve asset paths both in development and PyInstaller bundles."""
    base_path = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base_path, relative_path)


def format_file_size(size_bytes: int) -> str:
    if size_bytes < 1024:
        return f"{size_bytes} B"
    if size_bytes < 1024 * 1024:
        return f"{size_bytes / 1024:.1f} KB"
    return f"{size_bytes / (1024 * 1024):.2f} MB"


def open_containing_folder(file_path: str) -> None:
    if not file_path or not os.path.exists(file_path):
        return
    if sys.platform == "win32":
        subprocess.Popen(["explorer", "/select,", os.path.normpath(file_path)])
    elif sys.platform == "darwin":
        subprocess.Popen(["open", "-R", file_path])
    else:
        subprocess.Popen(["xdg-open", os.path.dirname(file_path)])


def pil_to_qpixmap(pil_img) -> QPixmap:
    rgb = pil_img.convert("RGB")
    data = rgb.tobytes("raw", "RGB")
    qimg = QImage(data, rgb.width, rgb.height, rgb.width * 3, QImage.Format.Format_RGB888)
    return QPixmap.fromImage(qimg.copy())


# ============================================================================
# BACKGROUND WORKERS
# ============================================================================

class ThumbnailWorker(QThread):
    thumbnail_ready = Signal(int, int, QPixmap)  # job_id, page_idx, pixmap

    def __init__(self, job_id: int, pdf_path: str, total_pages: int, parent=None):
        super().__init__(parent)
        self.job_id = job_id
        self.pdf_path = pdf_path
        self.total_pages = total_pages
        self._cancelled = False

    def cancel(self) -> None:
        self._cancelled = True

    def run(self) -> None:
        for idx in range(self.total_pages):
            if self._cancelled:
                return
            pil_img = render_page_thumbnail(self.pdf_path, idx, target_width=132, target_height=176)
            if self._cancelled:
                return
            if pil_img is not None:
                self.thumbnail_ready.emit(self.job_id, idx, pil_to_qpixmap(pil_img))


class ExtractWorker(QThread):
    progress = Signal(int, int)
    finished_result = Signal(bool, str, str)  # success, message, output_path

    def __init__(self, input_path: str, output_path: str, page_indices: List[int], parent=None):
        super().__init__(parent)
        self.input_path = input_path
        self.output_path = output_path
        self.page_indices = page_indices

    def run(self) -> None:
        success, msg = extract_pdf_pages(
            self.input_path,
            self.output_path,
            self.page_indices,
            progress_callback=lambda cur, tot: self.progress.emit(cur, tot),
        )
        self.finished_result.emit(success, msg, self.output_path)


class MergeWorker(QThread):
    progress = Signal(int, int)
    finished_result = Signal(bool, str, str)  # success, message, output_path

    def __init__(self, input_paths: List[str], output_path: str, parent=None):
        super().__init__(parent)
        self.input_paths = input_paths
        self.output_path = output_path

    def run(self) -> None:
        success, msg = merge_pdfs(
            self.input_paths,
            self.output_path,
            progress_callback=lambda cur, tot: self.progress.emit(cur, tot),
        )
        self.finished_result.emit(success, msg, self.output_path)


# ============================================================================
# REUSABLE METRO / FLUENT WIDGETS
# ============================================================================

class DropZoneWidget(QFrame):
    files_dropped = Signal(list)
    clicked = Signal()

    def __init__(self, title: str, subtitle: str, allow_multiple: bool = False, parent=None):
        super().__init__(parent)
        self.allow_multiple = allow_multiple
        self._dragging = False

        self.setAcceptDrops(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setObjectName("dropZone")

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 22, 20, 22)
        layout.setSpacing(6)
        layout.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self.lbl_icon = QLabel("📄", self)
        self.lbl_icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_icon.setStyleSheet("font-size: 28px; background: transparent; border: none;")

        self.lbl_title = StrongBodyLabel(title, self)
        self.lbl_title.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self.lbl_subtitle = CaptionLabel(subtitle, self)
        self.lbl_subtitle.setAlignment(Qt.AlignmentFlag.AlignCenter)

        layout.addWidget(self.lbl_icon)
        layout.addWidget(self.lbl_title)
        layout.addWidget(self.lbl_subtitle)

        self._apply_style()
        qconfig.themeChanged.connect(self._apply_style)

    def _apply_style(self) -> None:
        dark = isDarkTheme()
        if self._dragging:
            bg = "rgba(0, 120, 212, 0.22)" if dark else "rgba(0, 120, 212, 0.12)"
            border = "#0078D4"
        else:
            bg = "rgba(255, 255, 255, 0.04)" if dark else "rgba(0, 0, 0, 0.03)"
            border = "rgba(0, 120, 212, 0.55)" if dark else "rgba(0, 120, 212, 0.45)"

        self.setStyleSheet(
            f"""
            QFrame#dropZone {{
                background-color: {bg};
                border: 2px dashed {border};
                border-radius: 8px;
            }}
            QFrame#dropZone:hover {{
                background-color: {"rgba(0, 120, 212, 0.12)" if dark else "rgba(0, 120, 212, 0.08)"};
                border-color: #0078D4;
            }}
            """
        )

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()
        super().mousePressEvent(event)

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if event.mimeData().hasUrls():
            pdf_paths = [
                u.toLocalFile()
                for u in event.mimeData().urls()
                if u.isLocalFile() and u.toLocalFile().lower().endswith(".pdf")
            ]
            if pdf_paths:
                self._dragging = True
                self._apply_style()
                event.acceptProposedAction()
                return
        event.ignore()

    def dragLeaveEvent(self, event) -> None:
        self._dragging = False
        self._apply_style()
        super().dragLeaveEvent(event)

    def dropEvent(self, event: QDropEvent) -> None:
        self._dragging = False
        self._apply_style()
        pdf_paths = [
            u.toLocalFile()
            for u in event.mimeData().urls()
            if u.isLocalFile() and u.toLocalFile().lower().endswith(".pdf")
        ]
        if pdf_paths:
            if not self.allow_multiple:
                pdf_paths = [pdf_paths[0]]
            self.files_dropped.emit(pdf_paths)
            event.acceptProposedAction()


class PageThumbnailCard(QFrame):
    toggled = Signal(int)

    def __init__(self, page_index: int, parent=None):
        super().__init__(parent)
        self.page_index = page_index
        self._selected = False

        self.setFixedSize(152, 214)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setObjectName("pageCard")

        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(6)

        self.lbl_thumb = QLabel("Carregando...", self)
        self.lbl_thumb.setFixedSize(134, 168)
        self.lbl_thumb.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_thumb.setStyleSheet("border-radius: 4px; font-size: 11px;")

        footer = QHBoxLayout()
        footer.setContentsMargins(2, 0, 2, 0)

        self.lbl_page_num = CaptionLabel(f"Página {page_index + 1}", self)
        self.lbl_badge = QLabel("", self)
        self.lbl_badge.setFixedSize(18, 18)
        self.lbl_badge.setAlignment(Qt.AlignmentFlag.AlignCenter)

        footer.addWidget(self.lbl_page_num)
        footer.addStretch()
        footer.addWidget(self.lbl_badge)

        layout.addWidget(self.lbl_thumb, alignment=Qt.AlignmentFlag.AlignCenter)
        layout.addLayout(footer)

        self._apply_style()
        qconfig.themeChanged.connect(self._apply_style)

    def set_pixmap(self, pixmap: QPixmap) -> None:
        scaled = pixmap.scaled(
            self.lbl_thumb.size(),
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
        self.lbl_thumb.setPixmap(scaled)

    def set_selected(self, selected: bool) -> None:
        if self._selected != selected:
            self._selected = selected
            self._apply_style()

    def _apply_style(self) -> None:
        dark = isDarkTheme()
        thumb_bg = "#1A1F2B" if dark else "#F1F5F9"
        thumb_fg = "#94A3B8" if dark else "#64748B"
        self.lbl_thumb.setStyleSheet(
            f"background-color: {thumb_bg}; color: {thumb_fg}; border-radius: 4px; font-size: 11px;"
        )

        if self._selected:
            bg = "rgba(0, 120, 212, 0.22)" if dark else "rgba(0, 120, 212, 0.12)"
            border = "#0078D4"
            self.lbl_badge.setText("✓")
            self.lbl_badge.setStyleSheet(
                "background-color: #0078D4; color: #FFFFFF; border-radius: 9px; font-weight: bold; font-size: 11px;"
            )
        else:
            bg = "rgba(255, 255, 255, 0.04)" if dark else "rgba(255, 255, 255, 0.85)"
            border = "rgba(255, 255, 255, 0.09)" if dark else "rgba(0, 0, 0, 0.10)"
            self.lbl_badge.setText("")
            self.lbl_badge.setStyleSheet("background: transparent;")

        self.setStyleSheet(
            f"""
            QFrame#pageCard {{
                background-color: {bg};
                border: 2px solid {border};
                border-radius: 8px;
            }}
            QFrame#pageCard:hover {{
                border-color: #0078D4;
            }}
            """
        )

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.toggled.emit(self.page_index)
        super().mousePressEvent(event)


class MergePdfListWidget(ListWidget):
    """ListWidget com suporte a reordenação por arraste e drop externo de PDFs."""

    external_pdfs_dropped = Signal(list)
    order_changed = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAcceptDrops(True)
        self.setDragEnabled(True)
        self.setDropIndicatorShown(True)
        self.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        self.setDefaultDropAction(Qt.DropAction.MoveAction)
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.setSpacing(4)

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if event.mimeData().hasUrls():
            pdf_paths = [
                u.toLocalFile()
                for u in event.mimeData().urls()
                if u.isLocalFile() and u.toLocalFile().lower().endswith(".pdf")
            ]
            if pdf_paths:
                event.acceptProposedAction()
                return
        super().dragEnterEvent(event)

    def dragMoveEvent(self, event) -> None:
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
            return
        super().dragMoveEvent(event)

    def dropEvent(self, event: QDropEvent) -> None:
        if event.mimeData().hasUrls():
            pdf_paths = [
                u.toLocalFile()
                for u in event.mimeData().urls()
                if u.isLocalFile() and u.toLocalFile().lower().endswith(".pdf")
            ]
            if pdf_paths:
                self.external_pdfs_dropped.emit(pdf_paths)
                event.acceptProposedAction()
                return
        super().dropEvent(event)
        self.order_changed.emit()


# ============================================================================
# PAGE 1: EXTRACT PAGES
# ============================================================================

class ExtractPage(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("extractPage")

        self.current_pdf_path: Optional[str] = None
        self.total_pages: int = 0
        self.selected_pages: Set[int] = set()
        self.page_cards: Dict[int, PageThumbnailCard] = {}
        self.thumb_job_id: int = 0
        self.thumb_worker: Optional[ThumbnailWorker] = None
        self.extract_worker: Optional[ExtractWorker] = None
        self.last_output_path: Optional[str] = None
        self._syncing_text = False

        self._build_ui()

    def _build_ui(self) -> None:
        root_layout = QVBoxLayout(self)
        root_layout.setContentsMargins(24, 20, 24, 20)
        root_layout.setSpacing(14)

        # Page Header
        header_layout = QVBoxLayout()
        header_layout.setSpacing(2)
        header_layout.addWidget(TitleLabel("Extrair Páginas", self))
        header_layout.addWidget(
            CaptionLabel("Arraste um PDF ou clique para carregar, selecione as páginas desejadas e exporte.", self)
        )
        root_layout.addLayout(header_layout)

        # Body Split: Left Controls + Right Thumbnail Grid
        content_layout = QHBoxLayout()
        content_layout.setSpacing(16)

        # --- LEFT PANEL ---
        left_widget = QWidget(self)
        left_widget.setFixedWidth(340)
        left_layout = QVBoxLayout(left_widget)
        left_layout.setContentsMargins(0, 0, 0, 0)
        left_layout.setSpacing(12)

        # DropZone
        self.drop_zone = DropZoneWidget(
            "Arraste seu PDF aqui",
            "ou clique para selecionar um arquivo",
            allow_multiple=False,
            parent=self,
        )
        self.drop_zone.clicked.connect(self.browse_pdf)
        self.drop_zone.files_dropped.connect(lambda paths: self.load_pdf(paths[0]))
        left_layout.addWidget(self.drop_zone)

        # File Info Card
        info_card = SimpleCardWidget(self)
        info_layout = QVBoxLayout(info_card)
        info_layout.setContentsMargins(14, 12, 14, 12)
        info_layout.setSpacing(4)

        self.lbl_file_name = StrongBodyLabel("Nenhum arquivo carregado", info_card)
        self.lbl_file_name.setWordWrap(True)
        self.lbl_file_meta = CaptionLabel("Selecione um PDF para visualizar as páginas", info_card)
        info_layout.addWidget(self.lbl_file_name)
        info_layout.addWidget(self.lbl_file_meta)
        left_layout.addWidget(info_card)

        # Selection Card
        sel_card = SimpleCardWidget(self)
        sel_layout = QVBoxLayout(sel_card)
        sel_layout.setContentsMargins(14, 12, 14, 12)
        sel_layout.setSpacing(8)

        sel_layout.addWidget(StrongBodyLabel("Intervalo de Páginas", sel_card))
        self.txt_ranges = LineEdit(sel_card)
        self.txt_ranges.setPlaceholderText("Ex: 1-3, 5, 8-10")
        self.txt_ranges.setClearButtonEnabled(True)
        self.txt_ranges.textChanged.connect(self._on_range_text_changed)
        sel_layout.addWidget(self.txt_ranges)

        preset_grid = QGridLayout()
        preset_grid.setSpacing(6)
        presets = [
            ("Todas", self.select_all_pages),
            ("Limpar", self.clear_selection),
            ("Pares", self.select_even_pages),
            ("Ímpares", self.select_odd_pages),
            ("1ª Metade", self.select_first_half),
            ("2ª Metade", self.select_second_half),
        ]
        for idx, (label, handler) in enumerate(presets):
            btn = PushButton(label, sel_card)
            btn.clicked.connect(handler)
            preset_grid.addWidget(btn, idx // 2, idx % 2)
        sel_layout.addLayout(preset_grid)
        left_layout.addWidget(sel_card)

        # Action Card
        action_card = SimpleCardWidget(self)
        action_layout = QVBoxLayout(action_card)
        action_layout.setContentsMargins(14, 12, 14, 12)
        action_layout.setSpacing(10)

        self.lbl_selected_summary = BodyLabel("0 páginas selecionadas", action_card)
        action_layout.addWidget(self.lbl_selected_summary)

        self.progress_bar = ProgressBar(action_card)
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        action_layout.addWidget(self.progress_bar)

        self.btn_extract = PrimaryPushButton(FluentIcon.SAVE, "Extrair Páginas", action_card)
        self.btn_extract.setEnabled(False)
        self.btn_extract.clicked.connect(self.start_extraction)
        action_layout.addWidget(self.btn_extract)

        self.btn_open_folder = PushButton(FluentIcon.FOLDER, "Abrir Pasta do Arquivo", action_card)
        self.btn_open_folder.setVisible(False)
        self.btn_open_folder.clicked.connect(lambda: open_containing_folder(self.last_output_path or ""))
        action_layout.addWidget(self.btn_open_folder)

        left_layout.addWidget(action_card)
        left_layout.addStretch()

        content_layout.addWidget(left_widget)

        # --- RIGHT PANEL (THUMBNAIL GRID) ---
        right_card = SimpleCardWidget(self)
        right_layout = QVBoxLayout(right_card)
        right_layout.setContentsMargins(16, 14, 16, 14)
        right_layout.setSpacing(10)

        preview_header = QHBoxLayout()
        preview_header.addWidget(SubtitleLabel("Pré-visualização das Páginas", right_card))
        preview_header.addStretch()
        self.lbl_preview_count = CaptionLabel("Nenhuma página carregada", right_card)
        preview_header.addWidget(self.lbl_preview_count)
        right_layout.addLayout(preview_header)

        self.scroll_area = SmoothScrollArea(right_card)
        self.scroll_area.setWidgetResizable(True)
        self.scroll_area.setStyleSheet("background: transparent; border: none;")

        self.grid_container = QWidget()
        self.grid_container.setStyleSheet("background: transparent;")
        self.flow_layout = FlowLayout(self.grid_container, needAni=False)
        self.flow_layout.setContentsMargins(4, 4, 4, 4)
        self.flow_layout.setHorizontalSpacing(12)
        self.flow_layout.setVerticalSpacing(12)

        self.scroll_area.setWidget(self.grid_container)
        right_layout.addWidget(self.scroll_area, 1)

        content_layout.addWidget(right_card, 1)
        root_layout.addLayout(content_layout, 1)

    def browse_pdf(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Selecionar arquivo PDF",
            "",
            "Arquivos PDF (*.pdf)",
        )
        if path:
            self.load_pdf(path)

    def load_pdf(self, pdf_path: str) -> None:
        if not pdf_path or not os.path.exists(pdf_path):
            return

        self._stop_thumb_worker()

        try:
            page_count = get_pdf_page_count(pdf_path)
            size_str = format_file_size(os.path.getsize(pdf_path))
        except Exception as exc:
            InfoBar.error(
                title="Erro ao abrir PDF",
                content=str(exc),
                position=InfoBarPosition.TOP_RIGHT,
                duration=4000,
                parent=self.window(),
            )
            return

        self.current_pdf_path = pdf_path
        self.total_pages = page_count
        self.selected_pages.clear()
        self.last_output_path = None
        self.btn_open_folder.setVisible(False)
        self.progress_bar.setValue(0)

        self.lbl_file_name.setText(os.path.basename(pdf_path))
        self.lbl_file_meta.setText(f"{page_count} página(s) • {size_str}")

        self._rebuild_thumbnail_grid(page_count)
        self._sync_selection_ui(update_text=True)

        # Start async thumbnail rendering
        self.thumb_job_id += 1
        self.thumb_worker = ThumbnailWorker(self.thumb_job_id, pdf_path, page_count, self)
        self.thumb_worker.thumbnail_ready.connect(self._on_thumbnail_ready)
        self.thumb_worker.start()

        InfoBar.success(
            title="PDF carregado",
            content=f"{os.path.basename(pdf_path)} ({page_count} páginas)",
            position=InfoBarPosition.TOP_RIGHT,
            duration=2500,
            parent=self.window(),
        )

    def _stop_thumb_worker(self) -> None:
        if self.thumb_worker and self.thumb_worker.isRunning():
            self.thumb_worker.cancel()
            self.thumb_worker.wait(1500)
        self.thumb_worker = None

    def _rebuild_thumbnail_grid(self, page_count: int) -> None:
        self.page_cards.clear()
        while self.flow_layout.count():
            item = self.flow_layout.takeAt(0)
            widget = item.widget() if hasattr(item, "widget") else item
            if widget is not None:
                widget.deleteLater()

        for idx in range(page_count):
            card = PageThumbnailCard(idx, self.grid_container)
            card.toggled.connect(self._toggle_page)
            self.page_cards[idx] = card
            self.flow_layout.addWidget(card)

    def _on_thumbnail_ready(self, job_id: int, page_idx: int, pixmap: QPixmap) -> None:
        if job_id != self.thumb_job_id:
            return
        card = self.page_cards.get(page_idx)
        if card is not None:
            card.set_pixmap(pixmap)

    def _toggle_page(self, page_idx: int) -> None:
        if page_idx in self.selected_pages:
            self.selected_pages.remove(page_idx)
        else:
            self.selected_pages.add(page_idx)
        self._sync_selection_ui(update_text=True)

    def _on_range_text_changed(self, text: str) -> None:
        if self._syncing_text or not self.current_pdf_path:
            return
        if not text.strip():
            self.selected_pages.clear()
            self._sync_selection_ui(update_text=False)
            return
        try:
            parsed = parse_page_ranges(text, self.total_pages)
            self.selected_pages = set(parsed)
            self._sync_selection_ui(update_text=False)
        except ValueError:
            self.btn_extract.setEnabled(False)
            self.lbl_selected_summary.setText("Intervalo inválido (ex: 1-3, 5)")

    def _sync_selection_ui(self, update_text: bool) -> None:
        for idx, card in self.page_cards.items():
            card.set_selected(idx in self.selected_pages)

        if update_text:
            self._syncing_text = True
            self.txt_ranges.setText(indices_to_range_string(sorted(self.selected_pages)))
            self._syncing_text = False

        count = len(self.selected_pages)
        self.lbl_selected_summary.setText(f"{count} página(s) selecionada(s)")
        if self.total_pages > 0:
            self.lbl_preview_count.setText(f"{count} de {self.total_pages} selecionada(s)")
        else:
            self.lbl_preview_count.setText("Nenhuma página carregada")
        self.btn_extract.setEnabled(bool(self.current_pdf_path and count > 0))

    # Presets
    def select_all_pages(self) -> None:
        if self.total_pages > 0:
            self.selected_pages = set(range(self.total_pages))
            self._sync_selection_ui(update_text=True)

    def clear_selection(self) -> None:
        self.selected_pages.clear()
        self._sync_selection_ui(update_text=True)

    def select_even_pages(self) -> None:
        if self.total_pages > 0:
            self.selected_pages = {i for i in range(self.total_pages) if (i + 1) % 2 == 0}
            self._sync_selection_ui(update_text=True)

    def select_odd_pages(self) -> None:
        if self.total_pages > 0:
            self.selected_pages = {i for i in range(self.total_pages) if (i + 1) % 2 == 1}
            self._sync_selection_ui(update_text=True)

    def select_first_half(self) -> None:
        if self.total_pages > 0:
            half = max(1, (self.total_pages + 1) // 2)
            self.selected_pages = set(range(half))
            self._sync_selection_ui(update_text=True)

    def select_second_half(self) -> None:
        if self.total_pages > 0:
            half = self.total_pages // 2
            self.selected_pages = set(range(half, self.total_pages))
            self._sync_selection_ui(update_text=True)

    def start_extraction(self) -> None:
        if not self.current_pdf_path or not self.selected_pages:
            return

        base_name = os.path.splitext(os.path.basename(self.current_pdf_path))[0]
        suggested = os.path.join(os.path.dirname(self.current_pdf_path), f"{base_name}_extraido.pdf")
        output_path, _ = QFileDialog.getSaveFileName(
            self,
            "Salvar PDF Extraído",
            suggested,
            "Arquivos PDF (*.pdf)",
        )
        if not output_path:
            return

        self.btn_extract.setEnabled(False)
        self.btn_open_folder.setVisible(False)
        self.progress_bar.setValue(0)

        self.extract_worker = ExtractWorker(
            self.current_pdf_path,
            output_path,
            sorted(self.selected_pages),
            self,
        )
        self.extract_worker.progress.connect(self._on_extract_progress)
        self.extract_worker.finished_result.connect(self._on_extract_finished)
        self.extract_worker.start()

    def _on_extract_progress(self, cur: int, total: int) -> None:
        if total > 0:
            self.progress_bar.setValue(int((cur / total) * 100))

    def _on_extract_finished(self, success: bool, msg: str, output_path: str) -> None:
        self.btn_extract.setEnabled(bool(self.current_pdf_path and self.selected_pages))
        if success:
            self.progress_bar.setValue(100)
            self.last_output_path = output_path
            self.btn_open_folder.setVisible(True)
            InfoBar.success(
                title="Extração concluída",
                content=msg,
                position=InfoBarPosition.TOP_RIGHT,
                duration=4500,
                parent=self.window(),
            )
        else:
            InfoBar.error(
                title="Falha na extração",
                content=msg,
                position=InfoBarPosition.TOP_RIGHT,
                duration=5000,
                parent=self.window(),
            )

    def shutdown(self) -> None:
        self._stop_thumb_worker()


# ============================================================================
# PAGE 2: MERGE PDFS
# ============================================================================

@dataclass
class PdfFileEntry:
    path: str
    pages: int
    size_bytes: int


class MergePage(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("mergePage")

        self.merge_worker: Optional[MergeWorker] = None
        self.last_output_path: Optional[str] = None
        self._build_ui()

    def _build_ui(self) -> None:
        root_layout = QVBoxLayout(self)
        root_layout.setContentsMargins(24, 20, 24, 20)
        root_layout.setSpacing(14)

        # Header
        header_layout = QVBoxLayout()
        header_layout.setSpacing(2)
        header_layout.addWidget(TitleLabel("Unir PDFs", self))
        header_layout.addWidget(
            CaptionLabel(
                "Adicione dois ou mais PDFs, arraste os itens (ou use Subir/Descer) para definir a ordem e una em um único arquivo.",
                self,
            )
        )
        root_layout.addLayout(header_layout)

        # DropZone
        self.drop_zone = DropZoneWidget(
            "Arraste vários PDFs aqui",
            "ou clique para adicionar arquivos à fila de união",
            allow_multiple=True,
            parent=self,
        )
        self.drop_zone.clicked.connect(self.browse_pdfs)
        self.drop_zone.files_dropped.connect(self.add_pdfs)
        root_layout.addWidget(self.drop_zone)

        # List Card + Toolbar
        list_card = SimpleCardWidget(self)
        list_layout = QVBoxLayout(list_card)
        list_layout.setContentsMargins(16, 14, 16, 14)
        list_layout.setSpacing(10)

        toolbar = QHBoxLayout()
        toolbar.setSpacing(8)

        self.btn_add = PrimaryPushButton(FluentIcon.ADD, "Adicionar PDFs", list_card)
        self.btn_add.clicked.connect(self.browse_pdfs)

        self.btn_up = PushButton(FluentIcon.UP, "Subir", list_card)
        self.btn_up.clicked.connect(self.move_selected_up)

        self.btn_down = PushButton(FluentIcon.DOWN, "Descer", list_card)
        self.btn_down.clicked.connect(self.move_selected_down)

        self.btn_remove = PushButton(FluentIcon.DELETE, "Remover", list_card)
        self.btn_remove.clicked.connect(self.remove_selected)

        self.btn_clear = PushButton(FluentIcon.CLOSE, "Limpar", list_card)
        self.btn_clear.clicked.connect(self.clear_list)

        self.lbl_summary = CaptionLabel("0 arquivos • 0 páginas no total", list_card)

        toolbar.addWidget(self.btn_add)
        toolbar.addWidget(self.btn_up)
        toolbar.addWidget(self.btn_down)
        toolbar.addWidget(self.btn_remove)
        toolbar.addWidget(self.btn_clear)
        toolbar.addStretch()
        toolbar.addWidget(self.lbl_summary)
        list_layout.addLayout(toolbar)

        self.list_widget = MergePdfListWidget(list_card)
        self.list_widget.external_pdfs_dropped.connect(self.add_pdfs)
        self.list_widget.order_changed.connect(self._refresh_item_labels)
        self.list_widget.currentRowChanged.connect(lambda _: self._update_controls_state())
        list_layout.addWidget(self.list_widget, 1)

        root_layout.addWidget(list_card, 1)

        # Bottom Action Card
        action_card = SimpleCardWidget(self)
        action_layout = QHBoxLayout(action_card)
        action_layout.setContentsMargins(16, 12, 16, 12)
        action_layout.setSpacing(12)

        progress_col = QVBoxLayout()
        progress_col.setSpacing(4)
        self.lbl_status = CaptionLabel("Adicione pelo menos 2 arquivos PDF para habilitar a união.", action_card)
        self.progress_bar = ProgressBar(action_card)
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        progress_col.addWidget(self.lbl_status)
        progress_col.addWidget(self.progress_bar)

        self.btn_open_folder = PushButton(FluentIcon.FOLDER, "Abrir Pasta", action_card)
        self.btn_open_folder.setVisible(False)
        self.btn_open_folder.clicked.connect(lambda: open_containing_folder(self.last_output_path or ""))

        self.btn_merge = PrimaryPushButton(FluentIcon.SAVE, "Unir PDFs", action_card)
        self.btn_merge.setFixedWidth(160)
        self.btn_merge.setEnabled(False)
        self.btn_merge.clicked.connect(self.start_merge)

        action_layout.addLayout(progress_col, 1)
        action_layout.addWidget(self.btn_open_folder)
        action_layout.addWidget(self.btn_merge)
        root_layout.addWidget(action_card)

        self._update_controls_state()

    def browse_pdfs(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(
            self,
            "Selecionar arquivos PDF para unir",
            "",
            "Arquivos PDF (*.pdf)",
        )
        if paths:
            self.add_pdfs(paths)

    def add_pdfs(self, paths: List[str]) -> None:
        added = 0
        errors = []
        for path in paths:
            if not path or not os.path.exists(path):
                continue
            try:
                pages = get_pdf_page_count(path)
                size_bytes = os.path.getsize(path)
                entry = PdfFileEntry(path=path, pages=pages, size_bytes=size_bytes)
                item = QListWidgetItem()
                item.setData(Qt.ItemDataRole.UserRole, entry)
                item.setToolTip(path)
                item.setSizeHint(QSize(0, 44))
                self.list_widget.addItem(item)
                added += 1
            except Exception as exc:
                errors.append(f"{os.path.basename(path)}: {exc}")

        self._refresh_item_labels()
        self._update_controls_state()

        if added > 0:
            self.progress_bar.setValue(0)
            self.btn_open_folder.setVisible(False)
            InfoBar.success(
                title="Arquivos adicionados",
                content=f"{added} arquivo(s) adicionado(s) à lista.",
                position=InfoBarPosition.TOP_RIGHT,
                duration=2500,
                parent=self.window(),
            )
        if errors:
            InfoBar.warning(
                title="Alguns arquivos não puderam ser lidos",
                content="; ".join(errors[:2]),
                position=InfoBarPosition.TOP_RIGHT,
                duration=4500,
                parent=self.window(),
            )

    def _refresh_item_labels(self) -> None:
        total_pages = 0
        count = self.list_widget.count()
        for row in range(count):
            item = self.list_widget.item(row)
            entry: PdfFileEntry = item.data(Qt.ItemDataRole.UserRole)
            total_pages += entry.pages
            name = os.path.basename(entry.path)
            item.setText(
                f"#{row + 1}   {name}   •   {entry.pages} pág.   •   {format_file_size(entry.size_bytes)}"
            )

        self.lbl_summary.setText(f"{count} arquivo(s) • {total_pages} página(s) no total")

    def _update_controls_state(self) -> None:
        count = self.list_widget.count()
        row = self.list_widget.currentRow()
        has_sel = 0 <= row < count

        self.btn_up.setEnabled(has_sel and row > 0)
        self.btn_down.setEnabled(has_sel and row < count - 1)
        self.btn_remove.setEnabled(has_sel)
        self.btn_clear.setEnabled(count > 0)
        self.btn_merge.setEnabled(count >= 2)

        if count >= 2:
            self.lbl_status.setText("Pronto para unir os arquivos na ordem exibida acima.")
        else:
            self.lbl_status.setText("Adicione pelo menos 2 arquivos PDF para habilitar a união.")

    def move_selected_up(self) -> None:
        row = self.list_widget.currentRow()
        if row > 0:
            item = self.list_widget.takeItem(row)
            self.list_widget.insertItem(row - 1, item)
            self.list_widget.setCurrentRow(row - 1)
            self._refresh_item_labels()
            self._update_controls_state()

    def move_selected_down(self) -> None:
        row = self.list_widget.currentRow()
        if 0 <= row < self.list_widget.count() - 1:
            item = self.list_widget.takeItem(row)
            self.list_widget.insertItem(row + 1, item)
            self.list_widget.setCurrentRow(row + 1)
            self._refresh_item_labels()
            self._update_controls_state()

    def remove_selected(self) -> None:
        row = self.list_widget.currentRow()
        if row >= 0:
            self.list_widget.takeItem(row)
            self._refresh_item_labels()
            self._update_controls_state()

    def clear_list(self) -> None:
        self.list_widget.clear()
        self.progress_bar.setValue(0)
        self.btn_open_folder.setVisible(False)
        self._refresh_item_labels()
        self._update_controls_state()

    def start_merge(self) -> None:
        count = self.list_widget.count()
        if count < 2:
            return

        paths: List[str] = []
        for row in range(count):
            entry: PdfFileEntry = self.list_widget.item(row).data(Qt.ItemDataRole.UserRole)
            paths.append(entry.path)

        default_dir = os.path.dirname(paths[0])
        suggested = os.path.join(default_dir, "NexPDF_Unido.pdf")
        output_path, _ = QFileDialog.getSaveFileName(
            self,
            "Salvar PDF Unido",
            suggested,
            "Arquivos PDF (*.pdf)",
        )
        if not output_path:
            return

        self.btn_merge.setEnabled(False)
        self.btn_open_folder.setVisible(False)
        self.progress_bar.setValue(0)
        self.lbl_status.setText("Unindo arquivos PDF...")

        self.merge_worker = MergeWorker(paths, output_path, self)
        self.merge_worker.progress.connect(self._on_merge_progress)
        self.merge_worker.finished_result.connect(self._on_merge_finished)
        self.merge_worker.start()

    def _on_merge_progress(self, cur: int, total: int) -> None:
        if total > 0:
            self.progress_bar.setValue(int((cur / total) * 100))

    def _on_merge_finished(self, success: bool, msg: str, output_path: str) -> None:
        self._update_controls_state()
        if success:
            self.progress_bar.setValue(100)
            self.last_output_path = output_path
            self.lbl_status.setText(msg)
            self.btn_open_folder.setVisible(True)
            InfoBar.success(
                title="PDFs unidos com sucesso",
                content=msg,
                position=InfoBarPosition.TOP_RIGHT,
                duration=4500,
                parent=self.window(),
            )
        else:
            self.lbl_status.setText(msg)
            InfoBar.error(
                title="Erro ao unir PDFs",
                content=msg,
                position=InfoBarPosition.TOP_RIGHT,
                duration=5000,
                parent=self.window(),
            )


# ============================================================================
# MAIN FLUENT / METRO WINDOW
# ============================================================================

class NexPDFWindow(FluentWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("NexPDF")
        self.resize(1220, 780)
        self.setMinimumSize(1020, 660)

        icon_file = resource_path(os.path.join("icon", "icon.png"))
        if os.path.exists(icon_file):
            self.setWindowIcon(QIcon(icon_file))

        # Sub-pages
        self.extract_page = ExtractPage(self)
        self.merge_page = MergePage(self)

        self._init_navigation()
        self._init_shortcuts()

    def _init_navigation(self) -> None:
        self.addSubInterface(
            self.extract_page,
            FluentIcon.CUT,
            "Extrair Páginas",
            NavigationItemPosition.TOP,
        )
        self.addSubInterface(
            self.merge_page,
            FluentIcon.ADD_TO,
            "Unir PDFs",
            NavigationItemPosition.TOP,
        )

        self.navigationInterface.addItem(
            routeKey="toggleTheme",
            icon=FluentIcon.CONSTRACT,
            text="Alternar Tema",
            onClick=self._toggle_theme,
            selectable=False,
            position=NavigationItemPosition.BOTTOM,
        )
        self.navigationInterface.addItem(
            routeKey="about",
            icon=FluentIcon.INFO,
            text="Sobre",
            onClick=self._show_about,
            selectable=False,
            position=NavigationItemPosition.BOTTOM,
        )

    def _init_shortcuts(self) -> None:
        QShortcut(QKeySequence("Ctrl+O"), self, activated=self._shortcut_open)
        QShortcut(QKeySequence("Ctrl+S"), self, activated=self._shortcut_save)

    def _shortcut_open(self) -> None:
        if self.stackedWidget.currentWidget() is self.extract_page:
            self.extract_page.browse_pdf()
        else:
            self.merge_page.browse_pdfs()

    def _shortcut_save(self) -> None:
        if self.stackedWidget.currentWidget() is self.extract_page:
            self.extract_page.start_extraction()
        else:
            self.merge_page.start_merge()

    def _toggle_theme(self) -> None:
        toggleTheme()

    def _show_about(self) -> None:
        box = MessageBox(
            "Sobre o NexPDF",
            "NexPDF — Ferramenta moderna em Python com interface Fluent/Metro Design (PySide6).\n\n"
            "• Extrair páginas específicas com pré-visualização em miniaturas\n"
            "• Unir múltiplos PDFs com reordenação por arrastar e soltar\n"
            "• Atalhos: Ctrl+O (Abrir/Adicionar) e Ctrl+S (Executar ação)",
            self,
        )
        box.cancelButton.hide()
        box.yesButton.setText("Fechar")
        box.exec()

    def closeEvent(self, event) -> None:
        self.extract_page.shutdown()
        super().closeEvent(event)


def main() -> None:
    if sys.platform == "win32":
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Hootek.NexPDF.App")
        except Exception:
            pass

    app = QApplication(sys.argv)
    icon_file = resource_path(os.path.join("icon", "icon.png"))
    if os.path.exists(icon_file):
        app.setWindowIcon(QIcon(icon_file))

    setTheme(Theme.DARK)
    setThemeColor("#0078D4")  # Windows Metro / Fluent Blue

    window = NexPDFWindow()
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
