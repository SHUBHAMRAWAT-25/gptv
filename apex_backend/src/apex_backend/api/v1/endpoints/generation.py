"""
API Endpoints for Text, Excel, and Word Document Generation

This module provides FastAPI endpoints for generating text files, Excel spreadsheets,
and Word documents based on the reference implementation.
"""

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse, JSONResponse
from pydantic import BaseModel
import logging
from typing import Optional, Dict, Any, List
from datetime import datetime
import json

from apex_backend.core import code_generation_policy as code_policy
from apex_backend.libs.storage.file_generation_utils import (
    generate_text_file,
    generate_excel_file,
    generate_word_file,
    generate_excel_from_markdown,
    generate_word_from_markdown,
    generate_text_from_markdown,
)
from apex_backend.libs.pdf.generation import generate_pdf_from_markdown
from apex_backend.core.logging.structured_logging import get_logger


async def _reject_code_filenames(request: Request) -> None:
    """Organisation policy: these endpoints never produce script / source-code files.

    Runs before each endpoint (whose own try/except would turn an HTTPException into a 500).
    Checks the ``filename`` query parameter and, for JSON bodies, the ``filename`` field.
    """
    names = [request.query_params.get("filename")]
    if "application/json" in (request.headers.get("content-type") or ""):
        try:
            body = await request.json()  # Starlette caches the body; the endpoint can still read it
            if isinstance(body, dict):
                names.append(body.get("filename"))
        except Exception:
            pass
    for name in names:
        if code_policy.is_blocked_code_filename(name):
            logger.warning("Refused file generation with a code/script file type: %s", name)
            raise HTTPException(
                status_code=400,
                detail="Generating script or source-code files is not permitted in this environment.",
            )


router = APIRouter(dependencies=[Depends(_reject_code_filenames)])
logger = get_logger(__name__)

@router.post("/generate-text")
async def generate_text_endpoint(
    request: Request,
    title: Optional[str] = None,
    content: Optional[str] = None,
    filename: Optional[str] = None,
) -> StreamingResponse:
    """
    Generate a text file (.txt) from the provided content.

    Args:
        title: Optional title for the document
        content: The text content
        filename: Optional filename (default: generated.txt)

    Returns:
        StreamingResponse with the generated text file
    """
    try:
        if not content:
            raise HTTPException(status_code=400, detail="Content is required")

        text_bytes, output_filename = generate_text_file(
            content=content,
            filename=filename or "generated.txt",
            title=title,
        )

        return StreamingResponse(
            iter([text_bytes]),
            media_type="text/plain",
            headers={
                "Content-Disposition": f"attachment; filename={output_filename}",
                "Content-Type": "text/plain; charset=utf-8",
            },
        )
    except Exception as e:
        logger.error(f"Error generating text file: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Error generating text file: {str(e)}")

@router.post("/generate-excel")
async def generate_excel_endpoint(
    request: Request,
    sheets_data: Optional[List[Dict[str, Any]]] = None,
    markdown_text: Optional[str] = None,
    filename: Optional[str] = None,
) -> StreamingResponse:
    """
    Generate an Excel file (.xlsx) from structured data or markdown tables.

    Args:
        sheets_data: List of sheet dictionaries (name, headers, rows)
        markdown_text: Optional markdown text containing tables
        filename: Optional filename (default: generated.xlsx)

    Returns:
        StreamingResponse with the generated Excel file
    """
    try:
        if not sheets_data and not markdown_text:
            raise HTTPException(status_code=400, detail="Either sheets_data or markdown_text is required")

        if markdown_text:
            excel_bytes, output_filename = generate_excel_from_markdown(
                text=markdown_text,
                filename=filename or "generated.xlsx",
            )
            if not excel_bytes:
                raise HTTPException(status_code=400, detail="No tables found in markdown text")
        else:
            excel_bytes, output_filename = generate_excel_file(
                sheets_data=sheets_data,
                filename=filename or "generated.xlsx",
            )

        return StreamingResponse(
            iter([excel_bytes]),
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={
                "Content-Disposition": f"attachment; filename={output_filename}",
                "Content-Type": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            },
        )
    except ImportError as e:
        logger.error(f"Missing dependency: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Missing dependency: {str(e)}")
    except Exception as e:
        logger.error(f"Error generating Excel file: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Error generating Excel file: {str(e)}")

@router.post("/generate-word")
async def generate_word_endpoint(
    request: Request,
    title: Optional[str] = None,
    content: Optional[str] = None,
    sections: Optional[List[Dict[str, Any]]] = None,
    markdown_text: Optional[str] = None,
    filename: Optional[str] = None,
) -> StreamingResponse:
    """
    Generate a Word document (.docx) from the provided content.

    Args:
        title: Document title
        content: The main content text
        sections: Optional structured sections (heading, paragraphs)
        markdown_text: Optional markdown text
        filename: Optional filename (default: generated.docx)

    Returns:
        StreamingResponse with the generated Word document
    """
    try:
        if not content and not markdown_text:
            raise HTTPException(status_code=400, detail="Either content or markdown_text is required")

        if markdown_text:
            word_bytes, output_filename = generate_word_from_markdown(
                title=title or "Document",
                text=markdown_text,
                filename=filename or "generated.docx",
            )
        else:
            word_bytes, output_filename = generate_word_file(
                title=title or "Document",
                content=content,
                sections=sections,
                filename=filename or "generated.docx",
            )

        return StreamingResponse(
            iter([word_bytes]),
            media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            headers={
                "Content-Disposition": f"attachment; filename={output_filename}",
                "Content-Type": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            },
        )
    except ImportError as e:
        logger.error(f"Missing dependency: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Missing dependency: {str(e)}")
    except Exception as e:
        logger.error(f"Error generating Word document: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Error generating Word document: {str(e)}")

