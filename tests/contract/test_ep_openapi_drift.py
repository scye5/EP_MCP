import json
import subprocess
import sys
from pathlib import Path

CONTRACTS = Path(__file__).resolve().parents[2] / "contracts"
PINNED = CONTRACTS / "ep-openapi.json"


def compare(path: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [
            sys.executable,
            str(CONTRACTS / "check_ep_openapi.py"),
            "--against",
            str(path),
        ],
        capture_output=True,
        text=True,
        timeout=15,
    )


def test_local_drift_reports_changed_operation_and_schema_without_repinning(
    tmp_path: Path,
):
    original = PINNED.read_bytes()
    document = json.loads(original)
    document["paths"]["/new"] = {"get": {"description": "Untrusted upstream text"}}
    del document["paths"]["/ep/api/check_auth"]
    document["paths"]["/ep/api/science/coverage/query"]["post"]["security"] = []
    coverage = document["components"]["schemas"]["CoverageBody"]
    coverage["properties"]["page_size"]["maximum"] = 10
    path = tmp_path / "changed.json"
    path.write_text(json.dumps(document))

    result = compare(path)
    assert result.returncode == 1
    report = result.stdout
    assert 'added    "/paths/~1new"' in report
    assert 'removed  "/paths/~1ep~1api~1check_auth"' in report
    assert (
        'modified "/paths/~1ep~1api~1science~1coverage~1query/post/security"' in report
    )
    assert (
        'modified "/components/schemas/CoverageBody/properties/page_size/maximum"'
        in report
    )
    assert "Untrusted upstream text" not in report
    assert PINNED.read_bytes() == original


def test_drift_ignores_json_formatting_and_order(tmp_path: Path):
    path = tmp_path / "equivalent.json"
    original = json.loads(PINNED.read_bytes())
    path.write_text(json.dumps(original, sort_keys=True, separators=(",", ":")))
    result = compare(path)
    assert result.returncode == 0
    assert "No semantic changes." in result.stdout

    path.write_text("<html>not a contract</html>")
    assert compare(path).returncode == 2
