NAME = "sha256_hash"
DESCRIPTION = "Computes the SHA-256 hash of a given input string."

def run(query: str = "", **kwargs) -> str:
    import hashlib
    if not isinstance(query, str):
        query = str(query)
    return hashlib.sha256(query.encode("utf-8")).hexdigest()