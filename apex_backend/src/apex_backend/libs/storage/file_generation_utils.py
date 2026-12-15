"""
File generation utilities for text, Excel, and Word document generation.

This module provides functions to generate various file formats from content
and markdown text.
"""

import io
import re
from typing import Optional, Dict, Any, List, Tuple
from datetime import datetime

# Text file generation
def generate_text_file(
    content: str,
    filename: str = "generated.txt",
    title: Optional[str] = None,
) -> Tuple[bytes, str]:
    """
    Generate a text file from the provided content.

    Args:
        content: The text content
        filename: Output filename (default: generated.txt)
        title: Optional title for the document

    Returns:
        Tuple of (file_bytes, output_filename)
    """
    output_filename = filename

    # Build the text content
    text_content = []
    if title:
        text_content.append(f"={title}=")
        text_content.append("")

    text_content.append(content)

    text_bytes = "\n".join(text_content).encode("utf-8")
    return text_bytes, output_filename

# Excel file generation
def generate_excel_file(
    sheets_data: List[Dict[str, Any]],
    filename: str = "generated.xlsx",
) -> Tuple[bytes, str]:
    """
    Generate an Excel file from structured data.

    Args:
        sheets_data: List of sheet dictionaries with 'name', 'headers', and 'rows'
        filename: Output filename (default: generated.xlsx)

    Returns:
        Tuple of (file_bytes, output_filename)
    """
    from openpyxl import Workbook
    from openpyxl.utils import get_column_letter

    output_filename = filename
    wb = Workbook()

    for sheet_info in sheets_data:
        sheet_name = sheet_info.get("name", "Sheet1")
        headers = sheet_info.get("headers", [])
        rows = sheet_info.get("rows", [])

        # Create or get worksheet
        if sheet_name in wb.sheetnames:
            ws = wb[sheet_name]
        else:
            ws = wb.create_sheet(title=sheet_name[:31])  # Excel limit: 31 chars

        # Write headers
        if headers:
            for col_idx, header in enumerate(headers, 1):
                ws.cell(row=1, column=col_idx, value=str(header))

        # Write data rows
        for row_idx, row_data in enumerate(rows, 2):
            for col_idx, cell_value in enumerate(row_data, 1):
                ws.cell(row=row_idx, column=col_idx, value=cell_value)

        # Auto-adjust column widths
        for col_idx in range(1, len(headers) + 1):
            max_length = max(
                len(str(cell.value)) if cell.value else 0
                for cell in ws.columns[col_idx - 1]
            )
            adjusted_width = min(max_length + 2, 50)  # Max width: 50
            ws.column_dimensions[get_column_letter(col_idx)].width = adjusted_width

    # Remove default sheet if it exists and is empty
    if "Sheet" in wb.sheetnames and len(wb["Sheet"]._cells) == 0:
        del wb["Sheet"]

    # Save to bytes
    excel_bytes_io = io.BytesIO()
    wb.save(excel_bytes_io)
    excel_bytes = excel_bytes_io.getvalue()
    excel_bytes_io.close()

    return excel_bytes, output_filename

# Word document generation
def generate_word_file(
    title: str,
    content: str,
    sections: Optional[List[Dict[str, Any]]] = None,
    filename: str = "generated.docx",
) -> Tuple[bytes, str]:
    """
    Generate a Word document from the provided content.

    Args:
        title: Document title
        content: The main content text
        sections: Optional structured sections (heading, paragraphs)
        filename: Output filename (default: generated.docx)

    Returns:
        Tuple of (file_bytes, output_filename)
    """
    from docx import Document
    from docx.shared import Pt
    from docx.enum.text import WD_PARAGRAPH_ALIGNMENT

    output_filename = filename
    doc = Document()

    # Add title
    title_paragraph = doc.add_heading(title, level=1)
    title_paragraph.alignment = WD_PARAGRAPH_ALIGNMENT.CENTER

    # Add main content
    if content:
        doc.add_paragraph(content)

    # Add sections if provided
    if sections:
        for section in sections:
            section_title = section.get("heading", "")
            section_content = section.get("paragraphs", [])

            if section_title:
                doc.add_heading(section_title, level=2)

            for paragraph in section_content:
                doc.add_paragraph(paragraph)

    # Save to bytes
    word_bytes_io = io.BytesIO()
    doc.save(word_bytes_io)
    word_bytes = word_bytes_io.getvalue()
    word_bytes_io.close()

    return word_bytes, output_filename

