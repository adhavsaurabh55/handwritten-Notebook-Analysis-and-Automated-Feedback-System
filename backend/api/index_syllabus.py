"""Build (or refresh) the local syllabus index.  Run from backend/:  python -m api.index_syllabus"""
import logging

from src.syllabus import SUBJECTS, SyllabusRetriever


def main():
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    retriever = SyllabusRetriever()
    result = retriever.index_pending()
    total_documents = total_chunks = 0
    for subject in sorted(SUBJECTS):
        documents = retriever.list_documents(subject)
        if not documents:
            raise SystemExit(f"No bundled syllabus PDFs were found for {subject} (expected ncert_data/{subject}/*.pdf).")
        failed = [d for d in documents if d["status"] == "failed"]
        if failed:
            raise SystemExit(
                f"Failed to index {subject}: " + ", ".join(f"{d['source_pdf']} ({d['error']})" for d in failed)
            )
        ready = [d for d in documents if d["status"] == "ready"]
        chunks = sum(d["chunk_count"] for d in ready)
        print(f"{subject}: {len(ready)} PDFs indexed, {chunks} passages.")
        total_documents += len(ready)
        total_chunks += chunks
    print(f"RAG index ready ({retriever.stats()['encoder']}): {total_documents} PDFs and {total_chunks} passages. {result}")


if __name__ == "__main__":
    main()
