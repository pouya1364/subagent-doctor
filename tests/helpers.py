import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS = os.path.join(ROOT, "plugin", "skills", "subagent-doctor", "scripts")
FIX = os.path.join(ROOT, "tests", "fixtures")
AGENTS = os.path.join(FIX, "agents")
TRANSCRIPTS = os.path.join(FIX, "transcripts")
sys.path.insert(0, SCRIPTS)
