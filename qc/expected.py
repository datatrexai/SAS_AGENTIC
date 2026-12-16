"""Independent QC: a Python double-programme of each shell, run on the mock ADaM data.

These are written separately from anything the model produces. They give the numbers the SAS
program should reproduce, the way a QC programmer would in a double-programming workflow.
"""
from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
ADAM = ROOT / "data" / "adam"
ARMS = {1: "Placebo", 2: "ZX-101 10 mg", 3: "ZX-101 20 mg", 99: "Total"}


def load(name: str) -> pd.DataFrame:
    return pd.read_csv(ADAM / f"{name}.csv", keep_default_na=False, na_values=[""])


def _safety():
    adsl = load("adsl")
    saf = adsl[adsl.SAFFL == "Y"].copy()
    saf["TRT01AN"] = saf.TRT01AN.astype(int)
    tot = saf.copy()
    tot["TRT01AN"] = 99
    return pd.concat([saf, tot])


def big_n(include_total: bool = True) -> dict[int, int]:
    s = _safety()
    n = s.groupby("TRT01AN").USUBJID.nunique().to_dict()
    return {k: v for k, v in n.items() if include_total or k != 99}


def sas_round(x: float, dec: int) -> str:
    """Format like SAS put(round(x, 10**-dec), w.dec): half away from zero, not Python's half-even."""
    q = Decimal(1).scaleb(-dec)
    return str(Decimal(repr(round(float(x), 10))).quantize(q, rounding=ROUND_HALF_UP))


def _npct(n: int, d: int) -> str:
    if n == 0:
        return "0"
    return f"{n} ({sas_round(100 * n / d, 1)})"


def _cont(x: pd.Series, dec: int) -> list[tuple[str, str]]:
    x = x.dropna()
    if x.empty:
        return [("n", "0"), ("Mean (SD)", ""), ("Median", ""), ("Min, Max", "")]
    sd = sas_round(x.std(), dec + 2) if len(x) > 1 else "-"
    return [
        ("n", f"{len(x)}"),
        ("Mean (SD)", f"{sas_round(x.mean(), dec + 1)} ({sd})"),
        ("Median", sas_round(x.median(), dec + 1)),
        ("Min, Max", f"{sas_round(x.min(), dec)}, {sas_round(x.max(), dec)}"),
    ]


def _header(n: dict[int, int], codes) -> list[str]:
    return [f"{ARMS[c]} (N={n[c]})" for c in codes]


def demog() -> pd.DataFrame:
    s = _safety()
    n = big_n()
    codes = [1, 2, 3, 99]
    rows = []

    def add_cont(label, var, dec):
        rows.append([label] + [""] * 4)
        per = {c: _cont(s[s.TRT01AN == c][var].astype(float), dec) for c in codes}
        for i, (stat, _) in enumerate(per[1]):
            rows.append([f"  {stat}"] + [per[c][i][1] for c in codes])

    def add_cat(label, var, levels, labels=None):
        rows.append([label] + [""] * 4)
        for lv in levels:
            cells = [_npct(int((s[(s.TRT01AN == c)][var] == lv).sum()), n[c]) for c in codes]
            rows.append([f"  {(labels or {}).get(lv, lv)}"] + cells)

    add_cont("Age (years)", "AGE", 0)
    add_cat("Age group, n (%)", "AGEGR1", ["<65", ">=65"])
    add_cat("Sex, n (%)", "SEX", ["F", "M"], {"F": "Female", "M": "Male"})
    add_cat("Race, n (%)", "RACE", ["AMERICAN INDIAN OR ALASKA NATIVE", "ASIAN", "BLACK OR AFRICAN AMERICAN", "WHITE", "MULTIPLE"])
    add_cat("Ethnicity, n (%)", "ETHNIC", ["HISPANIC OR LATINO", "NOT HISPANIC OR LATINO"])
    add_cont("Baseline weight (kg)", "WEIGHTBL", 1)
    add_cont("Baseline BMI (kg/m2)", "BMIBL", 1)
    return pd.DataFrame(rows, columns=["Characteristic"] + _header(n, codes))


