def chunk_text(t, size=400, ov=60):
    if len(t) <= size:
        return [t]
    out, i = [], 0
    while i < len(t):
        out.append(t[i:i + size])
        i += size - ov
    return out
