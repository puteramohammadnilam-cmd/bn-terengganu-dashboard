"""Export engine stub — full PDF export not enabled in prototype."""
from pathlib import Path
from fastapi import HTTPException

EXPORT_DIR = Path(__file__).resolve().parent.parent / "exports"


class _Job:
    def __init__(self): self.owner = None; self.state = "pending"; self.zip_path = None
    def public(self): return {"state": self.state}


def start_export(base_url, admin_user, admin_pass, scope, owner=None):
    raise HTTPException(status_code=501, detail="PDF export tidak aktif dalam versi demo ini")


def get_job(job_id):
    return None
