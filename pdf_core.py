import re
from typing import List, Set, Callable, Optional, Tuple
from pypdf import PdfReader, PdfWriter
import pymupdf
from PIL import Image


def parse_page_ranges(range_str: str, max_pages: int) -> List[int]:
    """
    Converte uma string de intervalo de páginas (ex: "1-5, 8, 11-15") em uma lista ordenada
    de índices de páginas base 0 (0 a max_pages - 1) sem duplicatas.
    """
    if not range_str or not range_str.strip():
        raise ValueError("O campo de páginas está vazio.")

    clean_str = range_str.strip()
    parts = [p.strip() for p in clean_str.split(',') if p.strip()]

    selected_pages: Set[int] = set()

    for part in parts:
        if '-' in part:
            range_match = re.match(r'^(\d+)\s*-\s*(\d+)$', part)
            if not range_match:
                raise ValueError(f"Intervalo inválido: '{part}'. Use o formato como '1-5'.")
            
            start_page = int(range_match.group(1))
            end_page = int(range_match.group(2))

            if start_page < 1:
                raise ValueError(f"O número da página deve ser maior ou igual a 1 (encontrado {start_page}).")
            if end_page < start_page:
                raise ValueError(f"O início do intervalo ({start_page}) não pode ser maior que o fim ({end_page}).")
            if start_page > max_pages or end_page > max_pages:
                raise ValueError(
                    f"Intervalo '{part}' excede o total de páginas do PDF ({max_pages})."
                )

            for p in range(start_page, end_page + 1):
                selected_pages.add(p - 1)

        elif part.isdigit():
            page_num = int(part)
            if page_num < 1:
                raise ValueError(f"O número da página deve ser maior ou igual a 1 (encontrado {page_num}).")
            if page_num > max_pages:
                raise ValueError(f"A página {page_num} excede o total de páginas do PDF ({max_pages}).")
            
            selected_pages.add(page_num - 1)
        else:
            raise ValueError(f"Formato de página não reconhecido: '{part}'.")

    if not selected_pages:
        raise ValueError("Nenhuma página válida foi selecionada.")

    return sorted(list(selected_pages))


def indices_to_range_string(page_indices: List[int]) -> str:
    """
    Converte uma lista de índices de páginas base 0 (ex: [0, 1, 2, 4, 7, 8, 9])
    em uma string comprimida no formato base 1 (ex: "1-3, 5, 8-10").
    """
    if not page_indices:
        return ""

    # Converte para base 1 e remove duplicatas ordenadas
    pages = sorted(list(set(p + 1 for p in page_indices)))
    
    ranges = []
    start = pages[0]
    prev = pages[0]

    for p in pages[1:]:
        if p == prev + 1:
            prev = p
        else:
            if start == prev:
                ranges.append(str(start))
            else:
                ranges.append(f"{start}-{prev}")
            start = p
            prev = p

    if start == prev:
        ranges.append(str(start))
    else:
        ranges.append(f"{start}-{prev}")

    return ", ".join(ranges)


def render_page_thumbnail(pdf_path: str, page_index: int, target_width: int = 120, target_height: int = 160) -> Optional[Image.Image]:
    """
    Renderiza uma miniatura de uma página específica do PDF usando PyMuPDF (fitz) e Pillow.
    """
    try:
        doc = pymupdf.open(pdf_path)
        if 0 <= page_index < len(doc):
            page = doc.load_page(page_index)
            # Renderiza a página em baixa resolução suficiente para thumbnail
            pix = page.get_pixmap(dpi=72)
            img = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)
            img.thumbnail((target_width, target_height), Image.Resampling.LANCZOS)
            doc.close()
            return img
        doc.close()
        return None
    except Exception as e:
        print(f"Erro ao gerar miniatura da página {page_index}: {e}")
        return None


def extract_pdf_pages(
    input_pdf_path: str,
    output_pdf_path: str,
    page_indices: List[int],
    progress_callback: Optional[Callable[[int, int], None]] = None
) -> Tuple[bool, str]:
    """
    Extrai as páginas especificadas pelo vetor 'page_indices' (base 0) do arquivo 'input_pdf_path'
    e salva o novo arquivo em 'output_pdf_path'.
    """
    try:
        reader = PdfReader(input_pdf_path)
        total_pdf_pages = len(reader.pages)

        if not page_indices:
            return False, "Nenhuma página selecionada para extração."

        writer = PdfWriter()
        total_to_extract = len(page_indices)

        for i, page_idx in enumerate(page_indices):
            if 0 <= page_idx < total_pdf_pages:
                page = reader.pages[page_idx]
                writer.add_page(page)
            
            if progress_callback:
                progress_callback(i + 1, total_to_extract)

        with open(output_pdf_path, "wb") as f_out:
            writer.write(f_out)

        return True, f"Extração concluída com sucesso! {total_to_extract} página(s) salvas."

    except Exception as e:
        return False, f"Erro ao processar PDF: {str(e)}"


def get_pdf_page_count(pdf_path: str) -> int:
    """
    Retorna a quantidade de páginas de um arquivo PDF.
    """
    reader = PdfReader(pdf_path)
    return len(reader.pages)


def merge_pdfs(
    input_pdf_paths: List[str],
    output_pdf_path: str,
    progress_callback: Optional[Callable[[int, int], None]] = None
) -> Tuple[bool, str]:
    """
    Une múltiplos arquivos PDF na ordem informada em 'input_pdf_paths'
    e salva o documento resultante em 'output_pdf_path'.
    """
    try:
        if not input_pdf_paths or len(input_pdf_paths) < 2:
            return False, "Selecione pelo menos 2 arquivos PDF para unir."

        readers = [PdfReader(path) for path in input_pdf_paths]
        total_pages = sum(len(r.pages) for r in readers)

        if total_pages == 0:
            return False, "Os arquivos PDF selecionados não possuem páginas."

        writer = PdfWriter()
        processed_pages = 0

        for reader in readers:
            for page in reader.pages:
                writer.add_page(page)
                processed_pages += 1
                if progress_callback:
                    progress_callback(processed_pages, total_pages)

        with open(output_pdf_path, "wb") as f_out:
            writer.write(f_out)

        return (
            True,
            f"União concluída com sucesso! {len(input_pdf_paths)} arquivos ({total_pages} páginas) unidos."
        )

    except Exception as e:
        return False, f"Erro ao unir PDFs: {str(e)}"
