"""Install the DuckGram artwork without Telegram's monochrome/glass overrides."""
import json
from pathlib import Path
import shutil
import xml.etree.ElementTree as ET


def apply_icon(root: Path, project: Path):
    bundle = root / "Telegram/Telegram-iOS/Telegram.icon"
    metadata = bundle / "icon.json"
    data = json.loads(metadata.read_text(encoding="utf-8"))
    if data.get("supported-platforms", {}).get("squares") != "shared":
        raise ValueError("Unsupported primary app icon platform layout")
    if not any(layer.get("image-name") == "Plane.svg"
               for group in data.get("groups", []) for layer in group.get("layers", [])):
        raise ValueError("Unsupported primary app icon layers")
    artwork = project / "native/VisualGramLogo.svg"
    svg = ET.parse(artwork).getroot()
    if svg.attrib.get("viewBox") != "0 0 640 640":
        raise ValueError("Unexpected DuckGram icon canvas")
    # A complete multicolour drawing must preserve its own fills in light/dark
    # renditions. Telegram's glass Plane layer is a monochrome white mask and
    # its circular blue Oval would otherwise replace/tint this artwork.
    data["fill"] = {"solid": "srgb:1.00000,0.87451,0.16863,1.00000"}
    data.pop("fill-specializations", None)
    data["groups"] = [{
        "blend-mode": "normal",
        "layers": [{"image-name": "DuckGram.svg", "name": "DuckGram",
                    "fill": "none", "glass": False, "blend-mode": "normal"}],
        "shadow": {"kind": "neutral", "opacity": 0},
        "specular": False,
        "translucency": {"enabled": False, "value": 0},
    }]
    shutil.copyfile(artwork, bundle / "Assets/DuckGram.svg")
    metadata.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8", newline="\n")


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("source", type=Path)
    args = parser.parse_args()
    apply_icon(args.source, Path(__file__).resolve().parent.parent)
