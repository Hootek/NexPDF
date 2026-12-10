import os
import sys
import subprocess
from dataclasses import dataclass
from typing import Dict, List, Optional, Set

from PySide6.QtCore import Qt, QThread, Signal, QSize, QRect, QRectF, QPoint, QMimeData
from PySide6.QtGui import (
    QIcon,
    QImage,
    QPixmap,
    QShortcut,
    QKeySequence,
    QDrag,
    QDragEnterEvent,
    QDropEvent,
    QPainter,
    QColor,
    QPen,
    QFont,
    QFontMetrics,
    QPainterPath,
)
from PySide6.QtWidgets import (
    QApplication,
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QGridLayout,
    QLabel,
    QFileDialog,
    QListWidget,
    QListWidgetItem,
    QAbstractItemView,
    QStyledItemDelegate,
    QStyle,
    QFrame,
    QDialog,
    QStackedWidget,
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
    SimpleCardWidget,
    PrimaryPushButton,
    PushButton,
    LineEdit,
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


ROLE_PDF_ENTRY = Qt.ItemDataRole.UserRole + 1
ROLE_PDF_PIXMAP = Qt.ItemDataRole.UserRole + 2
ROLE_PDF_ORDER = Qt.ItemDataRole.UserRole + 3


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
            pil_img = render_page_thumbnail(self.pdf_path, idx, target_width=136, target_height=180)
            if self._cancelled:
                return
            if pil_img is not None:
                self.thumbnail_ready.emit(self.job_id, idx, pil_to_qpixmap(pil_img))


class MergeThumbnailWorker(QThread):
    thumbnail_ready = Signal(str, QPixmap)  # pdf_path, pixmap

    def __init__(self, pdf_paths: List[str], parent=None):
        super().__init__(parent)
        self.pdf_paths = list(pdf_paths)
        self._cancelled = False

    def cancel(self) -> None:
        self._cancelled = True

    def run(self) -> None:
        for path in self.pdf_paths:
            if self._cancelled:
                return
            pil_img = render_page_thumbnail(path, 0, target_width=156, target_height=184, dpi=96)
            if self._cancelled:
                return
            if pil_img is not None:
                self.thumbnail_ready.emit(path, pil_to_qpixmap(pil_img))


class ExtractWorker(QThread):
    progress = Signal(int, int)
    finished_result = Signal(bool, str, str)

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
    finished_result = Signal(bool, str, str)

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
# HIGH-RES PAGE PREVIEW DIALOG
# ============================================================================

class PagePreviewDialog(QDialog):
    def __init__(self, pdf_path: str, page_index: int, title_text: str, parent=None):
        super().__init__(parent)
        self.setWindowTitle(title_text)
        self.resize(640, 820)
        self.setMinimumSize(460, 580)

        dark = isDarkTheme()
        bg = "#202020" if dark else "#F3F3F3"
        fg = "#F8FAFC" if dark else "#111827"
        self.setStyleSheet(f"QDialog {{ background-color: {bg}; color: {fg}; }}")

        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 16)
        layout.setSpacing(12)

        header = QHBoxLayout()
        header.addWidget(SubtitleLabel(title_text, self))
        header.addStretch()
        btn_close = PushButton("Fechar", self)
        btn_close.clicked.connect(self.accept)
        header.addWidget(btn_close)
        layout.addLayout(header)

        scroll = SmoothScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setStyleSheet("background: transparent; border: none;")

        lbl_img = QLabel(self)
        lbl_img.setAlignment(Qt.AlignmentFlag.AlignCenter)

        pil_img = render_page_thumbnail(pdf_path, page_index, target_width=580, target_height=760, dpi=150)
        if pil_img is not None:
            lbl_img.setPixmap(pil_to_qpixmap(pil_img))
        else:
            lbl_img.setText("Não foi possível renderizar a pré-visualização.")

        scroll.setWidget(lbl_img)
        layout.addWidget(scroll, 1)


