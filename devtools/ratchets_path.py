"""Importing this puts the vendored ratchets library's package (vendor/ratchets/python, devtools/ratchetslib.py) on sys.path, for
the tools of devtools/ that run as scripts (the script's own directory is already first on the path, so `import ratchets_path`
finds this beside them)."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "vendor", "ratchets", "python"))
