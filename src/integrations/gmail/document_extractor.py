"""Deterministic document text extraction for Gmail attachments."""

from __future__ import annotations

import csv
import io
import os
import zipfile
from dataclasses import dataclass

from docx import Document
from docx.opc.exceptions import PackageNotFoundError
from openpyxl import load_workbook
from openpyxl.utils.exceptions import InvalidFileException
from pypdf import PdfReader

from src.integrations.gmail.models import (
    GmailAttachmentDownload,
    GmailDocumentExtractionResult,
)

DEFAULT_GMAIL_MAX_EXTRACTED_TEXT_CHARS = 500000
DEFAULT_GMAIL_MAX_XLSX_SHEETS = 20
DEFAULT_GMAIL_MAX_XLSX_ROWS_PER_SHEET = 5000
DEFAULT_GMAIL_MAX_XLSX_COLUMNS = 200
DEFAULT_GMAIL_MAX_PDF_PAGES = 500

MIN_GMAIL_MAX_EXTRACTED_TEXT_CHARS = 1
MAX_GMAIL_MAX_EXTRACTED_TEXT_CHARS = 5000000
MIN_GMAIL_MAX_XLSX_SHEETS = 1
MAX_GMAIL_MAX_XLSX_SHEETS = 100
MIN_GMAIL_MAX_XLSX_ROWS_PER_SHEET = 1
MAX_GMAIL_MAX_XLSX_ROWS_PER_SHEET = 100000
MIN_GMAIL_MAX_XLSX_COLUMNS = 1
MAX_GMAIL_MAX_XLSX_COLUMNS = 1000
MIN_GMAIL_MAX_PDF_PAGES = 1
MAX_GMAIL_MAX_PDF_PAGES = 5000

MAX_OFFICE_ZIP_ENTRIES = 10000
MAX_OFFICE_UNCOMPRESSED_BYTES = 100 * 1024 * 1024
MAX_OFFICE_ZIP_ENTRY_BYTES = 50 * 1024 * 1024
MAX_OFFICE_ZIP_COMPRESSION_RATIO = 100

DOCUMENT_TYPE_PDF = "pdf"
DOCUMENT_TYPE_DOCX = "docx"
DOCUMENT_TYPE_XLSX = "xlsx"
DOCUMENT_TYPE_TEXT = "txt"
DOCUMENT_TYPE_CSV = "csv"
DOCUMENT_TYPE_UNSUPPORTED = "unsupported"


class GmailDocumentExtractionError(RuntimeError):
    """Raised when deterministic document extraction cannot be completed."""


class GmailDocumentExtractionConfigurationError(GmailDocumentExtractionError):
    """Raised when document extraction configuration is invalid."""


@dataclass(frozen=True)
class GmailDocumentExtractionConfig:
    """Validated document extraction limits."""

    max_extracted_text_chars: int = DEFAULT_GMAIL_MAX_EXTRACTED_TEXT_CHARS
    max_xlsx_sheets: int = DEFAULT_GMAIL_MAX_XLSX_SHEETS
    max_xlsx_rows_per_sheet: int = DEFAULT_GMAIL_MAX_XLSX_ROWS_PER_SHEET
    max_xlsx_columns: int = DEFAULT_GMAIL_MAX_XLSX_COLUMNS
    max_pdf_pages: int = DEFAULT_GMAIL_MAX_PDF_PAGES


