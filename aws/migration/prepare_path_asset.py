"""Prepare the public OSMnx West Oakland map fixture for offline verification."""

import bz2
import hashlib
import json
from pathlib import Path
from urllib.request import urlopen
import xml.etree.ElementTree as ET

URL = "https://raw.githubusercontent.com/gboeing/osmnx/af346c03401c3f6960ae84617061fa5108533183/tests/input_data/West-Oakland.osm.bz2"
GIT_BLOB = "8cf84a8abccdf84f110ecf315654c68c77f9b496"


def main():
    directory = Path(__file__).with_name("assets")
    directory.mkdir(exist_ok=True)
    compressed = directory / "West-Oakland.osm.bz2"
    if not compressed.exists():
        with urlopen(URL, timeout=30) as response:
            compressed.write_bytes(response.read())
    data = compressed.read_bytes()
    blob = b"blob " + str(len(data)).encode() + b"\0" + data
    assert hashlib.sha1(blob).hexdigest() == GIT_BLOB
    xml = bz2.decompress(data)
    (directory / "West-Oakland.osm").write_bytes(xml)
    nodes = ET.fromstring(xml).findall("node")
    center = {key: round(sum(float(node.attrib[key]) for node in nodes) / len(nodes), 6)
              for key in ["lat", "lon"]}
    provenance = {"source": URL, "git_blob_sha1": GIT_BLOB, "compressed_sha256": hashlib.sha256(data).hexdigest(),
                  "osm_sha256": hashlib.sha256(xml).hexdigest(), "center": center,
                  "attribution": "OpenStreetMap contributors; fixture distributed in the OSMnx project test suite."}
    Path(__file__).with_name("path_asset_source.json").write_text(json.dumps(provenance, indent=2) + "\n")
    print(json.dumps({"status": "verified", "asset": "West-Oakland.osm", "center": center}), flush=True)


if __name__ == "__main__":
    main()
