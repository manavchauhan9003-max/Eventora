from fastapi import Response


def pdf_attachment(content: bytes, filename: str) -> Response:
    """A PDF download that browsers and proxies must not cache or sniff: tickets are credentials."""
    return Response(
        content=content,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


def png_inline(content: bytes) -> Response:
    """An inline QR PNG that browsers and proxies must not cache or sniff."""
    return Response(
        content=content,
        media_type="image/png",
        headers={
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )