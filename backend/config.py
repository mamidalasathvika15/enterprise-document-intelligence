from dataclasses import dataclass
from pathlib import Path
import os
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / '.env')

@dataclass(frozen=True)
class Settings:
    mode: str = 'demo'
    data_dir: Path = ROOT / 'data'
    api_key: str = ''
    gemini_model: str = 'gemini-3.8-flash'
    min_similarity: float = 0.30
    max_upload_bytes: int = 10 * 1024 * 1024

    @classmethod
    def from_env(cls):
        mode = os.getenv('EDIA_MODE', 'demo').strip().lower()
        if mode not in {'demo', 'ai'}:
            raise ValueError('EDIA_MODE must be demo or ai')
        threshold = float(os.getenv('EDIA_MIN_SIMILARITY', '0.30'))
        if not 0 <= threshold <= 1:
            raise ValueError('EDIA_MIN_SIMILARITY must be between 0 and 1')
        return cls(mode=mode, data_dir=Path(os.getenv('EDIA_DATA_DIR', str(ROOT / 'data'))),
                   api_key=os.getenv('GEMINI_API_KEY', '').strip(),
                   gemini_model=os.getenv('GEMINI_MODEL', 'gemini-3.8-flash').strip(),
                   min_similarity=threshold)