class GmailDocumentExtractionService:
    """Extract embedded text from supported Gmail attachment bytes."""

    def __init__(
        self,
        config: GmailDocumentExtractionConfig | None = None,
    ) -> None:
        self.config = config or GmailDocumentExtractionConfig()

    @classmethod
    def from_env(cls) -> "GmailDocumentExtractionService":
        """Create the service from validated environment configuration."""

        return cls(config_from_env())

    def extract(
        self,
        download: GmailAttachmentDownload,
    ) -> GmailDocumentExtractionResult:
        """Extract deterministic text from supported downloaded attachment bytes."""

        document_type = detect_document_type(download.filename, download.mime_type)
        if document_type == DOCUMENT_TYPE_PDF:
            return self._extract_pdf(download)
        if document_type == DOCUMENT_TYPE_DOCX:
            return self._extract_docx(download)
        if document_type == DOCUMENT_TYPE_XLSX:
            return self._extract_xlsx(download)
        if document_type == DOCUMENT_TYPE_TEXT:
            return self._extract_text(download, document_type)
        if document_type == DOCUMENT_TYPE_CSV:
            return self._extract_csv(download)
        return self._result(
            download,
            detected_document_type=DOCUMENT_TYPE_UNSUPPORTED,
            extracted_text="",
            warnings=["Unsupported attachment type for deterministic text extraction."],
            extraction_status="unsupported",
        )

    def _extract_pdf(
        self,
        download: GmailAttachmentDownload,
    ) -> GmailDocumentExtractionResult:
        warnings: list[str] = []
        try:
            reader = PdfReader(io.BytesIO(download.content), strict=False)
            if reader.is_encrypted:
                return self._result(
                    download,
                    detected_document_type=DOCUMENT_TYPE_PDF,
                    extracted_text="",
                    warnings=["PDF is encrypted and cannot be extracted safely."],
                    extraction_status="failed",
                )
            page_count = len(reader.pages)
            budget = _TextBudget(self.config.max_extracted_text_chars)
            pages_to_extract = min(page_count, self.config.max_pdf_pages)
            if page_count > self.config.max_pdf_pages:
                warnings.append("PDF page limit reached; remaining pages were skipped.")
            for page_index in range(pages_to_extract):
                if page_index > 0 and not budget.append("\n\n"):
                    break
                if not budget.append(reader.pages[page_index].extract_text() or ""):
                    break
        except Exception:
            return self._failed_document(download, DOCUMENT_TYPE_PDF, "PDF is malformed or unreadable.")
        text = budget.text()
        warnings.extend(budget.warnings())
        if not text.strip():
            warnings.append("PDF contains no extractable embedded text. OCR is not enabled.")
        return self._result(
            download,
            detected_document_type=DOCUMENT_TYPE_PDF,
            extracted_text=text,
            page_count=page_count,
            warnings=warnings,
        )

    def _extract_docx(
        self,
        download: GmailAttachmentDownload,
    ) -> GmailDocumentExtractionResult:
        try:
            _validate_office_zip(download.content)
            document = Document(io.BytesIO(download.content))
            budget = _TextBudget(self.config.max_extracted_text_chars)
            first_block = True
            for block in _iter_docx_body_blocks(document):
                if block:
                    if not first_block and not budget.append("\n"):
                        break
                    first_block = False
                    if not budget.append(block):
                        break
            return self._result(
                download,
                detected_document_type=DOCUMENT_TYPE_DOCX,
                extracted_text=budget.text(),
                warnings=budget.warnings(),
            )
        except (
            PackageNotFoundError,
            zipfile.BadZipFile,
            KeyError,
            ValueError,
            OSError,
        ):
            return self._failed_document(download, DOCUMENT_TYPE_DOCX, "DOCX is malformed or unreadable.")

    def _extract_xlsx(
        self,
        download: GmailAttachmentDownload,
    ) -> GmailDocumentExtractionResult:
        warnings: list[str] = []
        workbook = None
        try:
            _validate_office_zip(download.content)
            workbook = load_workbook(
                io.BytesIO(download.content),
                read_only=True,
                data_only=True,
                keep_links=False,
            )
            sheet_names = workbook.sheetnames[: self.config.max_xlsx_sheets]
            if len(workbook.sheetnames) > self.config.max_xlsx_sheets:
                warnings.append("XLSX sheet limit reached; remaining sheets were skipped.")
            budget = _TextBudget(self.config.max_extracted_text_chars)
            first_sheet = True
            for sheet_name in sheet_names:
                if budget.is_full:
                    break
                worksheet = workbook[sheet_name]
                if not first_sheet and not budget.append("\n\n"):
                    break
                first_sheet = False
                if not budget.append(f"[Sheet: {sheet_name}]"):
                    break
                row_count = 0
                for row in worksheet.iter_rows(values_only=True):
                    row_count += 1
                    if row_count > self.config.max_xlsx_rows_per_sheet:
                        warnings.append(
                            f"XLSX row limit reached for sheet {sheet_name}; remaining rows were skipped."
                        )
                        break
                    values = list(row[: self.config.max_xlsx_columns])
                    if len(row) > self.config.max_xlsx_columns:
                        warnings.append(
                            f"XLSX column limit reached for sheet {sheet_name}; remaining columns were skipped."
                        )
                    if not budget.append("\n"):
                        break
                    if not budget.append("\t".join(_cell_to_text(value) for value in values)):
                        break
                if budget.is_full:
                    break
            if _xlsx_contains_formula(download.content):
                warnings.append("XLSX formulas were not evaluated; stored values only were extracted.")
            warnings.extend(budget.warnings())
            return self._result(
                download,
                detected_document_type=DOCUMENT_TYPE_XLSX,
                extracted_text=budget.text(),
                sheet_names=sheet_names,
                warnings=warnings,
            )
        except (
            InvalidFileException,
            zipfile.BadZipFile,
            KeyError,
            ValueError,
            OSError,
        ):
            return self._failed_document(download, DOCUMENT_TYPE_XLSX, "XLSX is malformed or unreadable.")
        finally:
            if workbook is not None:
                workbook.close()

    def _extract_text(
        self,
        download: GmailAttachmentDownload,
        document_type: str,
    ) -> GmailDocumentExtractionResult:
        text, warnings = _decode_text_bytes(download.content)
        budget = _TextBudget(self.config.max_extracted_text_chars)
        budget.append(text)
        warnings.extend(budget.warnings())
        return self._result(
            download,
            detected_document_type=document_type,
            extracted_text=budget.text(),
            warnings=warnings,
        )

    def _extract_csv(
        self,
        download: GmailAttachmentDownload,
    ) -> GmailDocumentExtractionResult:
        text, warnings = _decode_text_bytes(download.content)
        try:
            budget = _TextBudget(self.config.max_extracted_text_chars)
            first_row = True
            for row in csv.reader(io.StringIO(text)):
                if not first_row and not budget.append("\n"):
                    break
                first_row = False
                if not budget.append(",".join(row)):
                    break
            text = budget.text()
            warnings.extend(budget.warnings())
        except csv.Error:
            warnings.append("CSV content could not be parsed strictly; decoded text was returned.")
            budget = _TextBudget(self.config.max_extracted_text_chars)
            budget.append(text)
            text = budget.text()
            warnings.extend(budget.warnings())
        return self._result(
            download,
            detected_document_type=DOCUMENT_TYPE_CSV,
            extracted_text=text,
            warnings=warnings,
        )

    def _failed_document(
        self,
        download: GmailAttachmentDownload,
        document_type: str,
        warning: str,
    ) -> GmailDocumentExtractionResult:
        return self._result(
            download,
            detected_document_type=document_type,
            extracted_text="",
            warnings=[warning],
            extraction_status="failed",
        )

    def _result(
        self,
        download: GmailAttachmentDownload,
        *,
        detected_document_type: str,
        extracted_text: str,
        page_count: int | None = None,
        sheet_names: list[str] | None = None,
        warnings: list[str] | None = None,
        extraction_status: str | None = None,
    ) -> GmailDocumentExtractionResult:
        all_warnings = _dedupe_warnings(warnings or [])
        status = extraction_status
        if status is None:
            status = "completed_with_warnings" if all_warnings else "completed"
        return GmailDocumentExtractionResult(
            message_id=download.message_id,
            attachment_id=download.attachment_id,
            filename=download.filename,
            mime_type=download.mime_type,
            detected_document_type=detected_document_type,
            extracted_text=extracted_text,
            page_count=page_count,
            sheet_names=list(sheet_names or []),
            warnings=all_warnings,
            extraction_status=status,
        )