# Markdown to text conversion
def generate_text_from_markdown(
    title: str,
    text: str,
    filename: str = "generated.txt",
) -> Tuple[bytes, str]:
    """
    Generate a text file from markdown text.

    Args:
        title: Document title
        text: Markdown content
        filename: Output filename (default: generated.txt)

    Returns:
        Tuple of (file_bytes, output_filename)
    """
    # Convert markdown to plain text
    plain_text = markdown_to_text(text)

    # Add title if provided
    if title:
        plain_text = f"={title}=\n\n{plain_text}"

    text_bytes = plain_text.encode("utf-8")
    return text_bytes, filename

# Markdown to Excel conversion
def generate_excel_from_markdown(
    text: str,
    filename: str = "generated.xlsx",
) -> Tuple[bytes, str]:
    """
    Generate an Excel file from markdown tables.

    Args:
        text: Markdown text containing tables
        filename: Output filename (default: generated.xlsx)

    Returns:
        Tuple of (file_bytes, output_filename)
    """
    from openpyxl import Workbook

    # Extract tables from markdown
    tables = extract_markdown_tables(text)
    if not tables:
        return b"", filename

    output_filename = filename
    wb = Workbook()
    ws = wb.active
    ws.title = "Markdown Tables"

    # Write each table to a separate sheet
    for table_idx, table in enumerate(tables):
        if table_idx > 0:
            ws = wb.create_sheet(title=f"Table{table_idx + 1}")

        # Write table headers
        for col_idx, header in enumerate(table[0], 1):
            ws.cell(row=1, column=col_idx, value=str(header))

        # Write table rows
        for row_idx, row_data in enumerate(table[1:], 2):
            for col_idx, cell_value in enumerate(row_data, 1):
                ws.cell(row=row_idx, column=col_idx, value=str(cell_value))

    # Save to bytes
    excel_bytes_io = io.BytesIO()
    wb.save(excel_bytes_io)
    excel_bytes = excel_bytes_io.getvalue()
    excel_bytes_io.close()

    return excel_bytes, output_filename

# Markdown to Word conversion
def generate_word_from_markdown(
    title: str,
    text: str,
    filename: str = "generated.docx",
) -> Tuple[bytes, str]:
    """
    Generate a Word document from markdown text.

    Args:
        title: Document title
        text: Markdown content
        filename: Output filename (default: generated.docx)

    Returns:
        Tuple of (file_bytes, output_filename)
    """
    from docx import Document
    from docx.shared import Pt
    from docx.enum.text import WD_PARAGRAPH_ALIGNMENT

    output_filename = filename
    doc = Document()

    # Add title
    title_paragraph = doc.add_heading(title, level=1)
    title_paragraph.alignment = WD_PARAGRAPH_ALIGNMENT.CENTER

    # Convert markdown to Word document
    markdown_to_word(doc, text)

    # Save to bytes
    word_bytes_io = io.BytesIO()
    doc.save(word_bytes_io)
    word_bytes = word_bytes_io.getvalue()
    word_bytes_io.close()

    return word_bytes, output_filename

