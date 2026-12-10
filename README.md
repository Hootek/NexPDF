<div align="center">
  <img src="icon/icon.png" alt="NexPDF Logo" width="96" />
  <h1>NexPDF</h1>
  <p><strong>Aplicativo desktop moderno e totalmente offline para extrair páginas e unir arquivos PDF com interface Fluent Design no Windows.</strong></p>

  <p>
    🇧🇷 <strong>Português (PT-BR)</strong> &nbsp;|&nbsp;
    🇺🇸 <a href="README.en.md">English (EN)</a>
  </p>
</div>

---

## ✨ Recursos Principais

- **Extrair Páginas**:
  - Arraste e solte (Drag & Drop) ou selecione qualquer arquivo PDF.
  - Pré-visualização assíncrona em miniaturas sem travar a interface.
  - Duplo clique em qualquer miniatura para abrir a visualização ampliada em alta resolução.
  - Seleção rápida por cliques, digitação de intervalos (`1-3, 5, 8-10`) ou presets (*Todas, Pares, Ímpares, 1ª Metade, 2ª Metade, Limpar*).
- **Unir PDFs**:
  - Grade visual com a miniatura da capa de cada documento, posição (`#1`, `#2`, `#3`...), quantidade de páginas e tamanho.
  - **Reordenação por arrastar e soltar** direto nos cards com barra indicadora de posição (ou pelos botões *Mover Antes / Mover Depois*).
  - Duplo clique no card para inspecionar a 1ª página do documento em tamanho maior.
- **Fluent Design (Windows 11)**:
  - Desenvolvido em **Python + PySide6 + QFluentWidgets**, com suporte ao efeito **Mica** e alternância instantânea entre **Tema Escuro** e **Tema Claro**.
  - Atalhos de teclado: `Ctrl + O` (Abrir / Adicionar) e `Ctrl + S` (Extrair / Unir).

---

## 📸 Capturas de Tela

### Extrair Páginas (Tema Escuro)
![Extrair Páginas - Tema Escuro](docs/images/extract-dark.png)

### Unir PDFs com Grade de Miniaturas
![Unir PDFs - Grade de Miniaturas](docs/images/merge-dark.png)

### Tema Claro (Fluent Design)
![Extrair Páginas - Tema Claro](docs/images/extract-light.png)

---

## 🚀 Como Executar (Desenvolvimento)

1. Clone o repositório:
   ```bash
   git clone https://github.com/Hootek/NexPDF.git
   cd NexPDF
   ```

2. Instale as dependências:
   ```bash
   pip install -r requirements.txt
   ```

3. Execute o aplicativo:
   ```bash
   python app.py
   ```

---

## 📦 Gerar Executável Standalone (`.exe`)

Para compilar um único arquivo executável (`dist/NexPDF.exe`) que não exige Python instalado na máquina do usuário final:

```bash
python build_exe.py
```

---

## 🧪 Testes

Execute os testes unitários do núcleo de processamento de PDF ([pdf_core.py](pdf_core.py)):

```bash
python -m unittest -v test_pdf_core.py
```

---

## 🛠️ Tecnologias Utilizadas

- [Python](https://www.python.org/)
- [PySide6](https://doc.qt.io/qtforpython-6/) & [PySide6-Fluent-Widgets](https://qfluentwidgets.com/)
- [pypdf](https://pypdf.readthedocs.io/) & [PyMuPDF](https://pymupdf.readthedocs.io/)
- [Pillow](https://python-pillow.org/) & [PyInstaller](https://pyinstaller.org/)