def config_from_env() -> GmailDocumentExtractionConfig:
    """Load and validate deterministic document extraction limits from env."""

    return GmailDocumentExtractionConfig(
        max_extracted_text_chars=_int_from_env(
            "GMAIL_MAX_EXTRACTED_TEXT_CHARS",
            DEFAULT_GMAIL_MAX_EXTRACTED_TEXT_CHARS,
            MIN_GMAIL_MAX_EXTRACTED_TEXT_CHARS,
            MAX_GMAIL_MAX_EXTRACTED_TEXT_CHARS,
        ),
        max_xlsx_sheets=_int_from_env(
            "GMAIL_MAX_XLSX_SHEETS",
            DEFAULT_GMAIL_MAX_XLSX_SHEETS,
            MIN_GMAIL_MAX_XLSX_SHEETS,
            MAX_GMAIL_MAX_XLSX_SHEETS,
        ),
        max_xlsx_rows_per_sheet=_int_from_env(
            "GMAIL_MAX_XLSX_ROWS_PER_SHEET",
            DEFAULT_GMAIL_MAX_XLSX_ROWS_PER_SHEET,
            MIN_GMAIL_MAX_XLSX_ROWS_PER_SHEET,
            MAX_GMAIL_MAX_XLSX_ROWS_PER_SHEET,
        ),
        max_xlsx_columns=_int_from_env(
            "GMAIL_MAX_XLSX_COLUMNS",
            DEFAULT_GMAIL_MAX_XLSX_COLUMNS,
            MIN_GMAIL_MAX_XLSX_COLUMNS,
            MAX_GMAIL_MAX_XLSX_COLUMNS,
        ),
        max_pdf_pages=_int_from_env(
            "GMAIL_MAX_PDF_PAGES",
            DEFAULT_GMAIL_MAX_PDF_PAGES,
            MIN_GMAIL_MAX_PDF_PAGES,
            MAX_GMAIL_MAX_PDF_PAGES,
        ),
    )


