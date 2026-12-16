"""MCP server for the SAS programming assistant.

Read-only tools that hand Claude just the slice of the study it needs for one table:
the shell, the ADaM spec for the datasets that shell uses, a profile of the data
(values and ranges, never subject-level rows), the CRF/SDTM mapping and the house standards.

Run stand-alone for testing:  python mcp_server/server.py
"""
from __future__ import annotations

import csv
import json
from pathlib import Path

from fastmcp import FastMCP

ROOT = Path(__file__).resolve().parents[1]
STUDY = ROOT / "data" / "study"
SHELLS = STUDY / "shells"
ADAM = ROOT / "data" / "adam"
SKILL = ROOT / "skills" / "sas-tlf-programming" / "SKILL.md"

mcp = FastMCP("sas-programming-assistant")


def _csv(path: Path) -> list[dict]:
    with path.open(encoding="utf-8") as f:
        return list(csv.DictReader(f))


def _shell_files() -> list[Path]:
    return sorted(SHELLS.rglob("*.json"))


def _find_shell(shell_id: str) -> dict | None:
    key = shell_id.strip().lower()
    for p in _shell_files():
        s = json.loads(p.read_text(encoding="utf-8"))
        if key in (s.get("shell_id", "").lower(), s.get("program_name", "").lower(), p.stem.lower()):
            return s
    return None


@mcp.tool()
def check_setup() -> dict:
    """Confirm the study files are in place. Returns counts of shells, spec rows and datasets."""
    return {
        "study_info": (STUDY / "study_info.json").exists(),
        "shells": len(_shell_files()),
        "adam_spec_rows": len(_csv(STUDY / "adam_spec.csv")),
        "crf_spec_rows": len(_csv(STUDY / "crf_spec.csv")),
        "adam_datasets": sorted(p.stem.upper() for p in ADAM.glob("*.csv")),
        "skill": SKILL.exists(),
    }


@mcp.tool()
def get_study_info() -> dict:
    """Study identifiers, treatments and codes, dictionary versions, SAS libnames and output path."""
    return json.loads((STUDY / "study_info.json").read_text(encoding="utf-8"))


@mcp.tool()
def list_shells() -> list[dict]:
    """List the available table shells: ID, title, population and datasets used."""
    out = []
    for p in _shell_files():
        s = json.loads(p.read_text(encoding="utf-8"))
        out.append({k: s.get(k) for k in ("shell_id", "program_name", "title", "population", "datasets")}
                   | {"uploaded": "uploaded" in p.parts})
    return out


@mcp.tool()
def get_shell(shell_id: str) -> dict:
    """Return one table shell in full: population, treatment variable, big N rule, row layout,
    sort order, decimal and percentage rules, mock layout and footnotes.
    shell_id: e.g. 'T-14.1.1' or the program name."""
    s = _find_shell(shell_id)
    if s is None:
        return {"error": f"No shell '{shell_id}'. Call list_shells for valid IDs."}
    return s


@mcp.tool()
def get_adam_spec(dataset: str) -> dict:
    """Return the ADaM specification (variables, labels, types, codelists, derivations) for one
    dataset, e.g. 'ADSL', 'ADAE', 'ADLB'."""
    ds = dataset.strip().upper()
    rows = [r for r in _csv(STUDY / "adam_spec.csv") if r["DATASET"] == ds]
    if not rows:
        names = sorted({r["DATASET"] for r in _csv(STUDY / "adam_spec.csv")})
        return {"error": f"No spec for '{ds}'. Available: {names}"}
    return {"dataset": ds, "variables": [{k: v for k, v in r.items() if k != "DATASET"} for r in rows]}


@mcp.tool()
def get_sdtm_mapping(domain: str = "") -> dict:
    """Return the CRF-to-SDTM mapping rows (annotated CRF spec). Filter by SDTM domain
    (e.g. 'AE', 'DM', 'LB') or leave blank for the list of domains."""
    rows = _csv(STUDY / "crf_spec.csv")
    if not domain:
        return {"domains": sorted({r["SDTM_DOMAIN"] for r in rows}), "hint": "Call again with a domain."}
    d = domain.strip().upper()
    sel = [r for r in rows if r["SDTM_DOMAIN"] == d]
    return {"domain": d, "fields": sel} if sel else {"error": f"No CRF fields map to '{d}'."}


@mcp.tool()
def get_dataset_profile(dataset: str) -> dict:
    """Profile an ADaM dataset without returning subject-level rows: number of records and
    subjects, and for each variable its distinct values with counts (if 30 or fewer) or its
    min/max/missing count. Use it to confirm exact values to filter or group on."""
    path = ADAM / f"{dataset.strip().lower()}.csv"
    if not path.exists():
        return {"error": f"No dataset '{dataset}'. Available: {sorted(p.stem.upper() for p in ADAM.glob('*.csv'))}"}
    rows = _csv(path)
    prof = {}
    for var in rows[0].keys():
        vals = [r[var] for r in rows]
        missing = sum(1 for v in vals if v == "")
        present = [v for v in vals if v != ""]
        distinct = sorted(set(present))
        try:
            nums = [float(v) for v in present]
            numeric = True
        except ValueError:
            numeric = False
        if var in ("USUBJID", "SUBJID"):
            prof[var] = {"distinct": len(distinct), "missing": missing}
        elif len(distinct) <= 30:
            prof[var] = {"values": {v: present.count(v) for v in distinct}, "missing": missing}
        elif numeric:
            prof[var] = {"min": min(nums), "max": max(nums), "distinct": len(distinct), "missing": missing}
        else:
            prof[var] = {"distinct": len(distinct), "example": distinct[:3], "missing": missing}
    return {"dataset": dataset.upper(), "records": len(rows),
            "subjects": len({r["USUBJID"] for r in rows}), "variables": prof}


@mcp.tool()
def get_programming_standards() -> str:
    """House SAS programming conventions for this study: environment, output layout, naming, checks."""
    return (STUDY / "programming_standards.md").read_text(encoding="utf-8")


if __name__ == "__main__":
    mcp.run(show_banner=False)
