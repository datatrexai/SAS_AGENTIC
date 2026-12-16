/*******************************************************************************
* Program      : t_14_1_1_demog.sas
* Study        : ZX101-301 (fictional mock study)
* Shell        : T-14.1.1  Table 14.1.1 Demographic and Baseline Characteristics
* Population   : Safety Analysis Set (ADSL.SAFFL = 'Y'), by actual treatment
* Inputs       : ADAM.ADSL
* Output       : t_14_1_1_demog.rtf
* Author       : Reference programme (hand-written gold standard for the demo)
* SAS version  : SAS 9.4M8 / Viya compatible
*
* Modification history
* Date        Who         Change
* ----------  ----------  ------------------------------------------------------
* 2026-12-16  Reference   Initial version
*******************************************************************************/

options validvarname=upcase msglevel=i nodate nonumber orientation=landscape missing=' ';

%let study    = ZX101-301;
%let shellid  = T-14.1.1;
%let progname = t_14_1_1_demog;
%let adampath = /studies/zx101-301/data/adam;
%let outpath  = /studies/zx101-301/output/tables;
%let popfl    = saffl;
%let trtvar   = trt01an;

libname adam "&adampath" access=readonly;

/* Analysis population: actual treatment, plus a Total column (code 99) built by duplication */
data _t_adsl;
  set adam.adsl(where=(&popfl = 'Y'));
  output;
  &trtvar = 99;
  output;
run;

/* Big N per column from ADSL (shell: N = Safety Analysis Set by actual treatment) */
proc sql noprint;
  select count(distinct usubjid) into :n1 trimmed from _t_adsl where &trtvar = 1;
  select count(distinct usubjid) into :n2 trimmed from _t_adsl where &trtvar = 2;
  select count(distinct usubjid) into :n3 trimmed from _t_adsl where &trtvar = 3;
  select count(distinct usubjid) into :n99 trimmed from _t_adsl where &trtvar = 99;
quit;

%macro chk_n;
  %if &n99 ne %eval(&n1 + &n2 + &n3) %then %put ERR%str(OR): total N &n99 is not the sum of the arms;
%mend chk_n;
%chk_n

/*------------------------------------------------------------------------------
  Continuous variables: n, Mean (SD), Median, Min, Max
  Decimal rule from shell: mean/median raw+1, SD raw+2, min/max raw
------------------------------------------------------------------------------*/
%macro cont(var=, ord1=, label=, dec=0);
  proc summary data=_t_adsl nway;
    class &trtvar;
    var &var;
    output out=_t_s_&var n=n mean=mean std=sd median=median min=min max=max;
  run;

  data _t_c_&var;
    set _t_s_&var;
    length label $60 value $30;
    ord1 = &ord1;
    ord2 = 1; label = 'n';         value = strip(put(n, 3.));                            output;
    ord2 = 2; label = 'Mean (SD)'; value = strip(put(round(mean, 10**-(&dec+1)), 8.%eval(&dec+1)))
                                        || ' (' || strip(put(round(sd, 10**-(&dec+2)), 8.%eval(&dec+2))) || ')'; output;
    ord2 = 3; label = 'Median';    value = strip(put(round(median, 10**-(&dec+1)), 8.%eval(&dec+1))); output;
    ord2 = 4; label = 'Min, Max';  value = strip(put(min, 8.&dec)) || ', ' || strip(put(max, 8.&dec)); output;
    keep &trtvar ord1 ord2 label value;
  run;

  data _t_h_&var;
    length label $60;
    ord1 = &ord1; ord2 = 0; label = "&label";
  run;
%mend cont;

/*------------------------------------------------------------------------------
  Categorical variables: n (%) with big N as denominator.
  A dummy frame of every level x every column keeps zero rows (shell: show_zero_rows).
------------------------------------------------------------------------------*/
%macro cat(var=, ord1=, label=, levels=, displays=);
  data _t_frame_&var;
    length level $60 label $60;
    %local i;
    %do i = 1 %to %sysfunc(countw(&levels, |));
      level = "%scan(&levels, &i, |)";
      label = "%scan(&displays, &i, |)";
      ord2 = &i;
      do &trtvar = 1, 2, 3, 99; output; end;
    %end;
  run;

  proc sql;
    create table _t_n_&var as
    select &trtvar, &var as level length=60, count(distinct usubjid) as n
    from _t_adsl
    group by &trtvar, &var;
  quit;

  proc sort data=_t_frame_&var; by &trtvar level; run;
  proc sort data=_t_n_&var;     by &trtvar level; run;

  data _t_c_&var;
    merge _t_frame_&var(in=a) _t_n_&var(in=b);
    by &trtvar level;
    if b and not a then put "WARN" "ING: level not in shell frame " level=;
    if a;
    length value $30;
    ord1 = &ord1;
    if missing(n) then n = 0;
    if      &trtvar = 1  then den = &n1;
    else if &trtvar = 2  then den = &n2;
    else if &trtvar = 3  then den = &n3;
    else if &trtvar = 99 then den = &n99;
    if n = 0 then value = '0';
    else value = strip(put(n, 3.)) || ' (' || strip(put(round(100 * n / den, 0.1), 5.1)) || ')';
    keep &trtvar ord1 ord2 label value;
  run;

  data _t_h_&var;
    length label $60;
    ord1 = &ord1; ord2 = 0; label = "&label";
  run;