def detect_document_type(filename: str, mime_type: str) -> str:
    """Return a deterministic document type from safe metadata."""

    name = filename.lower()
    media_type = mime_type.lower()
    if media_type == "application/pdf" or name.endswith(".pdf"):
        return DOCUMENT_TYPE_PDF
    if (
        media_type
        == "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
        or name.endswith(".docx")
    ):
        return DOCUMENT_TYPE_DOCX
    if (
        media_type
        == "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        or name.endswith(".xlsx")
    ):
        return DOCUMENT_TYPE_XLSX
    if media_type == "text/csv" or name.endswith(".csv"):
        return DOCUMENT_TYPE_CSV
    if media_type == "text/plain" or name.endswith(".txt"):
        return DOCUMENT_TYPE_TEXT
    return DOCUMENT_TYPE_UNSUPPORTED


def gmail_document_extraction_result_to_dict(
    result: GmailDocumentExtractionResult,
) -> dict[str, object]:
    """Serialize document extraction results for API responses."""

    return {
        "message_id": result.message_id,
        "attachment_id": result.attachment_id,
        "filename": result.filename,
        "mime_type": result.mime_type,
        "detected_document_type": result.detected_document_type,
        "extracted_text": result.extracted_text,
        "page_count": result.page_count,
        "sheet_names": list(result.sheet_names),
        "warnings": list(result.warnings),
        "extraction_status": result.extraction_status,
    }


def _int_from_env(
    name: str,
    default: int,
    minimum: int,
    maximum: int,
) -> int:
    raw_value = os.getenv(name, str(default)).strip()
    try:
        value = int(raw_value)
    except ValueError as exc:
        raise GmailDocumentExtractionConfigurationError(
            f"{name} must be an integer between {minimum} and {maximum}."
        ) from exc
    if not minimum <= value <= maximum:
        raise GmailDocumentExtractionConfigurationError(
            f"{name} must be between {minimum} and {maximum}."
        )
    return value


