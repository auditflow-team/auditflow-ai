"""Search service (담당: 최윤지) — contracts §5-A. Runtime wiring: ``app.search.runtime``. Router: app.api.search (POST /api/v1/search).

[임시] The ``ai/`` packages are put on the import path the same way as ``app.api.page_source`` does, until the
packaging decision of ADR-010 is made. Importing this package needs the ``ai/`` dependencies (numpy).
"""

import sys
from pathlib import Path

AI_DIR = Path(__file__).resolve().parents[3] / "ai"
if str(AI_DIR) not in sys.path:
    sys.path.insert(0, str(AI_DIR))
