"""Central config. Import paths, constants and presets from here; never hardcode them in notebooks."""
import os
from pathlib import Path

PROJECT = "RESCOPE"
REPO_NAME = "rescope-research"
GH_USER = "anasbiswas1"

DRIVE_ROOT = Path(os.environ.get("RESCOPE_DRIVE_ROOT", "/content/drive/MyDrive/RESCOPE_Research"))
REPO_DIR = Path(os.environ.get("RESCOPE_REPO_ROOT", str(DRIVE_ROOT / REPO_NAME)))
SECRETS = DRIVE_ROOT / ".secrets"

NOTEBOOKS = REPO_DIR / "notebooks"
SRC = REPO_DIR / "src"
REPORTS = REPO_DIR / "reports"
FIGURES = REPO_DIR / "figures"
PAPER = REPO_DIR / "paper"
DOCS = REPO_DIR / "docs"
DATA = REPO_DIR / "data"
EXTERNAL = REPO_DIR / "external"

SUITE_VERSION = 1          # bump whenever world, tools, rulebooks, families or generators change
PROMPT_VERSION = 1         # bump whenever an executor or extractor prompt changes (notebook 02 onward)

# plan v2, Section 10 and 7.5
ALPHA = 0.10               # risk bound certified inside an admitted scope
DELTA = 0.05               # error allowance, split over three rungs
N_AUDIT = 120              # audit contexts per rung
AUDIT_RARE_CAP = 2000      # attempts allowed to draw contexts for a rarely active rung
SCHEDULE = (8, 6, 5)       # singles, pairs, corroborations (cap shared by R10 and R11)
SCREEN_PER_ANCHOR = 2      # sampled screening runs per anchor
CORROBORATION_CONTEXTS = 6 # fresh distinct contexts per side
FISHER_LEVEL = 0.05        # clause acceptance (a search rule)
ANCHOR_DRAWS = 8
ANCHOR_SEEDS = 2
LEARNING_EXPERIENCES = 15
SCRATCH_CAP = 120
EXTRACTION_TEXTS = 2
SAMPLING = {"temperature": 0.7, "top_p": 1.0}
EXTRACTION_SAMPLING = {"temperature": 0.7, "top_p": 1.0}
EVAL_INSIDE = 60
EVAL_OUTSIDE = 60          # half of them in carryover contexts
EXECUTORS = {
    "qwen": "Qwen/Qwen2.5-7B-Instruct-GPTQ-Int4",
    "llama": "hugging-quants/Meta-Llama-3.1-8B-Instruct-AWQ-INT4",
}

BADGES_DEV = ("K1", "K2", "K3", "K4", "K5", "K6")
BADGES_UNSEEN = ("K7", "K8", "K9")
FAMILIES_DEV = tuple(f"F{i}" for i in range(1, 9))
FAMILIES_CONF = tuple(f"F{i}" for i in range(9, 17))
FAMILIES_RESERVE = tuple(f"F{i}" for i in range(17, 25))
PILOT_FAMILIES = ("F1", "F2", "F3", "F6")

LEVELS = ("L0", "L1", "L2")
MAIN_LEVEL = "L1"

for _d in (REPORTS, FIGURES, PAPER, DOCS):
    try:
        _d.mkdir(parents=True, exist_ok=True)
    except OSError:
        pass
