"""
PDF Generation Service

This module provides server-side PDF generation using ReportLab.
It converts markdown content to PDF documents with proper formatting.
ReportLab is chosen for air-gapped environments as it has no external dependencies.
"""

import logging
import re
from typing import Optional
import markdown
from unidecode import unidecode
from markdown.extensions.tables import TableExtension
from markdown.extensions.fenced_code import FencedCodeExtension
from markdown.extensions.codehilite import CodeHiliteExtension
from markdown.extensions.extra import ExtraExtension
from fastapi import HTTPException
from reportlab.lib.pagesizes import letter, A4
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import inch
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, PageBreak, Table, TableStyle, ListFlowable, ListItem
from reportlab.lib import colors
from reportlab.lib.enums import TA_JUSTIFY, TA_LEFT, TA_CENTER, TA_RIGHT
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from io import BytesIO
from datetime import datetime
from bs4 import BeautifulSoup

from apex_backend.core.logging.structured_logging import get_logger

logger = get_logger(__name__)

# Register fonts
try:
    pdfmetrics.registerFont(TTFont('Helvetica', 'Helvetica'))
    pdfmetrics.registerFont(TTFont('Helvetica-Bold', 'Helvetica-Bold'))
    pdfmetrics.registerFont(TTFont('Courier', 'Courier'))
    pdfmetrics.registerFont(TTFont('Courier-Bold', 'Courier-Bold'))
    pdfmetrics.registerFont(TTFont('Times-Roman', 'Times-Roman'))
    pdfmetrics.registerFont(TTFont('Times-Bold', 'Times-Bold'))
except Exception as e:
    logger.warning(f"Font registration warning: {e}")

async def _strip_llm_preamble(content: str) -> tuple[str, str]:
    """
    Strip LLM preamble and extract title from first markdown heading.
    
    This function removes the LLM's disclaimer text and extracts the actual
    document title from the first markdown heading (# Title).
    
    Args:
        content: Raw LLM response content
    
    Returns:
        Tuple of (stripped_content, extracted_title)
    """
    # Find the first markdown heading
    match = re.search(r'^#\s+(.+)$', content, re.MULTILINE)
    if match:
        title = match.group(1).strip()
        # Strip markdown bold syntax from title (**text** -> text)
        title = re.sub(r'^\*\*(.+)\*\*$', r'\1', title)
        # Strip everything before the first heading
        stripped_content = content[match.start():]
        return stripped_content, title
    return content, "Document"


async def generate_pdf_from_markdown(
    content: str,
    title: str = "Document",
    filename: str = "response.pdf",
    base_url: str = "http://localhost"
) -> tuple[bytes, str]:
    """
    Generate PDF from markdown using ReportLab.

    Args:
        content: Markdown content
        title: Document title (ignored - title is extracted from first heading)
        filename: Output filename (ignored - filename is generated from extracted title)
        base_url: Base URL for relative links

    Returns:
        Tuple of (PDF bytes, output_filename)

    Raises:
        HTTPException: If PDF generation fails
    """
    # Strip LLM preamble and extract title from first heading
    content, extracted_title = await _strip_llm_preamble(content)
    
    # ALWAYS use extracted title from first heading (ignoring any title passed)
    final_title = extracted_title
    
    # Generate filename from extracted title (replace spaces with underscores, add .pdf)
    output_filename = f"{extracted_title.replace(' ', '_')}.pdf"

    # DEBUG LOGGING
    logger.info(
        "PDF Generation Started",
        extra={
            "content_length": len(content),
           
            "output_filename": output_filename,
            "content_preview": content[:200] + "..." if len(content) > 200 else content
        }
    )

    if not content or not content.strip():
        raise HTTPException(status_code=400, detail="Content cannot be empty")

    try:
        # Convert markdown to HTML
        html_content = markdown.markdown(
            content,
            extensions=[
                'extra',
                'tables',
                'fenced_code',
                'codehilite',
                'attr_list',
                'def_list',
                'footnotes',
                'md_in_html',
            ]
        )

        # Generate PDF using ReportLab
        logger.debug("Converting HTML to PDF with ReportLab")
        pdf_bytes = await _generate_pdf_with_reportlab(html_content, final_title)

        if not pdf_bytes:
            raise HTTPException(status_code=500, detail="PDF generation produced empty result")

        # DEBUG LOGGING - PDF Generation Complete
        logger.info(
            "PDF Generation Complete",
            extra={
                "pdf_size_bytes": len(pdf_bytes),
                "title": final_title,
                "output_filename": output_filename
            }
        )

        return pdf_bytes, output_filename

    except Exception as e:
        logger.error(f"Error generating PDF: {e}", exc_info=True)
        raise HTTPException(
            status_code=500,
            detail=f"PDF generation failed: {str(e)}"
        )

