"""Generate the fictional mock study ZX101-301 used by the app.

Everything here is invented: the drug (ZX-101), the study, the sites and the subjects.
Run from the repo root:  python scripts/generate_mock_study.py
The output is deterministic (fixed seed), so the committed files can be regenerated exactly.
"""
from __future__ import annotations

import csv
import random
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ADAM = ROOT / "data" / "adam"
STUDYID = "ZX101-301"
SEED = 301

ARMS = [(1, "Placebo"), (2, "ZX-101 10 mg"), (3, "ZX-101 20 mg")]
RACES = ["WHITE", "BLACK OR AFRICAN AMERICAN", "ASIAN", "AMERICAN INDIAN OR ALASKA NATIVE", "MULTIPLE"]
RACE_W = [0.68, 0.14, 0.12, 0.03, 0.03]
SITES = ["101", "102", "103", "201", "202", "301"]

# (SOC, PT, base probability, extra probability per active dose level)
AE_DICT = [
    ("Gastrointestinal disorders", "Nausea", 0.08, 0.05),
    ("Gastrointestinal disorders", "Diarrhoea", 0.07, 0.03),
    ("Gastrointestinal disorders", "Abdominal pain upper", 0.03, 0.02),
    ("Nervous system disorders", "Headache", 0.12, 0.03),
    ("Nervous system disorders", "Dizziness", 0.04, 0.02),
    ("Infections and infestations", "Nasopharyngitis", 0.10, 0.00),
    ("Infections and infestations", "Upper respiratory tract infection", 0.06, 0.01),
    ("Investigations", "Alanine aminotransferase increased", 0.01, 0.03),
    ("Skin and subcutaneous tissue disorders", "Rash", 0.03, 0.02),
    ("Skin and subcutaneous tissue disorders", "Pruritus", 0.02, 0.02),
    ("General disorders and administration site conditions", "Fatigue", 0.05, 0.02),
    ("Musculoskeletal and connective tissue disorders", "Back pain", 0.05, 0.00),
]
VERBATIM = {
    "Nausea": ["NAUSEA", "FEELING SICK", "nausea"],
    "Diarrhoea": ["DIARRHEA", "LOOSE STOOLS"],
    "Abdominal pain upper": ["UPPER ABDOMINAL PAIN", "STOMACH ACHE"],
    "Headache": ["HEADACHE", "HEAD ACHE", "headache"],
    "Dizziness": ["DIZZINESS", "DIZZY"],
    "Nasopharyngitis": ["COMMON COLD", "NASOPHARYNGITIS"],
    "Upper respiratory tract infection": ["URTI", "UPPER RESPIRATORY INFECTION"],
    "Alanine aminotransferase increased": ["ALT INCREASED", "ELEVATED ALT"],
    "Rash": ["RASH", "SKIN RASH"],
    "Pruritus": ["ITCHING", "PRURITUS"],
    "Fatigue": ["FATIGUE", "TIREDNESS"],
    "Back pain": ["BACK PAIN", "LOWER BACK PAIN"],
}

# PARAMCD, PARAM, unit, low, high, mean, sd, active shift per dose level
LABS = [
    ("ALT", "Alanine Aminotransferase (U/L)", "U/L", 7, 55, 28, 11, 6.0),
    ("AST", "Aspartate Aminotransferase (U/L)", "U/L", 8, 48, 25, 9, 4.0),
    ("BILI", "Bilirubin (umol/L)", "umol/L", 3, 21, 10, 4, 0.8),
    ("CREAT", "Creatinine (umol/L)", "umol/L", 53, 106, 80, 15, 1.0),
]
VISITS = [(0, "Baseline", 0), (2, "Week 2", 14), (4, "Week 4", 28), (8, "Week 8", 56), (12, "Week 12", 84)]


def write(path: Path, rows: list[dict]) -> None:
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)


def nr(val: float, lo: float, hi: float) -> str:
    return "LOW" if val < lo else "HIGH" if val > hi else "NORMAL"


