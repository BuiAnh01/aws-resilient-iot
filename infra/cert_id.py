"""Print the AWS IoT certificate ID (SHA-256 of the DER certificate) for Terraform's external data source."""

import hashlib
import json
import ssl
import sys

with open(sys.argv[1], encoding="ascii") as f:
    der = ssl.PEM_cert_to_DER_cert(f.read().strip())

print(json.dumps({"id": hashlib.sha256(der).hexdigest()}))
