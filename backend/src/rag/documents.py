"""Загрузка документов и чанкинг с сохранением страниц источника."""

import re
from dataclasses import dataclass
from pathlib import Path
from zipfile import BadZipFile


@dataclass(frozen=True)
class Page:
    text: str
    page: int | None = None


@dataclass(frozen=True)
class Chunk:
    index: int
    text: str
    page: int | None = None


def _clean(text: str) -> str:
    text = text.replace("\x00", "").replace("\r\n", "\n").replace("\r", "\n")
    return re.sub(r"[^\S\n]+", " ", text).strip()


def load_pages(path: str | Path) -> list[Page]:
    path = Path(path)
    suffix = path.suffix.lower()
    if suffix in {".txt", ".md"}:
        pages = [Page(path.read_text(encoding="utf-8-sig"))]
    elif suffix == ".pdf":
        from pypdf import PdfReader
        from pypdf.errors import FileNotDecryptedError, PyPdfError

        try:
            reader = PdfReader(path)
            pages = [Page(page.extract_text() or "", i) for i, page in enumerate(reader.pages, 1)]
        except FileNotDecryptedError as exc:
            raise ValueError("PDF защищён паролем. Нужен доступный для чтения файл.") from exc
        except PyPdfError as exc:
            raise ValueError("Не удалось прочитать PDF. Проверьте целостность файла.") from exc
    elif suffix == ".docx":
        from docx import Document
        from docx.table import Table

        try:
            document = Document(path)
        except (BadZipFile, KeyError, SyntaxError) as exc:
            raise ValueError("Не удалось прочитать DOCX. Проверьте целостность файла.") from exc
        parts = []
        for block in document.iter_inner_content():
            if isinstance(block, Table):
                for row in block.rows:
                    cells = [cell.text for cell in row.cells]
                    if any(cell.strip() for cell in cells):
                        parts.append(" | ".join(cells))
            else:
                parts.append(block.text)
        pages = [Page("\n\n".join(parts))]
    else:
        raise ValueError(f"Неподдерживаемый формат {suffix!r}: нужны TXT, MD, PDF или DOCX")
    pages = [Page(text, page.page) for page in pages if (text := _clean(page.text))]
    if not pages:
        raise ValueError(
            "Документ не содержит текста. Для сканированного PDF сначала выполните OCR."
        )
    return pages


def chunk_pages(
    pages: list[Page], chunk_size: int = 1600, overlap: int = 200,
) -> list[Chunk]:
    if chunk_size <= 0 or not 0 <= overlap < chunk_size:
        raise ValueError("Нужно chunk_size > 0 и 0 <= overlap < chunk_size")
    chunks = []
    for page in pages:
        text = page.text.strip()
        start = 0
        while start < len(text):
            end = min(start + chunk_size, len(text))
            if end < len(text):
                # Не создаём короткие чанки из-за границы в самом начале окна.
                floor = start + max(chunk_size // 2, overlap + 1)
                for separator in ("\n\n", "\n", ". ", "; ", " "):
                    boundary = text.rfind(separator, floor, end)
                    if boundary != -1:
                        end = boundary + len(separator)
                        break
            fragment = text[start:end].strip()
            if fragment:
                chunks.append(Chunk(len(chunks), fragment, page.page))
            if end == len(text):
                break
            start = end - overlap
    return chunks


def markdown_chunks(pages, size):
    """Сохраняем путь заголовков и повторяем шапку длинной таблицы."""
    chunks = []
    for page in pages:
        headings = {}
        lines = []
        header = []

        def flush():
            if lines:
                body = "\n".join([*headings.values(), *lines])
                chunks.extend(Chunk(len(chunks), c.text, page.page)
                              for c in chunk_pages([Page(body)], size, 0))
                lines.clear()

        for line in page.text.splitlines():
            match = re.match(r"^(#{1,6})\s", line)
            if match:
                flush()
                level = len(match[1])
                headings = {n: h for n, h in headings.items() if n < level}
                headings[level] = line
                header = []
            elif line.strip() and line != "---":
                if not line.startswith("|"):
                    header = []
                if lines and len("\n".join([*headings.values(), *lines, line])) > size:
                    flush()
                    lines.extend(header)
                lines.append(line)
                if line.startswith("|") and len(header) < 2:
                    header.append(line)
        flush()
    return chunks