def main() -> None:
    rng = random.Random(SEED)
    adsl, adae, adlb = [], [], []
    n_rand = 156
    for i in range(1, n_rand + 1):
        site = rng.choice(SITES)
        subjid = f"{site}-{i:03d}"
        usubjid = f"{STUDYID}-{subjid}"
        armn, arm = ARMS[(i - 1) % 3]
        # Two randomised subjects never dosed (SAFFL=N); one received the wrong kit (actual != planned).
        dosed = i not in (17, 88)
        act_n, act = (2, "ZX-101 10 mg") if i == 43 else (armn, arm)
        age = max(18, min(84, int(rng.gauss(54, 13))))
        sex = "F" if rng.random() < 0.52 else "M"
        race = rng.choices(RACES, RACE_W)[0]
        ethnic = "HISPANIC OR LATINO" if rng.random() < 0.11 else "NOT HISPANIC OR LATINO"
        height = round(rng.gauss(162 if sex == "F" else 176, 7), 1)
        weight = round(rng.gauss(72 if sex == "F" else 85, 13), 1)
        bmi = round(weight / (height / 100) ** 2, 1)
        rand = date(2025, 2, 3) + timedelta(days=rng.randint(0, 240))
        trtsdt = rand + timedelta(days=1) if dosed else None
        discont = dosed and rng.random() < 0.1
        dur = rng.randint(20, 80) if discont else 84
        trtedt = trtsdt + timedelta(days=dur) if dosed else None
        adsl.append({
            "STUDYID": STUDYID, "USUBJID": usubjid, "SUBJID": subjid, "SITEID": site,
            "AGE": age, "AGEU": "YEARS", "AGEGR1": "<65" if age < 65 else ">=65", "AGEGR1N": 1 if age < 65 else 2,
            "SEX": sex, "RACE": race, "ETHNIC": ethnic,
            "ARM": arm, "TRT01P": arm, "TRT01PN": armn,
            "TRT01A": act if dosed else "", "TRT01AN": act_n if dosed else "",
            "RANDFL": "Y", "ITTFL": "Y", "SAFFL": "Y" if dosed else "N",
            "RANDDT": rand.isoformat(),
            "TRTSDT": trtsdt.isoformat() if dosed else "", "TRTEDT": trtedt.isoformat() if dosed else "",
            "EOSSTT": "DISCONTINUED" if discont else "COMPLETED",
            "HEIGHTBL": height, "WEIGHTBL": weight, "BMIBL": bmi,
        })
        if not dosed:
            continue
        dose_level = act_n - 1  # 0 placebo, 1 low, 2 high

        # Adverse events
        seq = 0
        for soc, pt, p0, pdose in AE_DICT:
            if rng.random() < p0 + pdose * dose_level:
                n_ep = 2 if rng.random() < 0.15 else 1
                for _ in range(n_ep):
                    seq += 1
                    # A few events start before first dose: not treatment-emergent.
                    pre = rng.random() < 0.06
                    astdy = rng.randint(-10, -1) if pre else rng.randint(1, dur)
                    astdt = trtsdt + timedelta(days=astdy - (0 if astdy < 0 else 1))
                    sev = rng.choices(["MILD", "MODERATE", "SEVERE"], [0.62, 0.31, 0.07])[0]
                    adae.append({
                        "STUDYID": STUDYID, "USUBJID": usubjid, "AESEQ": seq,
                        "TRT01A": act, "TRT01AN": act_n, "SAFFL": "Y",
                        "AETERM": rng.choice(VERBATIM[pt]), "AEDECOD": pt, "AEBODSYS": soc,
                        "AESEV": sev, "ASEVN": {"MILD": 1, "MODERATE": 2, "SEVERE": 3}[sev],
                        "AESER": "Y" if sev == "SEVERE" and rng.random() < 0.4 else "N",
                        "AREL": rng.choices(["NOT RELATED", "RELATED"], [0.7 - 0.1 * dose_level, 0.3 + 0.1 * dose_level])[0],
                        "ASTDT": astdt.isoformat(), "ASTDY": astdy,
                        "TRTEMFL": "N" if pre else "Y",
                    })

        # Laboratory
        for paramcd, param, unit, lo, hi, mu, sd, shift in LABS:
            base = max(lo * 0.5, rng.gauss(mu, sd))
            for avisitn, avisit, day in VISITS:
                if day > dur + 3:
                    continue
                if avisitn > 0 and rng.random() < 0.04:  # occasional missed sample
                    continue
                val = base if avisitn == 0 else max(lo * 0.4, base + rng.gauss(shift * dose_level * (avisitn / 12), sd * 0.6))
                val = round(val, 1)
                adlb.append({
                    "STUDYID": STUDYID, "USUBJID": usubjid,
                    "TRT01A": act, "TRT01AN": act_n, "SAFFL": "Y",
                    "PARAMCD": paramcd, "PARAM": param, "PARAMN": [l[0] for l in LABS].index(paramcd) + 1,
                    "AVISIT": avisit, "AVISITN": avisitn, "ADY": day if avisitn else 1,
                    "AVAL": val, "BASE": round(base, 1), "CHG": "" if avisitn == 0 else round(val - base, 1),
                    "ANRLO": lo, "ANRHI": hi, "ANRIND": nr(val, lo, hi), "BNRIND": nr(base, lo, hi),
                    "ABLFL": "Y" if avisitn == 0 else "", "ANL01FL": "Y",
                })

    write(ADAM / "adsl.csv", adsl)
    write(ADAM / "adae.csv", adae)
    write(ADAM / "adlb.csv", adlb)
    print(f"ADSL {len(adsl)}  ADAE {len(adae)}  ADLB {len(adlb)}")


if __name__ == "__main__":
    main()