@router.post("/generate-text-from-markdown")
async def generate_text_from_markdown_endpoint(
    request: Request,
    title: str,
    markdown_text: str,
    filename: Optional[str] = None,
) -> StreamingResponse:
    """
    Generate a text file from markdown text.

    Args:
        title: Document title
        markdown_text: Markdown content
        filename: Optional filename (default: generated.txt)

    Returns:
        StreamingResponse with the generated text file
    """
    try:
        text_bytes, output_filename = generate_text_from_markdown(
            title=title,
            text=markdown_text,
            filename=filename or "generated.txt",
        )

        return StreamingResponse(
            iter([text_bytes]),
            media_type="text/plain",
            headers={
                "Content-Disposition": f"attachment; filename={output_filename}",
                "Content-Type": "text/plain; charset=utf-8",
            },
        )
    except Exception as e:
        logger.error(f"Error generating text from markdown: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Error generating text from markdown: {str(e)}")

@router.post("/generate-excel-from-markdown")
async def generate_excel_from_markdown_endpoint(
    request: Request,
    markdown_text: str,
    filename: Optional[str] = None,
) -> StreamingResponse:
    """
    Generate an Excel file from markdown tables.

    Args:
        markdown_text: Markdown text containing tables
        filename: Optional filename (default: generated.xlsx)

    Returns:
        StreamingResponse with the generated Excel file
    """
    try:
        excel_bytes, output_filename = generate_excel_from_markdown(
            text=markdown_text,
            filename=filename or "generated.xlsx",
        )

        if not excel_bytes:
            raise HTTPException(status_code=400, detail="No tables found in markdown text")

        return StreamingResponse(
            iter([excel_bytes]),
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={
                "Content-Disposition": f"attachment; filename={output_filename}",
                "Content-Type": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            },
        )
    except Exception as e:
        logger.error(f"Error generating Excel from markdown: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Error generating Excel from markdown: {str(e)}")

@router.post("/generate-word-from-markdown")
async def generate_word_from_markdown_endpoint(
    request: Request,
    title: str,
    markdown_text: str,
    filename: Optional[str] = None,
) -> StreamingResponse:
    """
    Generate a Word document from markdown text.

    Args:
        title: Document title
        markdown_text: Markdown content
        filename: Optional filename (default: generated.docx)

    Returns:
        StreamingResponse with the generated Word document
    """
    try:
        word_bytes, output_filename = generate_word_from_markdown(
            title=title,
            text=markdown_text,
            filename=filename or "generated.docx",
        )

        return StreamingResponse(
            iter([word_bytes]),
            media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            headers={
                "Content-Disposition": f"attachment; filename={output_filename}",
                "Content-Type": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            },
        )
    except Exception as e:
        logger.error(f"Error generating Word from markdown: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Error generating Word from markdown: {str(e)}")

class PdfGenerationRequest(BaseModel):
    """Request model for PDF generation endpoint."""
    content: str
    title: Optional[str] = None
    filename: Optional[str] = None


@router.post("/generate-pdf")
async def generate_pdf_endpoint(
    request: PdfGenerationRequest,
) -> StreamingResponse:
    """
    Generate a PDF from markdown/text content using ReportLab.

    Args:
        content: The markdown/text content
        title: Optional document title
        filename: Optional filename (default: response.pdf)

    Returns:
        StreamingResponse with the generated PDF file
    """
    # Extract values from request model
    content = request.content
    title = request.title
    filename = request.filename

    # DEBUG: Log when endpoint is called
    logger.info(
        "PDF generation endpoint called",
        extra={
            "endpoint": "/generate-pdf",
            "method": "POST",
            "content_length": len(content) if content else 0,
            "title": title,
            "output_filename": filename
        }
    )

    try:
        if not content or not content.strip():
            logger.warning("PDF generation failed: empty content")
            raise HTTPException(status_code=400, detail="Content is required")

        # DEBUG: Log before calling PDF generation
        logger.debug("Calling generate_pdf_from_markdown function")

        # Generate PDF using ReportLab (async/await)
        pdf_bytes, output_filename = await generate_pdf_from_markdown(
            content=content,
            title=title or "Response"
        )

        # Verify PDF bytes were generated
        if not pdf_bytes or len(pdf_bytes) == 0:
            logger.error("PDF generation produced empty result")
            raise HTTPException(status_code=500, detail="PDF generation produced empty result")

        # DEBUG: Log after PDF generation
        logger.info(
            "PDF generation completed successfully",
            extra={"pdf_size_bytes": len(pdf_bytes)}
        )

        # Return PDF bytes directly (not using file storage)
        # This allows frontend to preview immediately
        return StreamingResponse(
            iter([pdf_bytes]),
            media_type="application/pdf",
            headers={
                "Content-Disposition": f"attachment; filename={output_filename}",
                "Content-Type": "application/pdf",
            },
        )
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error generating PDF: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Error generating PDF: {str(e)}")

@router.get("/health")
async def health_check() -> JSONResponse:
    """
    Health check endpoint.

    Returns:
        JSONResponse with health status
    """
    return JSONResponse(
        content={"status": "healthy", "timestamp": datetime.utcnow().isoformat()}
    )