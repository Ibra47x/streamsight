import os
import sys

# app/ modules import each other as top-level modules (that is how the launcher runs them)
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "app"))