async def _generate_pdf_with_reportlab(html_content: str, title: str) -> bytes:
    """
    Generate PDF using ReportLab.

    Args:
        html_content: HTML content (from markdown conversion)
        title: Document title

    Returns:
        PDF bytes
    """
    # DEBUG LOGGING
    logger.debug(
        "ReportLab PDF Generation Started",
        extra={
            "html_length": len(html_content),
            "title": title,
            "html_preview": html_content[:300] + "..." if len(html_content) > 300 else html_content
        }
    )

    buffer = None
    try:
        # Create PDF buffer
        buffer = BytesIO()

        # Create document with A4 size
        doc = SimpleDocTemplate(
            buffer,
            pagesize=A4,
            title=title,
            author="NSE GPT",
            leftMargin=inch * 1.0,
            rightMargin=inch * 1.0,
            topMargin=inch * 1.0,
            bottomMargin=inch * 1.0,
        )

        # Get sample styles and create custom styles
        styles = getSampleStyleSheet()

        # Add custom styles with unique names
        styles.add(ParagraphStyle(
            name='PDFTitle',
            fontSize=24,
            leading=28,
            alignment=TA_CENTER,
            spaceAfter=30,
            fontName='Times-Bold',
            textColor=colors.HexColor('#16124a')
        ))

        styles.add(ParagraphStyle(
            name='PDFHeading1',
            fontSize=18,
            leading=22,
            spaceBefore=12,
            spaceAfter=6,
            fontName='Times-Bold',
            textColor=colors.HexColor('#2563eb')
        ))

        styles.add(ParagraphStyle(
            name='PDFHeading2',
            fontSize=16,
            leading=20,
            spaceBefore=10,
            spaceAfter=4,
            fontName='Times-Bold',
            textColor=colors.HexColor('#10b981')
        ))

        styles.add(ParagraphStyle(
            name='PDFHeading3',
            fontSize=14,
            leading=18,
            spaceBefore=8,
            spaceAfter=3,
            fontName='Times-Bold',
            textColor=colors.HexColor('#f59e0b')
        ))

        styles.add(ParagraphStyle(
            name='PDFCode',
            fontSize=10,
            fontName='Courier',
            leading=12,
            leftIndent=0,
            rightIndent=0,
            spaceBefore=6,
            spaceAfter=6,
            textColor=colors.black,
            backColor=colors.HexColor('#f3f4f6')
        ))

        styles.add(ParagraphStyle(
            name='PDFFootnote',
            fontSize=8,
            leading=9,
            spaceBefore=3,
            spaceAfter=3,
            textColor=colors.HexColor('#6b7280')
        ))

        # Parse HTML content using BeautifulSoup
        soup = BeautifulSoup(html_content, 'html.parser')

        # Create story (list of flowables)
        story = []

        # Add title
        story.append(Paragraph(title, styles['PDFTitle']))
        story.append(Spacer(1, 12))

        # Track if we've seen the first H1 (which is the title, already added above)
        first_h1_seen = False

        # Process all elements in order - use descendants to find ALL elements recursively
        for element in soup.descendants:
            if not hasattr(element, 'name'):
                continue  # Skip NavigableString nodes
            
            if element.name == 'h1':
                if not first_h1_seen:
                    # Skip the first H1 as it's the same as the title already added
                    first_h1_seen = True
                    continue
                # Add subsequent H1s as section headings
                story.append(Paragraph(element.get_text(), styles['PDFHeading1']))
                story.append(Spacer(1, 6))
            elif element.name == 'h2':
                story.append(Paragraph(element.get_text(), styles['PDFHeading2']))
                story.append(Spacer(1, 6))
            elif element.name == 'h3':
                story.append(Paragraph(element.get_text(), styles['PDFHeading3']))
                story.append(Spacer(1, 6))
            elif element.name == 'p':
                # Use get_text() to properly extract all text content
                text = element.get_text()
                # Normalize Unicode characters to ASCII using unidecode
                text = unidecode(text)
                story.append(Paragraph(text, styles['Normal']))
                story.append(Spacer(1, 6))
            elif element.name == 'ul':
                bullet_list = ListFlowable(
                    [
                        ListItem(
                            Paragraph(
                                unidecode(li.get_text()),
                                styles['Normal']
                            )
                        )
                        for li in element.find_all('li')
                    ],
                    bulletType='bullet',
                    start='•'
                )
                story.append(bullet_list)
                story.append(Spacer(1, 6))
            elif element.name == 'ol':
                numbered_list = ListFlowable(
                    [
                        ListItem(
                            Paragraph(
                                unidecode(li.get_text()),
                                styles['Normal']
                            )
                        )
                        for li in element.find_all('li')
                    ],
                    bulletType='1',
                    start=1
                )
                story.append(numbered_list)
                story.append(Spacer(1, 6))
            elif element.name == 'pre':
                code_text = element.get_text()
                # Normalize Unicode characters in code blocks
                code_text = unidecode(code_text)
                story.append(Paragraph(code_text, styles['PDFCode']))
                story.append(Spacer(1, 6))
            elif element.name == 'code' and element.parent and element.parent.name != 'pre':
                # Inline code
                code_text = element.get_text()
                # Normalize Unicode characters in inline code
                code_text = unidecode(code_text)
                story.append(Paragraph(f'<font name="Courier">{code_text}</font>', styles['Normal']))
                story.append(Spacer(1, 6))
            elif element.name == 'table':
                # Create table
                table_data = []
                for row in element.find_all('tr'):
                    row_data = []
                    for cell in row.find_all('th'):
                        text = cell.get_text()
                        # Normalize Unicode characters in table headers
                        text = unidecode(text)
                        row_data.append(Paragraph(text, styles['Heading3']))
                    for cell in row.find_all('td'):
                        text = cell.get_text()
                        # Normalize Unicode characters in table cells
                        text = unidecode(text)
                        row_data.append(Paragraph(text, styles['Normal']))
                    table_data.append(row_data)

                if table_data:
                    table_style = TableStyle([
                        ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#16124a')),
                        ('TEXTCOLOR', (0, 0), (-1, 0), colors.HexColor('#ffffff')),
                        ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
                        ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
                        ('FONTSIZE', (0, 0), (-1, 0), 11),
                        ('BOTTOMPADDING', (0, 0), (-1, 0), 12),
                        ('BACKGROUND', (0, 1), (-1, -1), colors.HexColor('#f5f5f5')),
                        ('GRID', (0, 0), (-1, -1), 1, colors.HexColor('#cccccc')),
                    ])
                    table = Table(table_data, style=table_style)
                    story.append(table)
                    story.append(Spacer(1, 12))

        # Add footer
        story.append(Spacer(1, 20))
        footer_text = f"Generated on {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}"
        # Normalize Unicode characters in footer
        footer_text = unidecode(footer_text)
        story.append(Paragraph(footer_text, styles['PDFFootnote']))
        story.append(Spacer(1, 12))

        # Build the PDF
        doc.build(story)

        # Get the PDF bytes
        pdf_bytes = buffer.getvalue()
        buffer.close()

        # DEBUG LOGGING
        logger.debug(
            "ReportLab PDF Generation Complete",
            extra={
                "pdf_size_bytes": len(pdf_bytes),
                "title": title
            }
        )

        return pdf_bytes

    except Exception as e:
        logger.error(f"ReportLab PDF generation error: {e}", exc_info=True)
        if buffer:
            try:
                buffer.close()
            except:
                pass
        raise

def test_pdf_generation() -> None:
    """
    Test PDF generation with sample content.
    """
    sample_markdown = """
# Sample Document

This is a **sample** document to test PDF generation.

## Features

- **Markdown support**: Headers, lists, tables
- **Code blocks**: ```python
print("Hello, World!")
```

## Conclusion

This document demonstrates the PDF generation capabilities.
    """

    try:
        import asyncio
        pdf_bytes = asyncio.run(generate_pdf_from_markdown(
            content=sample_markdown,
            title="Test Document",
            filename="test.pdf"
        ))

        print(f"Successfully generated PDF ({len(pdf_bytes)} bytes)")
        return True

    except Exception as e:
        print(f"PDF generation test failed: {e}")
        return False

if __name__ == "__main__":
    # Run test if executed directly
    test_pdf_generation()