%mend cat;

%cont(var=age,      ord1=1, label=%str(Age (years)),          dec=0)
%cat (var=agegr1,   ord1=2, label=%str(Age group, n (%)),     levels=%str(<65|>=65), displays=%str(<65|>=65))
%cat (var=sex,      ord1=3, label=%str(Sex, n (%)),           levels=F|M, displays=Female|Male)
%cat (var=race,     ord1=4, label=%str(Race, n (%)),
      levels=%str(AMERICAN INDIAN OR ALASKA NATIVE|ASIAN|BLACK OR AFRICAN AMERICAN|WHITE|MULTIPLE),
      displays=%str(American Indian or Alaska Native|Asian|Black or African American|White|Multiple))
%cat (var=ethnic,   ord1=5, label=%str(Ethnicity, n (%)),
      levels=%str(HISPANIC OR LATINO|NOT HISPANIC OR LATINO),
      displays=%str(Hispanic or Latino|Not Hispanic or Latino))
%cont(var=weightbl, ord1=6, label=%str(Baseline weight (kg)), dec=1)
%cont(var=bmibl,    ord1=7, label=%str(Baseline BMI (kg/m2)), dec=1)

/* Stack, transpose to one column per treatment (col1 col2 col3 col99) */
data _t_long;
  set _t_c_:;
run;

proc sort data=_t_long; by ord1 ord2 label &trtvar; run;

proc transpose data=_t_long out=_t_wide(drop=_name_) prefix=col;
  by ord1 ord2 label;
  id &trtvar;
  var value;
run;

data _t_final;
  set _t_h_: _t_wide;
  if ord2 > 0 then label = '   ' || label;
run;

proc sort data=_t_final; by ord1 ord2; run;

/*------------------------------------------------------------------------------
  Output: RTF, landscape, Courier New 9pt, titles and footnotes exactly as shell
------------------------------------------------------------------------------*/
ods listing close;
ods escapechar = '^';
ods rtf file="&outpath/&progname..rtf" style=journal bodytitle;

title1 j=l "&study" j=r "Page ^{thispage} of ^{lastpage}";
title2 "Table 14.1.1 Demographic and Baseline Characteristics";
title3 "Safety Analysis Set";
footnote1 j=l "N = number of subjects in the Safety Analysis Set; percentages are based on N.";
footnote2 j=l "Subjects are summarised by actual treatment received.";
footnote3 j=l "BMI = body mass index; SD = standard deviation.";
footnote4 j=l "Program: &progname..sas   Output: &progname..rtf   Run: &sysdate9 &systime";

proc report data=_t_final nowd split='|' missing
  style(report)=[font_face='Courier New' font_size=9pt]
  style(header)=[font_face='Courier New' font_size=9pt]
  style(column)=[font_face='Courier New' font_size=9pt];
  column ord1 ord2 label col1 col2 col3 col99;
  define ord1  / order noprint;
  define ord2  / order noprint;
  define label / display ' '                              style(column)=[cellwidth=3in asis=on];
  define col1  / display "Placebo|(N=&n1)"               style(column)=[cellwidth=1.4in just=c];
  define col2  / display "ZX-101 10 mg|(N=&n2)"          style(column)=[cellwidth=1.4in just=c];
  define col3  / display "ZX-101 20 mg|(N=&n3)"          style(column)=[cellwidth=1.4in just=c];
  define col99 / display "Total|(N=&n99)"                style(column)=[cellwidth=1.4in just=c];
  compute before ord1;
    line ' ';
  endcomp;
run;

ods rtf close;
ods listing;
title; footnote;

proc datasets lib=work nolist;
  delete _t_: ;
quit;

/*------------------------------------------------------------------------------
  Log check: search the log for
  ERROR | WARNING | uninitialized | MERGE statement has more than one data set
  with repeats | converted | W.D format | not resolved
------------------------------------------------------------------------------*/