class _TextBudget:
    """Progressive text collector with a hard character budget."""

    def __init__(self, max_chars: int) -> None:
        self.max_chars = max_chars
        self.parts: list[str] = []
        self.current_chars = 0
        self.is_full = False
        self.was_truncated = False

    def append(self, value: str) -> bool:
        if not value:
            return not self.is_full
        if self.is_full:
            self.was_truncated = True
            return False
        remaining = self.max_chars - self.current_chars
        if len(value) > remaining:
            if remaining > 0:
                self.parts.append(value[:remaining])
                self.current_chars += remaining
            self.is_full = True
            self.was_truncated = True
            return False
        self.parts.append(value)
        self.current_chars += len(value)
        if self.current_chars >= self.max_chars:
            self.is_full = True
        return True

    def text(self) -> str:
        return "".join(self.parts)

    def warnings(self) -> list[str]:
        if not self.was_truncated:
            return []
        return ["Extracted text was truncated at the configured character limit."]


def _decode_text_bytes(content: bytes) -> tuple[str, list[str]]:
    warnings: list[str] = []
    for encoding in ("utf-8-sig", "utf-8", "cp1252", "latin-1"):
        try:
            text = content.decode(encoding)
            if encoding not in {"utf-8-sig", "utf-8"}:
                warnings.append(f"Text content was decoded with fallback encoding {encoding}.")
            return text.replace("\r\n", "\n").replace("\r", "\n"), warnings
        except UnicodeDecodeError:
            continue
    return content.decode("utf-8", errors="replace"), [
        "Text content contained malformed bytes and was decoded with replacement characters."
    ]


def _validate_office_zip(content: bytes) -> None:
    with zipfile.ZipFile(io.BytesIO(content)) as archive:
        entries = [entry for entry in archive.infolist() if not entry.is_dir()]
        if len(entries) > MAX_OFFICE_ZIP_ENTRIES:
            raise ValueError("Office document contains too many zip entries.")
        total_uncompressed = sum(entry.file_size for entry in entries)
        if total_uncompressed > MAX_OFFICE_UNCOMPRESSED_BYTES:
            raise ValueError("Office document uncompressed size exceeds the safety limit.")
        total_compressed = sum(entry.compress_size for entry in entries)
        if any(entry.file_size > MAX_OFFICE_ZIP_ENTRY_BYTES for entry in entries):
            raise ValueError("Office document zip entry exceeds the safety limit.")
        if any(entry.compress_size == 0 and entry.file_size > 0 for entry in entries):
            raise ValueError("Office document compression ratio is suspicious.")
        if total_compressed > 0:
            aggregate_ratio = total_uncompressed / total_compressed
            if aggregate_ratio > MAX_OFFICE_ZIP_COMPRESSION_RATIO:
                raise ValueError("Office document compression ratio is suspicious.")
        for entry in entries:
            if entry.compress_size <= 0:
                continue
            if entry.file_size / entry.compress_size > MAX_OFFICE_ZIP_COMPRESSION_RATIO:
                raise ValueError("Office document compression ratio is suspicious.")


def _iter_docx_body_blocks(document: Document):
    body = document.element.body
    for child in body.iterchildren():
        tag = child.tag.rsplit("}", 1)[-1]
        if tag == "p":
            text = "".join(node.text or "" for node in child.iter() if node.tag.endswith("}t"))
            if text:
                yield text
        elif tag == "tbl":
            for row in child.iter():
                if not row.tag.endswith("}tr"):
                    continue
                cells = []
                for cell in row.iter():
                    if not cell.tag.endswith("}tc"):
                        continue
                    cells.append(
                        " ".join(
                            node.text or ""
                            for node in cell.iter()
                            if node.tag.endswith("}t") and node.text
                        ).strip()
                    )
                if any(cells):
                    yield "\t".join(cells)


def _cell_to_text(value: object) -> str:
    if value is None:
        return ""
    return str(value)


def _xlsx_contains_formula(content: bytes) -> bool:
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            for name in archive.namelist():
                if name.startswith("xl/worksheets/") and name.endswith(".xml"):
                    with archive.open(name) as file:
                        if b"<f" in file.read():
                            return True
    except (zipfile.BadZipFile, OSError):
        return False
    return False


def _dedupe_warnings(warnings: list[str]) -> list[str]:
    seen: set[str] = set()
    deduped: list[str] = []
    for warning in warnings:
        if warning in seen:
            continue
        seen.add(warning)
        deduped.append(warning)
    return deduped