# ============================================================================
# REUSABLE FLUENT WIDGETS
# ============================================================================

class DropZoneWidget(QFrame):
    files_dropped = Signal(list)
    clicked = Signal()

    def __init__(self, title: str, subtitle: str, allow_multiple: bool = False, compact: bool = False, parent=None):
        super().__init__(parent)
        self.allow_multiple = allow_multiple
        self._dragging = False

        self.setAcceptDrops(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setObjectName("dropZone")

        layout = QVBoxLayout(self)
        pad_v = 14 if compact else 20
        layout.setContentsMargins(18, pad_v, 18, pad_v)
        layout.setSpacing(4)
        layout.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self.lbl_icon = QLabel("📄", self)
        self.lbl_icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        icon_size = 22 if compact else 28
        self.lbl_icon.setStyleSheet(f"font-size: {icon_size}px; background: transparent; border: none;")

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
            border = "rgba(0, 120, 212, 0.50)" if dark else "rgba(0, 120, 212, 0.40)"

        hover_bg = "rgba(0, 120, 212, 0.12)" if dark else "rgba(0, 120, 212, 0.08)"
        self.setStyleSheet(
            f"""
            QFrame#dropZone {{
                background-color: {bg};
                border: 2px dashed {border};
                border-radius: 10px;
            }}
            QFrame#dropZone:hover {{
                background-color: {hover_bg};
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


class EmptyStateWidget(QWidget):
    def __init__(self, icon_text: str, title: str, subtitle: str, parent=None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.setSpacing(6)

        lbl_icon = QLabel(icon_text, self)
        lbl_icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lbl_icon.setStyleSheet("font-size: 36px; background: transparent;")

        lbl_title = SubtitleLabel(title, self)
        lbl_title.setAlignment(Qt.AlignmentFlag.AlignCenter)

        lbl_sub = CaptionLabel(subtitle, self)
        lbl_sub.setAlignment(Qt.AlignmentFlag.AlignCenter)

        layout.addWidget(lbl_icon)
        layout.addWidget(lbl_title)
        layout.addWidget(lbl_sub)


class PageThumbnailCard(QFrame):
    toggled = Signal(int)
    zoom_requested = Signal(int)

    def __init__(self, page_index: int, parent=None):
        super().__init__(parent)
        self.page_index = page_index
        self._selected = False

        self.setFixedSize(156, 218)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setObjectName("pageCard")
        self.setToolTip("Clique para selecionar • Duplo clique para ampliar")

        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(6)

        self.lbl_thumb = QLabel("Carregando...", self)
        self.lbl_thumb.setFixedSize(138, 172)
        self.lbl_thumb.setAlignment(Qt.AlignmentFlag.AlignCenter)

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
            f"background-color: {thumb_bg}; color: {thumb_fg}; border-radius: 6px; font-size: 11px;"
        )

        if self._selected:
            bg = "rgba(0, 120, 212, 0.22)" if dark else "rgba(0, 120, 212, 0.12)"
            border = "#0078D4"
            self.lbl_badge.setText("✓")
            self.lbl_badge.setStyleSheet(
                "background-color: #0078D4; color: #FFFFFF; border-radius: 9px; font-weight: bold; font-size: 11px;"
            )
        else:
            bg = "rgba(255, 255, 255, 0.04)" if dark else "rgba(255, 255, 255, 0.90)"
            border = "rgba(255, 255, 255, 0.09)" if dark else "rgba(0, 0, 0, 0.10)"
            self.lbl_badge.setText("")
            self.lbl_badge.setStyleSheet("background: transparent;")

        self.setStyleSheet(
            f"""
            QFrame#pageCard {{
                background-color: {bg};
                border: 2px solid {border};
                border-radius: 10px;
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

    def mouseDoubleClickEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.zoom_requested.emit(self.page_index)
        super().mouseDoubleClickEvent(event)


# ============================================================================
# MERGE VISUAL THUMBNAIL CARD DELEGATE & GRID
# ============================================================================

@dataclass
class PdfFileEntry:
    path: str
    pages: int
    size_bytes: int


class MergeCardDelegate(QStyledItemDelegate):
    CARD_W = 184
    CARD_H = 256

    def sizeHint(self, option, index) -> QSize:
        return QSize(self.CARD_W, self.CARD_H)

    def paint(self, painter: QPainter, option, index) -> None:
        entry: Optional[PdfFileEntry] = index.data(ROLE_PDF_ENTRY)
        if entry is None:
            return

        pixmap: Optional[QPixmap] = index.data(ROLE_PDF_PIXMAP)
        order_num: int = index.data(ROLE_PDF_ORDER) or (index.row() + 1)

        dark = isDarkTheme()
        is_selected = bool(option.state & QStyle.StateFlag.State_Selected)
        is_hover = bool(option.state & QStyle.StateFlag.State_MouseOver)

        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

        card_rect = QRectF(option.rect).adjusted(4, 4, -4, -4)

        # Card surface
        if is_selected:
            bg_color = QColor(0, 120, 212, 52) if dark else QColor(0, 120, 212, 28)
            border_color = QColor("#0078D4")
            border_w = 2.0
        elif is_hover:
            bg_color = QColor(255, 255, 255, 18) if dark else QColor(0, 0, 0, 10)
            border_color = QColor("#0078D4")
            border_w = 1.5
        else:
            bg_color = QColor(255, 255, 255, 11) if dark else QColor(255, 255, 255, 235)
            border_color = QColor(255, 255, 255, 26) if dark else QColor(0, 0, 0, 26)
            border_w = 1.0

        card_path = QPainterPath()
        card_path.addRoundedRect(card_rect, 10, 10)
        painter.fillPath(card_path, bg_color)
        painter.setPen(QPen(border_color, border_w))
        painter.drawPath(card_path)

        # Thumbnail frame area
        thumb_box = QRectF(card_rect.left() + 10, card_rect.top() + 10, card_rect.width() - 20, 182)
        thumb_path = QPainterPath()
        thumb_path.addRoundedRect(thumb_box, 6, 6)
        thumb_bg = QColor("#181C24") if dark else QColor("#EEF2F6")
        painter.fillPath(thumb_path, thumb_bg)

        if pixmap and not pixmap.isNull():
            scaled = pixmap.scaled(
                int(thumb_box.width() - 8),
                int(thumb_box.height() - 8),
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
            px = thumb_box.center().x() - scaled.width() / 2
            py = thumb_box.center().y() - scaled.height() / 2
            painter.drawPixmap(int(px), int(py), scaled)
        else:
            painter.setPen(QColor("#94A3B8") if dark else QColor("#64748B"))
            painter.setFont(QFont("Segoe UI", 9))
            painter.drawText(thumb_box, Qt.AlignmentFlag.AlignCenter, "Carregando...")

        # Order badge (#1, #2...) top-left
        order_text = f"#{order_num}"
        badge_font = QFont("Segoe UI", 8, QFont.Weight.Bold)
        painter.setFont(badge_font)
        fm_badge = QFontMetrics(badge_font)
        order_w = max(28, fm_badge.horizontalAdvance(order_text) + 12)
        order_rect = QRectF(thumb_box.left() + 6, thumb_box.top() + 6, order_w, 22)
        order_path = QPainterPath()
        order_path.addRoundedRect(order_rect, 6, 6)
        painter.fillPath(order_path, QColor("#0078D4"))
        painter.setPen(QColor("#FFFFFF"))
        painter.drawText(order_rect, Qt.AlignmentFlag.AlignCenter, order_text)

        # Page count pill top-right
        pages_text = f"{entry.pages} pág."
        pages_w = fm_badge.horizontalAdvance(pages_text) + 12
        pages_rect = QRectF(thumb_box.right() - pages_w - 6, thumb_box.top() + 6, pages_w, 22)
        pages_path = QPainterPath()
        pages_path.addRoundedRect(pages_rect, 6, 6)
        painter.fillPath(pages_path, QColor(15, 23, 42, 200))
        painter.setPen(QColor("#F8FAFC"))
        painter.drawText(pages_rect, Qt.AlignmentFlag.AlignCenter, pages_text)

        # Filename (elided)
        name_font = QFont("Segoe UI", 9, QFont.Weight.DemiBold)
        painter.setFont(name_font)
        fm_name = QFontMetrics(name_font)
        name_rect = QRect(
            int(card_rect.left() + 10),
            int(thumb_box.bottom() + 8),
            int(card_rect.width() - 20),
            20,
        )
        elided_name = fm_name.elidedText(os.path.basename(entry.path), Qt.TextElideMode.ElideMiddle, name_rect.width())
        painter.setPen(QColor("#F8FAFC") if dark else QColor("#111827"))
        painter.drawText(name_rect, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, elided_name)

        # File size subtitle
        meta_font = QFont("Segoe UI", 8)
        painter.setFont(meta_font)
        meta_rect = QRect(
            int(card_rect.left() + 10),
            int(name_rect.bottom() + 1),
            int(card_rect.width() - 20),
            16,
        )
        painter.setPen(QColor("#94A3B8") if dark else QColor("#64748B"))
        painter.drawText(
            meta_rect,
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            f"{format_file_size(entry.size_bytes)} • Arraste para mover",
        )

        painter.restore()


class MergePdfGridWidget(QListWidget):
    """Grade visual de miniaturas de PDFs com reordenação organizada na grade e drop externo."""

    external_pdfs_dropped = Signal(list)
    order_changed = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._drop_indicator_rect: Optional[QRect] = None
        self._drag_start_pos: Optional[QPoint] = None
        self._drag_current_pos: Optional[QPoint] = None
        self._drag_source_row: int = -1
        self._is_dragging: bool = False
        self._drag_ghost: Optional[QPixmap] = None
        self._drag_hotspot: QPoint = QPoint(0, 0)

        self.setViewMode(QListWidget.ViewMode.IconMode)
        self.setFlow(QListWidget.Flow.LeftToRight)
        self.setWrapping(True)
        self.setResizeMode(QListWidget.ResizeMode.Adjust)
        self.setMovement(QListWidget.Movement.Static)
        self.setSpacing(10)
        self.setUniformItemSizes(True)
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.setDragEnabled(False)
        self.setAcceptDrops(True)
        self.viewport().setAcceptDrops(True)
        self.setDropIndicatorShown(False)
        self.setMouseTracking(True)
        self.setItemDelegate(MergeCardDelegate(self))
        self.setStyleSheet(
            "QListWidget { background: transparent; border: none; outline: none; }"
            "QListWidget::item { background: transparent; }"
        )

    def _clear_drag_state(self) -> None:
        self._drag_start_pos = None
        self._drag_current_pos = None
        self._drag_source_row = -1
        self._is_dragging = False
        self._drag_ghost = None
        self._drop_indicator_rect = None
        self.unsetCursor()
        self.viewport().update()

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            pos = event.position().toPoint()
            item = self.itemAt(pos)
            if item is not None:
                self._drag_start_pos = pos
                self._drag_current_pos = pos
                self._drag_source_row = self.row(item)
                self._is_dragging = False
            else:
                self._clear_drag_state()
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if (
            self._drag_start_pos is not None
            and self._drag_source_row >= 0
            and (event.buttons() & Qt.MouseButton.LeftButton)
        ):
            pos = event.position().toPoint()
            if not self._is_dragging:
                dist = (pos - self._drag_start_pos).manhattanLength()
                if dist >= QApplication.startDragDistance():
                    item = self.item(self._drag_source_row)
                    if item is not None:
                        item_rect = self.visualItemRect(item)
                        if item_rect.isValid():
                            self._drag_ghost = self.viewport().grab(item_rect)
                            self._drag_hotspot = self._drag_start_pos - item_rect.topLeft()
                        self._is_dragging = True
                        self.setCursor(Qt.CursorShape.ClosedHandCursor)

            if self._is_dragging:
                self._drag_current_pos = pos
                _, bar = self._compute_drop_row_and_bar(pos)
                self._drop_indicator_rect = bar
                self.viewport().update()
                return

        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self._is_dragging:
            pos = event.position().toPoint()
            src_row = self._drag_source_row
            if 0 <= src_row < self.count():
                insert_row, _ = self._compute_drop_row_and_bar(pos)
                if insert_row > src_row:
                    insert_row -= 1
                insert_row = max(0, min(insert_row, self.count() - 1))

                if insert_row != src_row:
                    item = self.takeItem(src_row)
                    self.insertItem(insert_row, item)
                    self.setCurrentRow(insert_row)
                    self.doItemsLayout()
                    self.order_changed.emit()

            self._clear_drag_state()
            event.accept()
            return

        self._clear_drag_state()
        super().mouseReleaseEvent(event)

    def _compute_drop_row_and_bar(self, pos: QPoint) -> tuple[int, Optional[QRect]]:
        count = self.count()
        if count == 0:
            return 0, None

        target_item = self.itemAt(pos)
        if target_item is not None:
            row = self.row(target_item)
            rect = self.visualItemRect(target_item)
            if pos.x() > rect.center().x():
                bar = QRect(rect.right() - 1, rect.top() + 8, 4, rect.height() - 16)
                return row + 1, bar
            bar = QRect(rect.left() - 3, rect.top() + 8, 4, rect.height() - 16)
            return row, bar

        # Dropped in empty area: snap to the end of the grid
        last_rect = self.visualItemRect(self.item(count - 1))
        bar = QRect(last_rect.right() + 2, last_rect.top() + 8, 4, last_rect.height() - 16)
        return count, bar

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
        event.ignore()

    def dragMoveEvent(self, event) -> None:
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
            return
        event.ignore()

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
        event.ignore()

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        if not self._is_dragging and self._drop_indicator_rect is None:
            return

        painter = QPainter(self.viewport())
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        if self._drop_indicator_rect is not None:
            path = QPainterPath()
            path.addRoundedRect(QRectF(self._drop_indicator_rect), 2, 2)
            painter.fillPath(path, QColor("#0078D4"))

        if self._is_dragging and self._drag_ghost is not None and self._drag_current_pos is not None:
            top_left = self._drag_current_pos - self._drag_hotspot
            painter.setOpacity(0.82)
            painter.drawPixmap(top_left, self._drag_ghost)

        painter.end()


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
            CaptionLabel(
                "Clique nas miniaturas para selecionar páginas ou dê duplo clique em uma página para ampliar.",
                self,
            )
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

        # --- RIGHT PANEL (THUMBNAIL GRID + EMPTY STATE) ---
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

        self.preview_stack = QStackedWidget(right_card)
        self.empty_state = EmptyStateWidget(
            "📑",
            "Nenhum PDF carregado",
            "Arraste um arquivo PDF para a área à esquerda ou pressione Ctrl+O para começar.",
            self.preview_stack,
        )

        self.scroll_area = SmoothScrollArea(self.preview_stack)
        self.scroll_area.setWidgetResizable(True)
        self.scroll_area.setStyleSheet("background: transparent; border: none;")

        self.grid_container = QWidget()
        self.grid_container.setStyleSheet("background: transparent;")
        self.flow_layout = FlowLayout(self.grid_container, needAni=False)
        self.flow_layout.setContentsMargins(4, 4, 4, 4)
        self.flow_layout.setHorizontalSpacing(12)
        self.flow_layout.setVerticalSpacing(12)

        self.scroll_area.setWidget(self.grid_container)

        self.preview_stack.addWidget(self.empty_state)
        self.preview_stack.addWidget(self.scroll_area)
        self.preview_stack.setCurrentWidget(self.empty_state)
        right_layout.addWidget(self.preview_stack, 1)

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
        self.preview_stack.setCurrentWidget(self.scroll_area)
        self._sync_selection_ui(update_text=True)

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
            card.zoom_requested.connect(self._open_page_zoom)
            self.page_cards[idx] = card
            self.flow_layout.addWidget(card)

    def _on_thumbnail_ready(self, job_id: int, page_idx: int, pixmap: QPixmap) -> None:
        if job_id != self.thumb_job_id:
            return
        card = self.page_cards.get(page_idx)
        if card is not None:
            card.set_pixmap(pixmap)

    def _open_page_zoom(self, page_idx: int) -> None:
        if not self.current_pdf_path:
            return
        name = os.path.basename(self.current_pdf_path)
        dlg = PagePreviewDialog(
            self.current_pdf_path,
            page_idx,
            f"{name} — Página {page_idx + 1}",
            self.window(),
        )
        dlg.exec()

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
# PAGE 2: MERGE PDFS (VISUAL THUMBNAIL CARDS + DRAG & DROP REORDERING)
# ============================================================================

class MergePage(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("mergePage")

        self.merge_worker: Optional[MergeWorker] = None
        self.thumb_workers: List[MergeThumbnailWorker] = []
        self.thumb_cache: Dict[str, QPixmap] = {}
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
                "Visualize a capa de cada PDF, arraste os cards para reposicionar a ordem desejada ou dê duplo clique para ampliar.",
                self,
            )
        )
        root_layout.addLayout(header_layout)

        # Compact DropZone
        self.drop_zone = DropZoneWidget(
            "Arraste vários PDFs aqui",
            "ou clique para adicionar documentos à grade visual",
            allow_multiple=True,
            compact=True,
            parent=self,
        )
        self.drop_zone.clicked.connect(self.browse_pdfs)
        self.drop_zone.files_dropped.connect(self.add_pdfs)
        root_layout.addWidget(self.drop_zone)

        # Visual Grid Card + Toolbar
        grid_card = SimpleCardWidget(self)
        grid_layout = QVBoxLayout(grid_card)
        grid_layout.setContentsMargins(16, 14, 16, 14)
        grid_layout.setSpacing(10)

        toolbar = QHBoxLayout()
        toolbar.setSpacing(8)

        self.btn_add = PrimaryPushButton(FluentIcon.ADD, "Adicionar PDFs", grid_card)
        self.btn_add.clicked.connect(self.browse_pdfs)

        self.btn_prev = PushButton(FluentIcon.UP, "Mover Antes", grid_card)
        self.btn_prev.clicked.connect(self.move_selected_up)

        self.btn_next = PushButton(FluentIcon.DOWN, "Mover Depois", grid_card)
        self.btn_next.clicked.connect(self.move_selected_down)

        self.btn_remove = PushButton(FluentIcon.DELETE, "Remover", grid_card)
        self.btn_remove.clicked.connect(self.remove_selected)

        self.btn_clear = PushButton(FluentIcon.CLOSE, "Limpar", grid_card)
        self.btn_clear.clicked.connect(self.clear_list)

        self.lbl_summary = CaptionLabel("0 arquivos • 0 páginas no total", grid_card)

        toolbar.addWidget(self.btn_add)
        toolbar.addWidget(self.btn_prev)
        toolbar.addWidget(self.btn_next)
        toolbar.addWidget(self.btn_remove)
        toolbar.addWidget(self.btn_clear)
        toolbar.addStretch()
        toolbar.addWidget(self.lbl_summary)
        grid_layout.addLayout(toolbar)

        self.merge_stack = QStackedWidget(grid_card)
        self.empty_state = EmptyStateWidget(
            "🗂️",
            "Nenhum PDF na fila de união",
            "Adicione 2 ou mais arquivos PDF para visualizar suas miniaturas e organizar a ordem.",
            self.merge_stack,
        )

        self.list_widget = MergePdfGridWidget(self.merge_stack)
        self.list_widget.external_pdfs_dropped.connect(self.add_pdfs)
        self.list_widget.order_changed.connect(self._refresh_item_metadata)
        self.list_widget.currentRowChanged.connect(lambda _: self._update_controls_state())
        self.list_widget.itemDoubleClicked.connect(self._on_item_double_clicked)

        self.merge_stack.addWidget(self.empty_state)
        self.merge_stack.addWidget(self.list_widget)
        self.merge_stack.setCurrentWidget(self.empty_state)
        grid_layout.addWidget(self.merge_stack, 1)

        root_layout.addWidget(grid_card, 1)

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

        qconfig.themeChanged.connect(self.list_widget.viewport().update)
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
        added_paths: List[str] = []
        errors: List[str] = []

        for path in paths:
            if not path or not os.path.exists(path):
                continue
            try:
                pages = get_pdf_page_count(path)
                size_bytes = os.path.getsize(path)
                entry = PdfFileEntry(path=path, pages=pages, size_bytes=size_bytes)

                item = QListWidgetItem()
                item.setData(ROLE_PDF_ENTRY, entry)
                if path in self.thumb_cache:
                    item.setData(ROLE_PDF_PIXMAP, self.thumb_cache[path])
                item.setToolTip(f"{path}\nDuplo clique para ampliar a 1ª página • Arraste para reposicionar")
                item.setSizeHint(QSize(MergeCardDelegate.CARD_W, MergeCardDelegate.CARD_H))
                self.list_widget.addItem(item)
                added_paths.append(path)
            except Exception as exc:
                errors.append(f"{os.path.basename(path)}: {exc}")

        self._refresh_item_metadata()
        self._update_controls_state()

        if added_paths:
            self.progress_bar.setValue(0)
            self.btn_open_folder.setVisible(False)
            self._start_thumbnail_worker([p for p in added_paths if p not in self.thumb_cache])

            InfoBar.success(
                title="Arquivos adicionados",
                content=f"{len(added_paths)} arquivo(s) adicionado(s). Arraste os cards para ordenar.",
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

    def _start_thumbnail_worker(self, paths_to_render: List[str]) -> None:
        if not paths_to_render:
            return
        worker = MergeThumbnailWorker(paths_to_render, self)
        worker.thumbnail_ready.connect(self._on_merge_thumbnail_ready)
        worker.finished.connect(lambda w=worker: self._cleanup_thumb_worker(w))
        self.thumb_workers.append(worker)
        worker.start()

    def _cleanup_thumb_worker(self, worker: MergeThumbnailWorker) -> None:
        if worker in self.thumb_workers:
            self.thumb_workers.remove(worker)

    def _on_merge_thumbnail_ready(self, pdf_path: str, pixmap: QPixmap) -> None:
        self.thumb_cache[pdf_path] = pixmap
        for row in range(self.list_widget.count()):
            item = self.list_widget.item(row)
            entry: PdfFileEntry = item.data(ROLE_PDF_ENTRY)
            if entry and entry.path == pdf_path:
                item.setData(ROLE_PDF_PIXMAP, pixmap)
        self.list_widget.viewport().update()

    def _on_item_double_clicked(self, item: QListWidgetItem) -> None:
        entry: Optional[PdfFileEntry] = item.data(ROLE_PDF_ENTRY)
        if entry and os.path.exists(entry.path):
            dlg = PagePreviewDialog(
                entry.path,
                0,
                f"{os.path.basename(entry.path)} — Página 1 de {entry.pages}",
                self.window(),
            )
            dlg.exec()

    def _refresh_item_metadata(self) -> None:
        total_pages = 0
        count = self.list_widget.count()
        for row in range(count):
            item = self.list_widget.item(row)
            entry: PdfFileEntry = item.data(ROLE_PDF_ENTRY)
            item.setData(ROLE_PDF_ORDER, row + 1)
            if entry:
                total_pages += entry.pages

        self.lbl_summary.setText(f"{count} arquivo(s) • {total_pages} página(s) no total")
        self.merge_stack.setCurrentWidget(self.list_widget if count > 0 else self.empty_state)
        self.list_widget.viewport().update()

    def _update_controls_state(self) -> None:
        count = self.list_widget.count()
        row = self.list_widget.currentRow()
        has_sel = 0 <= row < count

        self.btn_prev.setEnabled(has_sel and row > 0)
        self.btn_next.setEnabled(has_sel and row < count - 1)
        self.btn_remove.setEnabled(has_sel)
        self.btn_clear.setEnabled(count > 0)
        self.btn_merge.setEnabled(count >= 2)

        if count >= 2:
            self.lbl_status.setText("Pronto para unir os documentos na ordem dos cards acima.")
        else:
            self.lbl_status.setText("Adicione pelo menos 2 arquivos PDF para habilitar a união.")

    def move_selected_up(self) -> None:
        row = self.list_widget.currentRow()
        if row > 0:
            item = self.list_widget.takeItem(row)
            self.list_widget.insertItem(row - 1, item)
            self.list_widget.setCurrentRow(row - 1)
            self._refresh_item_metadata()
            self._update_controls_state()

    def move_selected_down(self) -> None:
        row = self.list_widget.currentRow()
        if 0 <= row < self.list_widget.count() - 1:
            item = self.list_widget.takeItem(row)
            self.list_widget.insertItem(row + 1, item)
            self.list_widget.setCurrentRow(row + 1)
            self._refresh_item_metadata()
            self._update_controls_state()

    def remove_selected(self) -> None:
        row = self.list_widget.currentRow()
        if row >= 0:
            self.list_widget.takeItem(row)
            self._refresh_item_metadata()
            self._update_controls_state()

    def clear_list(self) -> None:
        self.list_widget.clear()
        self.progress_bar.setValue(0)
        self.btn_open_folder.setVisible(False)
        self._refresh_item_metadata()
        self._update_controls_state()

    def start_merge(self) -> None:
        count = self.list_widget.count()
        if count < 2:
            return

        paths: List[str] = []
        for row in range(count):
            entry: PdfFileEntry = self.list_widget.item(row).data(ROLE_PDF_ENTRY)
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

    def shutdown(self) -> None:
        for worker in list(self.thumb_workers):
            if worker.isRunning():
                worker.cancel()
                worker.wait(1000)
        self.thumb_workers.clear()


# ============================================================================
# MAIN FLUENT DESIGN WINDOW
# ============================================================================

class NexPDFWindow(FluentWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("NexPDF")
        self.resize(1240, 800)
        self.setMinimumSize(1020, 680)

        # Enable native Windows 11 Mica effect when supported
        if hasattr(self, "setMicaEffectEnabled"):
            try:
                self.setMicaEffectEnabled(True)
            except Exception:
                pass

        icon_file = resource_path(os.path.join("icon", "icon.png"))
        if os.path.exists(icon_file):
            self.setWindowIcon(QIcon(icon_file))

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
            "NexPDF — Ferramenta moderna em Python com interface Fluent Design (PySide6).\n\n"
            "• Extrair páginas específicas com miniaturas e ampliação por duplo clique\n"
            "• Unir múltiplos PDFs com grade visual de miniaturas e reordenação por arraste\n"
            "• Atalhos: Ctrl+O (Abrir/Adicionar) e Ctrl+S (Executar ação)",
            self,
        )
        box.cancelButton.hide()
        box.yesButton.setText("Fechar")
        box.exec()

    def closeEvent(self, event) -> None:
        self.extract_page.shutdown()
        self.merge_page.shutdown()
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
    setThemeColor("#0078D4")  # Windows Fluent Blue

    window = NexPDFWindow()
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
