import os
from pathlib import Path
from dotenv import load_dotenv
load_dotenv()
ROOT = Path(__file__).resolve().parent
DATABASE_PATH = Path(os.getenv("SETSYNC_DATABASE_PATH", ROOT / "data/setsync.db"))
ASSETS_PATH = Path(os.getenv("SETSYNC_ASSETS_PATH", ROOT / "assets"))
TOKEN_SECRET = os.getenv("SETSYNC_TOKEN_SECRET", "")
