# ZX101-301 programming conventions (house standards, fictional)

## Environment
- Programs run in batch from `/studies/zx101-301/programs/tables/`.
- `autoexec.sas` assigns `libname adam "&adampath" access=readonly;`. Programs may re-assign it
  with the `%let` path from `get_study_info` so they also run stand-alone.
- Output RTFs go to the `output_path` in `get_study_info`.

## Output layout
- Landscape, `options orientation=landscape nodate nonumber missing=' ' center;`
- `ods rtf file="&outpath/&progname..rtf" style=journal bodytitle;`
- Font: Courier New 9pt (8pt allowed for wide shift tables), set with
  `style(report)=[font_face='Courier New' font_size=9pt]` and the same for header and column.
- Title 1: `ZX101-301` left, `Page ^{thispage} of ^{lastpage}` right (`j=l` / `j=r`).
- Title 2: the shell title. Title 3: the population, e.g. `Safety Analysis Set`.
- Last footnote: `Program: &progname..sas   Output: &progname..rtf   Run: &sysdate9 &systime`.

## Naming
- Temporary datasets: `_t_` prefix. Macro variables for big N: `n1`, `n2`, `n3`, `n99` (Total).
- Order variables: `ord1` (block), `ord2` (row within block), `ord3` if needed.
- Display columns: `col1`, `col2`, `col3`, `col99` (or `c1_low`, `c1_nor`, ... for shift tables).

## Reusable checks
- After every merge that should be one-to-one, add
  `if a and not b then put "WARN" "ING: unmatched " usubjid=;` style checks (split the keyword so the
  log scan only fires on real issues).
- Assert big N: `%if &n99 ne %eval(&n1+&n2+&n3) %then %put ERR%str(OR): total N mismatch;`
