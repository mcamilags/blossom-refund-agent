from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FOLDERS = ["backend/api", "backend/agents", "backend/tools", "backend/db", "evals", "tests"]


def test_layout_matches_the_brief() -> None:
    for folder in FOLDERS:
        assert (ROOT / folder).is_dir(), f"missing {folder}/"
