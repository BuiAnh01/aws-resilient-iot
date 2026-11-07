"""Build Linux Lambda zip with runtime dependencies and a reviewed inventory."""

import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from cloud.validation import load_inventory_devices


def compute_sha256(file_path: Path) -> str:
    hasher = hashlib.sha256()
    with open(file_path, "rb") as f:
        while chunk := f.read(65536):
            hasher.update(chunk)
    return hasher.hexdigest().upper()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--inventory", type=Path, default=ROOT / "contracts/inventory.example.json")
    parser.add_argument("--env", choices=("dev", "prod"), default="dev")
    parser.add_argument("--output", type=Path, default=ROOT / "dist/consumer.zip")
    args = parser.parse_args()

    document = json.loads(args.inventory.read_text("utf-8"))
    load_inventory_devices(document, args.env)

    # Reject accidental secret-bearing extra fields before writing inventory into any artifact.
    allowed = {"device_id", "thing_name", "client_id", "env", "source", "run_id"}
    if set(document) != {"schema_version", "devices"} or any(
        set(device) != allowed for device in document["devices"]
    ):
        raise SystemExit("Inventory must contain only reviewed, non-secret public fields")

    args.output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="lambda-") as temporary:
        target = Path(temporary)
        req_file = ROOT / "requirements.txt"
        if req_file.exists():
            subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "pip",
                    "install",
                    "--only-binary=:all:",
                    "--platform",
                    "manylinux2014_x86_64",
                    "--implementation",
                    "cp",
                    "--python-version",
                    "3.11",
                    "--target",
                    str(target),
                    "-r",
                    str(req_file),
                ],
                check=True,
            )

        for package in ("cloud", "contracts"):
            shutil.copytree(
                ROOT / package,
                target / package,
                ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
            )

        (target / "config").mkdir(parents=True, exist_ok=True)
        (target / "config/inventory.json").write_text(json.dumps(document, indent=2), "utf-8")

        with zipfile.ZipFile(args.output, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            for item in sorted(target.rglob("*")):
                if item.is_file() and "__pycache__" not in item.parts and item.suffix != ".pyc":
                    archive.write(item, item.relative_to(target).as_posix())

    sha256 = compute_sha256(args.output)
    print(f"Successfully built: {args.output}")
    print(f"Artifact SHA-256:   {sha256}")


if __name__ == "__main__":
    main()
