"""Build dist/consumer.zip for the Lambda (Python 3.11, x86_64) and print its SHA-256.

Usage: python scripts/package_lambda.py
The device inventory is not in the zip: Terraform ships it as a Lambda layer (infra/pipeline.tf).
"""
import hashlib
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "dist" / "consumer.zip"

with tempfile.TemporaryDirectory(prefix="lambda-") as temporary:
    target = Path(temporary)
    # Install wheels for the Lambda platform, not for the Python running this script.
    subprocess.run(
        [sys.executable, "-m", "pip", "install", "--no-compile", "--only-binary=:all:",
         "--platform", "manylinux2014_x86_64", "--implementation", "cp", "--python-version", "3.11",
         "--target", str(target), "-r", str(ROOT / "requirements.txt")],
        check=True,
    )
    for package in ("cloud", "contracts"):
        shutil.copytree(ROOT / package, target / package, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    OUTPUT.parent.mkdir(exist_ok=True)
    shutil.make_archive(str(OUTPUT.with_suffix("")), "zip", target)

print(f"Built {OUTPUT.relative_to(ROOT)}")
print(f"SHA-256 {hashlib.sha256(OUTPUT.read_bytes()).hexdigest().upper()}")
