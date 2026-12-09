"""Download the upstream YOLOv8m weights and public Ultralytics test image."""

import hashlib
import json
from pathlib import Path
from urllib.request import urlopen

DIRECTORY = Path(__file__).with_name("assets")
ASSETS = [
    {"name": "yolov8m.pt", "url": "https://github.com/ultralytics/assets/releases/download/v8.4.0/yolov8m.pt",
     "sha256": "5d4a90cdc7a21786cc59cd19778e9eafff836df9e2da32524737c7ee6efe4fe5"},
    {"name": "bus.jpg", "url": "https://raw.githubusercontent.com/ultralytics/ultralytics/cb4b7fe8e742852a94ea2f041b6dd455518e6fb5/ultralytics/assets/bus.jpg",
     "git_blob_sha1": "40eaaf5c330d0c498fbe1dcacf9bb8bf566797fe"},
]


def main():
    DIRECTORY.mkdir(exist_ok=True)
    provenance = []
    for asset in ASSETS:
        path = DIRECTORY / asset["name"]
        if not path.exists():
            print("Downloading " + asset["name"], flush=True)
            with urlopen(asset["url"], timeout=120) as response:
                temporary = path.with_suffix(path.suffix + ".partial")
                with temporary.open("wb") as output:
                    while chunk := response.read(1024 * 1024):
                        output.write(chunk)
                temporary.replace(path)
        data = path.read_bytes()
        digest = hashlib.sha256(data).hexdigest()
        if "sha256" in asset:
            assert digest == asset["sha256"], f"Hash mismatch for {path.name}"
        if "git_blob_sha1" in asset:
            blob = b"blob " + str(len(data)).encode() + b"\0" + data
            assert hashlib.sha1(blob).hexdigest() == asset["git_blob_sha1"], f"Git blob mismatch for {path.name}"
        provenance.append({**asset, "sha256": digest, "bytes": len(data)})
        print("Verified " + asset["name"], flush=True)
    Path(__file__).with_name("photo_asset_sources.json").write_text(json.dumps(provenance, indent=2) + "\n")


if __name__ == "__main__":
    main()
