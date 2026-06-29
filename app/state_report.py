"""State report stub."""
from fastapi import HTTPException
def build_state_pdf(work, tree):
    raise HTTPException(status_code=501, detail="PDF export tidak aktif dalam versi demo ini")
