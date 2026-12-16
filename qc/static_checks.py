"""Static review of a generated SAS program against its shell and the ADaM spec.

SAS cannot run on Streamlit Cloud, so these checks catch the mistakes a lead programmer looks
for first: wrong population, planned instead of actual treatment, big N taken from the wrong
dataset, hard-coded numbers, variables that are not in the spec, missing footnotes, unclosed steps.
Each check returns PASS, WARN or FAIL with the evidence it found.
"""
from __future__ import annotations

import csv
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SPEC = ROOT / "data" / "study" / "adam_spec.csv"

# SAS keywords, functions and options that can look like variable names. Kept short on purpose:
# we only test tokens that look like ADaM variables (see ADAM_LIKE).
ADAM_LIKE = re.compile(r"\b([A-Za-z][A-Za-z0-9]{1,7}(?:FL|DT|DTC|DY|CD|PN|AN|BL|GR1N?|IND|SEQ))\b")
SAS_WORDS = {"nodupkey", "missing", "proc", "nway", "nofreq", "cards", "datalines", "outpct", "bodsys",
             "spanrows", "nocenter", "keepfl", "spacing", "flow"}


def _spec_vars() -> dict[str, set[str]]:
    out: dict[str, set[str]] = {}
    with SPEC.open(encoding="utf-8") as f:
        for r in csv.DictReader(f):
            out.setdefault(r["DATASET"], set()).add(r["VARIABLE"].upper())
    return out


def _strip_comments(code: str) -> str:
    code = re.sub(r"/\*.*?\*/", " ", code, flags=re.S)
    return re.sub(r"(?m)^\s*\*[^;]*;", " ", code)


def _strip_strings(code: str) -> str:
    return re.sub(r"'[^']*'|\"[^\"]*\"", "''", code)


def _resolve_lets(code: str) -> str:
    """Substitute simple %let macro variables (&popfl -> saffl) so checks see the real names."""
    lets = dict((k.lower(), v.strip()) for k, v in re.findall(r"%let\s+(\w+)\s*=\s*([^;]*);", code, flags=re.I))
    for _ in range(3):
        code = re.sub(r"&(\w+)\.?", lambda m: lets.get(m.group(1).lower(), m.group(0)), code)
    return code


def _created_vars(code: str) -> set[str]:
    """Variables the program creates itself (assignments, AS aliases, rename/out targets)."""
    made = set(m.upper() for m in re.findall(r"\b([A-Za-z_]\w*)\s*=(?!=)", code))
    made |= set(m.upper() for m in re.findall(r"\bas\s+([A-Za-z_]\w*)", code, flags=re.I))
    made |= set(m.upper() for m in re.findall(r"\bretain\s+([A-Za-z_]\w*)", code, flags=re.I))
    return made


