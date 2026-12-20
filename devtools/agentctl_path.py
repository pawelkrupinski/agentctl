"""Importing this puts devtools/ and lib/ (the `agentctl` package) on sys.path, for the tools of devtools/ that import
the package or each other; it names the checkout's root (ROOT), which the tools use to find their files."""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(ROOT, "lib"))
