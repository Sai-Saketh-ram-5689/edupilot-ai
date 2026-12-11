"""Documents & Learning Resources MCP server (stdio).

Extraction, chunking, embedding (fastembed, CPU) and FAISS retrieval over uploaded
digital PDFs. Retrieved text is untrusted content: callers must treat it as data.
"""

from __future__ import annotations

from typing import Annotated

from mcp.server.mcpserver import MCPServer
from pydantic import Field

from backend.db.session import session_scope
from backend.mcp_servers.common import (
    ToolOutput,
    configure_server_logging,
    domain_errors_as_tool_errors,
)
from backend.services import documents as svc

log = configure_server_logging("documents")

mcp = MCPServer(
    name="documents",
    title="Documents & Learning Resources",
    instructions="Index uploaded textbook PDFs and retrieve passages with chapter, section and page citations.",
)

DocIds = Annotated[list[str] | None, Field(
    description="Restrict to these document IDs (e.g. ['DOC-1A2B3C']). Omit to search all indexed textbooks.")]


@mcp.tool()
@domain_errors_as_tool_errors
def list_documents(
    purpose: Annotated[str | None, Field(description="'content' (textbooks) or 'submissions' (answer files).")] = None,
) -> ToolOutput:
    """List uploaded documents with their IDs, type, purpose and indexing status."""
    with session_scope() as s:
        docs = svc.list_documents(s, purpose)
    return ToolOutput(summary=f"{len(docs)} documents.", data={"documents": docs}, display="table")


@mcp.tool()
@domain_errors_as_tool_errors
def ingest_document(
    document_id: Annotated[str, Field(description="Document ID returned by the upload, e.g. 'DOC-1A2B3C'.")],
    chunk_chars: Annotated[int, Field(ge=200, le=4000, description="Target characters per chunk.")] = svc.DEFAULT_CHUNK_CHARS,
    overlap_chars: Annotated[int, Field(ge=0, le=1000, description="Characters of overlap between chunks.")] = svc.DEFAULT_OVERLAP_CHARS,
) -> ToolOutput:
    """Extract text from an uploaded PDF, detect chapters/sections, chunk it, embed the chunks
    and build a search index. Safe to call twice: an already indexed document is reused."""
    with session_scope() as s:
        res = svc.ingest(s, document_id, chunk_chars, overlap_chars)
    chapters = ", ".join(c["chapter"] for c in res["chapters"])
    verb = "Already indexed" if res["already_indexed"] else "Indexed"
    return ToolOutput(
        summary=f"{verb} {res['filename']}: {res['pages']} pages, {res['chunks']} chunks. Chapters: {chapters}.",
        data=res, display="document", context_updates={"document_ids": [res["document_id"]]},
    )


@mcp.tool()
@domain_errors_as_tool_errors
def list_chapters(
    document_ids: DocIds = None,
) -> ToolOutput:
    """Chapters and sections (with page numbers) found in indexed textbook documents."""
    with session_scope() as s:
        docs = [d for d in svc.list_documents(s, "content") if d["status"] == "indexed"
                and (not document_ids or d["document_id"] in [x.upper() for x in document_ids])]
        outlines = [svc.outline(s, d["document_id"]) for d in docs]
    if not outlines:
        raise svc.DomainError("No indexed textbook documents. Upload a PDF and ingest it first.")
    n = sum(len(o["chapters"]) for o in outlines)
    return ToolOutput(summary=f"{n} chapters across {len(outlines)} documents.", data={"documents": outlines})


@mcp.tool()
@domain_errors_as_tool_errors
def retrieve_academic_content(
    query: Annotated[str, Field(min_length=2, max_length=500, description="What to look for, e.g. 'series and parallel resistors'.")],
    document_ids: DocIds = None,
    chapter: Annotated[str | None, Field(description="Optional chapter name filter, e.g. 'Electricity'.")] = None,
    top_k: Annotated[int, Field(ge=1, le=12, description="Number of passages to return.")] = 5,
) -> ToolOutput:
    """Semantic search over indexed textbooks. Returns passages with document, chapter,
    section and page so answers and questions can cite their source."""
    with session_scope() as s:
        hits = svc.retrieve(s, query, document_ids, chapter, top_k)
    if not hits:
        return ToolOutput(summary=f"No passages found for '{query}'.", data={"passages": []})
    cites = "; ".join(f"{h['section'] or h['chapter']} (p.{h['page']})" for h in hits[:3])
    return ToolOutput(summary=f"{len(hits)} passages found. Top: {cites}.", data={"passages": hits},
                      display="passages")


if __name__ == "__main__":
    log.info("starting documents MCP server (stdio)")
    mcp.run("stdio")
