from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data" / "songs"
FRONTEND_DIR = ROOT / "frontend"          # Angular source (TypeScript)
WEB_DIR = FRONTEND_DIR / "dist"           # what `npm run build` produces and the server serves