def ae_soc_pt() -> pd.DataFrame:
    n = big_n()
    codes = [1, 2, 3, 99]
    ae = load("adae")
    ae = ae[(ae.SAFFL == "Y") & (ae.TRTEMFL == "Y")].copy()
    ae["TRT01AN"] = ae.TRT01AN.astype(int)
    tot = ae.copy()
    tot["TRT01AN"] = 99
    ae = pd.concat([ae, tot])

    def counts(df):
        return {c: df[df.TRT01AN == c].USUBJID.nunique() for c in codes}

    rows = [["Subjects with at least one TEAE"] + [_npct(v, n[c]) for c, v in counts(ae).items()]]
    soc_tot = ae[ae.TRT01AN == 99].groupby("AEBODSYS").USUBJID.nunique()
    soc_order = sorted(soc_tot.index, key=lambda s: (-soc_tot[s], s))
    for soc in soc_order:
        sdf = ae[ae.AEBODSYS == soc]
        rows.append([soc] + [_npct(v, n[c]) for c, v in counts(sdf).items()])
        pt_tot = sdf[sdf.TRT01AN == 99].groupby("AEDECOD").USUBJID.nunique()
        for pt in sorted(pt_tot.index, key=lambda p: (-pt_tot[p], p)):
            rows.append([f"  {pt}"] + [_npct(v, n[c]) for c, v in counts(sdf[sdf.AEDECOD == pt]).items()])
    return pd.DataFrame(rows, columns=["System Organ Class / Preferred Term"] + _header(n, codes))


def lab_shift() -> pd.DataFrame:
    n = big_n()
    codes = [1, 2, 3]
    lb = load("adlb")
    lb = lb[(lb.SAFFL == "Y") & (lb.ANL01FL == "Y") & lb.PARAMCD.isin(["ALT", "AST", "BILI"])].copy()
    lb["TRT01AN"] = lb.TRT01AN.astype(int)
    base = lb[lb.ABLFL == "Y"][["USUBJID", "PARAMCD", "BNRIND"]].drop_duplicates()
    post = lb[lb.AVISITN > 0]
    rank = {"HIGH": 3, "LOW": 2, "NORMAL": 1}
    worst = (post.assign(r=post.ANRIND.map(rank))
             .sort_values("r").groupby(["USUBJID", "PARAMCD", "PARAM", "PARAMN", "TRT01AN"]).tail(1)
             [["USUBJID", "PARAMCD", "PARAM", "PARAMN", "TRT01AN", "ANRIND"]])
    sh = worst.merge(base, on=["USUBJID", "PARAMCD"], how="inner")
    cats = ["LOW", "NORMAL", "HIGH"]
    cols = ["Parameter / Baseline"] + [f"{ARMS[c]} (N={n[c]}): worst {w}" for c in codes for w in cats]
    rows = []
    for (paramn, param), pdf in sh.groupby(["PARAMN", "PARAM"]):
        rows.append([param] + [""] * 9)
        rows.append(["  n"] + [str(pdf[pdf.TRT01AN == c].USUBJID.nunique()) if w == "LOW" else "" for c in codes for w in cats])
        for b in cats:
            cells = []
            for c in codes:
                d = pdf[pdf.TRT01AN == c].USUBJID.nunique()
                for w in cats:
                    k = int(((pdf.TRT01AN == c) & (pdf.BNRIND == b) & (pdf.ANRIND == w)).sum())
                    cells.append(_npct(k, d))
            rows.append([f"  {b}"] + cells)
    return pd.DataFrame(rows, columns=cols)


QC_BY_PROGRAM = {
    "t_14_1_1_demog": demog,
    "t_14_3_1_2_ae_soc_pt": ae_soc_pt,
    "t_14_3_4_1_lab_shift": lab_shift,
}


def expected_table(program_name: str) -> pd.DataFrame | None:
    fn = QC_BY_PROGRAM.get(program_name.replace(".sas", ""))
    return fn() if fn else None


if __name__ == "__main__":
    for k, f in QC_BY_PROGRAM.items():
        print(k)
        print(f().to_string(index=False)[:1500])
        print()
