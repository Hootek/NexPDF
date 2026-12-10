<div align="center">
  <img src="icon/icon.png" alt="NexPDF Logo" width="96" />
  <h1>NexPDF</h1>
  <p><strong>Modern desktop application to extract pages and merge PDF files with a native Windows Fluent Design UI.</strong></p>

  <p>
    🇧🇷 <a href="README.md">Português (PT-BR)</a> &nbsp;|&nbsp;
    🇺🇸 <strong>English (EN)</strong>
  </p>
</div>

---

## ✨ Key Features

- **Extract Pages**:
  - Drag & drop or browse any PDF file.
  - Asynchronous thumbnail grid rendering without freezing the UI.
  - Double-click any thumbnail to open a high-resolution page preview.
  - Select pages by clicking cards, typing custom ranges (`1-3, 5, 8-10`), or using quick presets (*All, Even, Odd, 1st Half, 2nd Half, Clear*).
- **Merge PDFs**:
  - Visual thumbnail grid showing each document's cover page, order badge (`#1`, `#2`, `#3`...), page count, and file size.
  - **Drag-and-drop card reordering** with a live insertion indicator bar (plus *Move Up / Move Down* toolbar controls).
  - Double-click any document card to inspect its first page in a larger preview.
- **Fluent Design (Windows 11)**:
  - Built with **Python + PySide6 + QFluentWidgets**, supporting **Mica** window material and instant **Dark / Light** theme switching.
  - Keyboard shortcuts: `Ctrl + O` (Open / Add files) and `Ctrl + S` (Extract / Merge).

---

## 📸 Screenshots

### Extract Pages (Dark Theme)
![Extract Pages - Dark Theme](docs/images/extract-dark.png)

### Merge PDFs with Visual Thumbnail Grid
![Merge PDFs - Visual Thumbnail Grid](docs/images/merge-dark.png)

### Light Theme (Fluent Design)
![Extract Pages - Light Theme](docs/images/extract-light.png)

---

## 🚀 Running from Source

1. Clone the repository:
   ```bash
   git clone https://github.com/Hootek/NexPDF.git
   cd NexPDF
   ```

2. Install dependencies:
   ```bash
   pip install -r requirements.txt
   ```

3. Launch the application:
   ```bash
   python app.py
   ```

---

## 📦 Build Standalone Executable (`.exe`)

To package the app into a single standalone executable (`dist/NexPDF.exe`) that requires no Python installation for end users:

```bash
python build_exe.py
```

---

## 🧪 Tests

Run the unit tests for the PDF processing core ([pdf_core.py](pdf_core.py)):

```bash
python -m unittest -v test_pdf_core.py
```

---

## 🛠️ Tech Stack

- [Python](https://www.python.org/)
- [PySide6](https://doc.qt.io/qtforpython-6/) & [PySide6-Fluent-Widgets](https://qfluentwidgets.com/)
- [pypdf](https://pypdf.readthedocs.io/) & [PyMuPDF](https://pymupdf.readthedocs.io/)
- [Pillow](https://python-pillow.org/) & [PyInstaller](https://pyinstaller.org/)

