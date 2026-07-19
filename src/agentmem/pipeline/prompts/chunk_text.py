def format_current_chunk_text_block(chunk_text: str) -> str:
    return (
        "Current chunk text:\n"
        f"<current_chunk_text>\n"
        f"{chunk_text}\n"
        f"</current_chunk_text>"
    )