# Helper function: Convert markdown to plain text
def markdown_to_text(markdown: str) -> str:
    """
    Convert markdown text to plain text.

    Args:
        markdown: Markdown formatted text

    Returns:
        Plain text version
    """
    text = markdown

    # Remove code blocks
    text = re.sub(r'```.*?```', '', text, flags=re.DOTALL)

    # Remove inline code
    text = re.sub(r'`([^`]+)`', r'\1', text)

    # Remove headers
    text = re.sub(r'^#+\s+(.*)$', r'\1', text, flags=re.MULTILINE)
    text = re.sub(r'^\s*[-*]\s+(.*)$', r'\1', text, flags=re.MULTILINE)

    # Remove bold/italic markers
    text = re.sub(r'(\*\*|__)(.*?)\1', r'\2', text)
    text = re.sub(r'(\*|_)(.*?)\1', r'\2', text)

    # Remove links
    text = re.sub(r'\[(.*?)\]\(.*?\)', r'\1', text)

    # Remove images
    text = re.sub(r'!\[.*?\]\(.*?\)', '', text)

    # Remove horizontal rules
    text = re.sub(r'^\s*[-*_]{3,}\s*$', '', text, flags=re.MULTILINE)

    # Remove blockquotes
    text = re.sub(r'^\s*>\s+(.*)$', r'\1', text, flags=re.MULTILINE)

    # Remove HTML tags
    text = re.sub(r'<[^>]+>', '', text)

    # Normalize whitespace
    text = re.sub(r'\n{3,}', '\n\n', text)
    text = re.sub(r'[ \t]+', ' ', text)

    return text.strip()

# Helper function: Extract tables from markdown
def extract_markdown_tables(markdown: str) -> List[List[List[str]]]:
    """
    Extract tables from markdown text.

    Args:
        markdown: Markdown text containing tables

    Returns:
        List of tables, where each table is a list of rows, and each row is a list of cells
    """
    tables = []
    lines = markdown.split('\n')
    current_table = []
    in_table = False

    for line in lines:
        # Check if line starts a table (pipe followed by content)
        if line.strip().startswith('|') and '|' in line[1:]:
            cells = [cell.strip() for cell in line.split('|')[1:-1]]
            if cells:  # Only add if there are cells
                current_table.append(cells)
                in_table = True
        else:
            if in_table and current_table:
                tables.append(current_table)
                current_table = []
                in_table = False

    # Add the last table if exists
    if in_table and current_table:
        tables.append(current_table)

    return tables

# Helper function: Convert markdown to Word document
def markdown_to_word(doc, markdown: str):
    """
    Convert markdown text to Word document structure.

    Args:
        doc: docx.Document object
        markdown: Markdown formatted text
    """
    lines = markdown.split('\n')
    current_paragraph = None
    in_list = False
    list_level = 0

    for line in lines:
        stripped = line.strip()

        # Headers
        if stripped.startswith('#'):
            level = stripped.count('#')
            text = stripped[level:].strip()
            doc.add_heading(text, level=min(level, 3))
            continue

        # Horizontal rule
        if stripped in ['---', '***', '___']:
            doc.add_paragraph("---")
            continue

        # Code blocks
        if stripped.startswith('```'):
            if current_paragraph and current_paragraph.text:
                doc.add_paragraph(current_paragraph.text)
                current_paragraph = None
            continue

        # Lists
        if stripped.startswith(('- ', '* ', '+ ')):
            if not in_list:
                in_list = True
                list_level = 1
            text = stripped[2:].strip()
            doc.add_paragraph(text, style='List Bullet')
            continue
        elif stripped.startswith(('1. ', '2. ', '3. ', '4. ', '5. ', '6. ', '7. ', '8. ', '9. ')):
            if not in_list:
                in_list = True
                list_level = 1
            text = stripped[3:].strip()
            doc.add_paragraph(text, style='List Number')
            continue
        else:
            in_list = False

        # Regular text
        if stripped:
            if current_paragraph is None:
                current_paragraph = doc.add_paragraph(stripped)
            else:
                current_paragraph.add_run('\n' + stripped)
        else:
            if current_paragraph and current_paragraph.text:
                doc.add_paragraph(current_paragraph.text)
                current_paragraph = None

    # Add the last paragraph if exists
    if current_paragraph and current_paragraph.text:
        doc.add_paragraph(current_paragraph.text)