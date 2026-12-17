from pathlib import Path
import json

IDENTITY = json.loads((Path(__file__).parent / "brand/identity.json").read_text(encoding="utf-8"))
NAME = IDENTITY["name_ar"]
NAME_EN = IDENTITY["name_en"]
TAGLINE = IDENTITY["tagline_ar"]
VERSION = IDENTITY["version"]
