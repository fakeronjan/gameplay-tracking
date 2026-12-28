"""Animal Crossing: New Horizons Nook Miles stamps, cropped from Ronjan's card captures.

Each Nook Miles card shows one stamp per tier, with the day earned and the goal printed on it.
Every earned tier's stamp becomes that unlock's icon (Ronjan 2026-12-28, option A of the icon
comparison), saved the way fetch_images.py stores downloaded ones (64 px webp), and its path is
written into config/nintendo_achievements.json for build_games.py.

Input: the 90 captures named in local/nintendo_achievements/capture_files_2026-12-27.json, one per
card, in the same order as the card list.

    python build_acnh_stamps.py
"""

import json
import re
from pathlib import Path

from PIL import Image

HERE = Path(__file__).parent
EID = "nintendo:01006f8002326000"
SHOTS = Path.home() / "Documents/Archive/Nintendo/Nintendo Switch Screenshots/2026/12/27"
# 1920x1080 card: stamps centred on x=976, spaced by how many the card has; one-stamp cards
# draw it bigger and a little higher
SPACING = {1: 0, 2: 254, 3: 250, 4: 240, 5: 220, 6: 200}


def main():
    cfg_path = HERE / "config" / "nintendo_achievements.json"
    cfg = json.loads(cfg_path.read_text())
    cards = cfg["lists"][EID]["achievements"]
    files = json.loads((HERE / "local/nintendo_achievements/capture_files_2026-12-27.json").read_text())["ac"]
    if len(files) != len(cards):
        raise SystemExit(f"{len(files)} captures for {len(cards)} cards")
    saved = 0
    for f, card in zip(files, cards):
        n = len(card["tiers"])
        im = Image.open(SHOTS / f).convert("RGB")
        slug = re.sub(r"[^a-z0-9]+", "-", card["name"].lower()).strip("-")
        for i, t in enumerate(card["tiers"]):
            if not t["earned"]:
                t.pop("icon", None)
                continue
            cx = 976 + (i - (n - 1) / 2) * SPACING[n]
            cy, r = (848, 125) if n == 1 else (860, 115)
            crop = im.crop((round(cx - r), cy - r, round(cx + r), cy + r))
            crop.thumbnail((64, 64), Image.LANCZOS)
            rel = f"img/u/acnh-{slug}-{i + 1}.webp"
            (HERE / "docs" / rel).parent.mkdir(parents=True, exist_ok=True)
            crop.save(HERE / "docs" / rel, "WEBP", quality=88)
            t["icon"] = rel
            saved += 1
    cfg_path.write_text(json.dumps(cfg, indent=1, ensure_ascii=False) + "\n")
    print(f"{saved} stamps")


if __name__ == "__main__":
    main()