def run_checks(code: str, shell: dict) -> list[dict]:
    res: list[dict] = []

    def add(name, status, detail):
        res.append({"Check": name, "Result": status, "Detail": detail})

    raw = code
    body = _resolve_lets(_strip_comments(code))
    body = re.sub(r"%str\((?:[^()]|\([^()]*\))*\)", "''", body, flags=re.I)
    nostr = _strip_strings(body)
    low = nostr.lower()
    spec = _spec_vars()
    used_ds = [d.upper() for d in shell.get("datasets", [])]

    # 1. Header
    head = raw[:2500].lower()
    ok = all(k in head for k in ["program", shell.get("shell_id", "").lower()]) and "modification" in head
    add("Program header", "PASS" if ok else "WARN",
        "Header names the program, shell ID and modification history" if ok
        else "Header should name the program, the shell ID and include a modification history")

    # 2. Parameters
    n_let = len(re.findall(r"%let\s+\w+\s*=", raw, flags=re.I))
    add("Parameters at top (%let)", "PASS" if n_let >= 3 else "WARN", f"{n_let} %let statements")

    # 3. ADaM only
    sdtm_refs = re.findall(r"\bsdtm\.\w+", low)
    add("Inputs are ADaM only", "FAIL" if sdtm_refs else "PASS",
        f"Reads SDTM: {sorted(set(sdtm_refs))}" if sdtm_refs else "Only adam.* datasets read")
    for d in used_ds:
        if f"adam.{d.lower()}" not in low:
            add(f"Reads ADAM.{d}", "FAIL", f"The shell needs {d} but the program never reads adam.{d.lower()}")

    # 4. Population flag
    pop = shell.get("population_filter", "")
    flags = sorted(set(re.findall(r"\b([A-Z0-9]+FL)\b", pop)))
    for fl in flags:
        present = re.search(rf"\b{fl.lower()}\s*(=|eq)\s*''", low) or re.search(rf"\b{fl.lower()}\s+in\s*\(", low)
        add(f"Population filter {fl}", "PASS" if present else "FAIL",
            f"{fl} = 'Y' applied" if present else f"Shell requires {fl} = 'Y'; not found in a where/if")

    # 5. Actual vs planned treatment
    tv = shell.get("treatment_variable", "")
    if "actual" in tv.lower():
        uses_a = "trt01a" in low
        uses_p = re.search(r"\btrt01pn?\b", low)
        status = "PASS" if uses_a and not uses_p else "FAIL"
        add("Actual treatment (TRT01A/TRT01AN)", status,
            "Uses actual treatment" if status == "PASS"
            else "Shell is by actual treatment; program uses planned (TRT01P) or no treatment variable")

    # 6. Big N from ADSL with population flag, into macro variables
    sql_into = "adam.adsl" in low and re.search(r"\binto\s*:", low)
    add("Big N from ADSL into macro variables", "PASS" if sql_into else "WARN",
        "Big N read from adam.adsl into macro variables" if sql_into
        else "Expected big N from adam.adsl via proc sql into :n1-:n.. (house standard)")

    # 7. Hard-coded big N or counts
    hard = re.findall(r"\(\s*n\s*=\s*\d+\s*\)", body, flags=re.I)
    add("No hard-coded N", "FAIL" if hard else "PASS",
        f"Hard-coded: {hard[:3]}" if hard else "Column N built from macro variables")

    # 8. Shell variables used
    shell_vars = {r.get("variable") for r in shell.get("rows", []) if r.get("variable")}
    missing = sorted(v for v in shell_vars if v and v.lower() not in low)
    add("Every shell variable used", "FAIL" if missing else "PASS",
        f"Not used: {missing}" if missing else f"All of {sorted(v for v in shell_vars if v)} used")

    # 9. Variables not in the ADaM spec
    allowed = set().union(*(spec.get(d, set()) for d in used_ds)) if used_ds else set().union(*spec.values())
    created = _created_vars(nostr)
    unknown = sorted({t.upper() for t in ADAM_LIKE.findall(nostr)} - allowed - created
                     - {w.upper() for w in SAS_WORDS})
    add("Variables exist in ADaM spec", "WARN" if unknown else "PASS",
        f"Not in spec for {used_ds} and not created in the program: {unknown}" if unknown
        else "All ADaM-style variables are in the spec or created in the program")

    # 10. Titles and footnotes match the shell
    title = shell.get("title", "")
    add("Title from shell", "PASS" if title[:40].lower() in raw.lower() else "WARN",
        "Title text matches shell" if title[:40].lower() in raw.lower() else f"Expected title: {title}")
    miss_fn = [f for f in shell.get("footnotes", []) if f[:35].lower() not in raw.lower()]
    add("Footnotes from shell", "FAIL" if miss_fn else "PASS",
        f"Missing: {miss_fn}" if miss_fn else f"All {len(shell.get('footnotes', []))} footnotes present")

    # 11. Output
    rtf_open = re.search(r"ods\s+rtf\s+file", low)
    rtf_close = re.search(r"ods\s+rtf\s+close", low)
    add("ODS RTF opened and closed", "PASS" if rtf_open and rtf_close else "FAIL",
        "ods rtf file= ... ods rtf close" if rtf_open and rtf_close else "ODS RTF destination not opened/closed")
    add("PROC REPORT", "PASS" if "proc report" in low else "FAIL",
        "proc report used" if "proc report" in low else "No proc report")

    # 12. Step hygiene
    starts = len(re.findall(r"(?m)^\s*(?:data\s+(?!=)[\w.]|proc\s+\w)", low))
    closers = len(re.findall(r"\b(?:run|quit)\s*;", low))
    add("Every step closed (run;/quit;)", "PASS" if closers >= starts else "WARN",
        f"{starts} steps, {closers} run;/quit;")
    cleanup = re.search(r"proc\s+datasets.*?delete", low, flags=re.S)
    add("Temporary datasets cleaned up", "PASS" if cleanup else "WARN",
        "proc datasets delete found" if cleanup else "No proc datasets ... delete at the end")

    # 13. Zero rows kept
    frame = re.search(r"(dummy|frame|template|shell|preloadfmt|completetypes|sparse)", low)
    add("Zero-count rows kept", "PASS" if frame else "WARN",
        "Dummy/frame dataset or completetypes found" if frame
        else "No dummy frame/completetypes: categories with no subjects may disappear")

    # Shell-specific rules
    pid = shell.get("program_name", "")
    if "ae_" in pid:
        ok = "trtemfl" in low
        add("Treatment-emergent only (TRTEMFL)", "PASS" if ok else "FAIL",
            "TRTEMFL used" if ok else "AE table must restrict to TRTEMFL='Y'")
        ok = re.search(r"count\s*\(\s*distinct\s+usubjid", low) or "nodupkey" in low
        add("Subjects counted once", "PASS" if ok else "FAIL",
            "Distinct subject counting" if ok else "No count(distinct usubjid) or nodupkey: events may be counted, not subjects")
    if "shift" in pid:
        ok = "bnrind" in low and "anrind" in low and re.search(r"avisitn\s*>\s*0", low)
        add("Baseline vs worst post-baseline", "PASS" if ok else "FAIL",
            "BNRIND, ANRIND and AVISITN > 0 used" if ok else "Needs BNRIND, ANRIND and post-baseline AVISITN > 0")
    return res


def summary(results: list[dict]) -> dict:
    return {s: sum(1 for r in results if r["Result"] == s) for s in ("PASS", "WARN", "FAIL")}
