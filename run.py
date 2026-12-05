import os
import sys
import uvicorn
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

if __name__ == "__main__":
    if not (ROOT / "sample_data" / "case1" / "manifest.json").exists():
        import runpy
        runpy.run_path(str(ROOT / "sample_data" / "generate_samples.py"), run_name="__main__")
    from backend.config import nexus_enabled
    host, port = os.getenv("HOST", "0.0.0.0"), int(os.getenv("PORT", "8000"))
    print("\n  FRAUDCASE  ->  http://localhost:%d   (AI mode: %s)\n" % (port, "Nexus AI" if nexus_enabled() else "offline demo - add NEXUS_API_KEY in .env"))
    uvicorn.run("backend.main:app", host=host, port=port, reload=False)
