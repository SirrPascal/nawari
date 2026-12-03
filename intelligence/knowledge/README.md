# Curated operational knowledge candidate

`catalogue.json` is an explicit allowlist of five repository documents. The loader reads only listed Markdown beneath the supplied repository root, rejects symlinks, path traversal, oversized files, and common secret assignments, and verifies a reviewed SHA-256 digest plus required owner, date, version, classification, tags, and team scope metadata. The mixed Network/Communications HA assessment is Platform-only pending approved section-level redaction. These checks supplement a human review of each source; they cannot prove that every document contains no sensitive information.

`KnowledgeIndex.search` is a small deterministic keyword retriever. It returns bounded excerpts with source ID, repository path, version, update date, owner, and content hash. Excerpts are marked `untrusted_document_excerpt`. This is not a vector index or a live RAG service; no embedding model or generation model is connected yet.

The caller must authenticate the user independently and construct `AuthorizedPrincipal` from server-side identity and group membership. Never accept the team set from a model argument or a client request body. Scope filtering happens before ranking. No document text grants an action or changes permissions.

To refresh or remove a source, edit the allowlist, review the new document for sensitive material, update the source commit, date and content SHA-256, and call `refresh()` or rebuild the index. A failed refresh clears the in-memory index so revoked permissions cannot survive an unrelated validation error. Deletion from the allowlist removes the document on the next successful refresh. Once served, a deployment must also invalidate any response cache when an authorization or document change occurs.

The catalogue's source versions are the last Git commits that modified each file when this candidate was prepared on 2026-12-03. Any production service should check that metadata against the deployed revision and treat drift as a re-review requirement. No production document ingestion has occurred.
