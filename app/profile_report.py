"""Profile report stub."""
from fastapi import HTTPException
def build_profile_pdf(work, tree, scope):
    raise HTTPException(status_code=501, detail="PDF export tidak aktif dalam versi demo ini")
