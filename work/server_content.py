"""Version-specific track and vehicle choices shared by UI and server runner."""
import json
from pathlib import Path

CATALOG=json.loads(Path(__file__).with_name('content_catalog.json').read_text(encoding='utf-8'))
TRACKS={item['id']:item for item in CATALOG['tracks']}
VEHICLE_CLASSES={item['id']:item for item in CATALOG['vehicles']}
MAPS={item['label']:item['id'] for item in CATALOG['tracks']}
VEHICLES={item['label']:item['id'] for item in CATALOG['vehicles']}
