/*******************************************************************************
* Program      : t_14_3_4_1_lab_shift.sas
* Study        : ZX101-301 (fictional mock study)
* Shell        : T-14.3.4.1  Table 14.3.4.1 Shift from Baseline to Worst
*                Post-Baseline Value in Liver Parameters
* Population   : Safety Analysis Set, by actual treatment
* Inputs       : ADAM.ADSL (big N), ADAM.ADLB
* Output       : t_14_3_4_1_lab_shift.rtf
* Author       : Reference programme (hand-written gold standard for the demo)
*
* Modification history
* Date        Who         Change
* ----------  ----------  ------------------------------------------------------
* 2026-12-16  Reference   Initial version
*******************************************************************************/

options validvarname=upcase msglevel=i nodate nonumber orientation=landscape missing=' ';

%let study    = ZX101-301;
%let shellid  = T-14.3.4.1;
%let progname = t_14_3_4_1_lab_shift;
%let adampath = /studies/zx101-301/data/adam;
%let outpath  = /studies/zx101-301/output/tables;
%let popfl    = saffl;
%let trtvar   = trt01an;
%let params   = 'ALT','AST','BILI';

libname adam "&adampath" access=readonly;

/* Column big N from ADSL (shown in the spanning header) */
proc sql noprint;
  select sum(&trtvar = 1), sum(&trtvar = 2), sum(&trtvar = 3)
    into :n1 trimmed, :n2 trimmed, :n3 trimmed
  from adam.adsl
  where &popfl = 'Y';
quit;

/* Analysis records: safety population, analysis flag, liver parameters */
data _t_lb;
  set adam.adlb(where=(&popfl = 'Y' and anl01fl = 'Y' and paramcd in (&params)));
run;

/* Baseline category: BNRIND from the ABLFL = 'Y' record (shell baseline_rule) */
proc sort data=_t_lb(where=(ablfl = 'Y' and not missing(bnrind)))
          out=_t_base(keep=usubjid paramcd bnrind) nodupkey;
  by usubjid paramcd;
run;

/* Worst post-baseline: HIGH > LOW > NORMAL among AVISITN > 0 (shell worst_rule) */
data _t_post;
  set _t_lb(where=(avisitn > 0 and not missing(anrind)));
  select (anrind);
    when ('HIGH')   wrank = 3;
    when ('LOW')    wrank = 2;
    when ('NORMAL') wrank = 1;
    otherwise put "WARN" "ING: unexpected ANRIND " usubjid= paramcd= anrind=;
  end;
run;

proc sort data=_t_post; by usubjid paramcd descending wrank; run;

data _t_worst;
  set _t_post;
  by usubjid paramcd;
  if first.paramcd;
  keep usubjid paramcd param paramn &trtvar anrind;
run;

/* Keep subjects with both a baseline and a post-baseline value */
data _t_shift;
  merge _t_worst(in=a) _t_base(in=b);
  by usubjid paramcd;
  if a and b;
run;

/* Denominator n per parameter x treatment */
proc sql;
  create table _t_den as
  select paramn, param, &trtvar, count(distinct usubjid) as den
  from _t_shift group by paramn, param, &trtvar;

  create table _t_cnt as
  select paramn, &trtvar, bnrind, anrind, count(distinct usubjid) as n
  from _t_shift group by paramn, &trtvar, bnrind, anrind;
quit;

/* Dummy frame: every parameter x treatment x 3 baseline x 3 worst categories */
data _t_frame;
  set _t_den;
  length bnrind anrind $6;
  do b = 1 to 3;
    bnrind = scan('LOW NORMAL HIGH', b);
    do w = 1 to 3;
      anrind = scan('LOW NORMAL HIGH', w);
      output;
    end;
  end;
run;

proc sort data=_t_frame; by paramn &trtvar bnrind anrind; run;
proc sort data=_t_cnt;   by paramn &trtvar bnrind anrind; run;

data _t_cells;
  merge _t_frame(in=a) _t_cnt;
  by paramn &trtvar bnrind anrind;
  if a;
  if missing(n) then n = 0;
  length value $15 colname $8;
  if n = 0 then value = '0';
  else value = strip(put(n, 3.)) || ' (' || strip(put(round(100 * n / den, 0.1), 5.1)) || ')';
  colname = cats('c', &trtvar, '_', substr(anrind, 1, 1));   /* e.g. c1_L c1_N c1_H */
  ord2 = b;
run;

proc sort data=_t_cells; by paramn param ord2 bnrind; run;

proc transpose data=_t_cells out=_t_wide(drop=_name_);
  by paramn param ord2 bnrind;
  id colname;
  var value;
run;

/* n row per parameter (subjects with baseline and post-baseline) */
proc transpose data=_t_den out=_t_nrow(drop=_name_) prefix=c;
  by paramn param;
  id &trtvar;
  var den;
run;

data _t_final;
  length label $60;
  set _t_nrow(in=inn) _t_wide;
  by paramn;
  if inn then do;
    ord2 = 0;
    label = '   n';
    c1_L = strip(put(c1, 3.)); c2_L = strip(put(c2, 3.)); c3_L = strip(put(c3, 3.));
  end;
  else label = '   ' || propcase(bnrind);
  drop c1 c2 c3;
run;

proc sort data=_t_final; by paramn ord2; run;

ods listing close;
ods escapechar = '^';
ods rtf file="&outpath/&progname..rtf" style=journal bodytitle;

title1 j=l "&study" j=r "Page ^{thispage} of ^{lastpage}";
title2 "Table 14.3.4.1 Shift from Baseline to Worst Post-Baseline Value in Liver Parameters";
title3 "Safety Analysis Set";
footnote1 j=l "Categories are based on the central laboratory normal range: LOW < lower limit, HIGH > upper limit.";
footnote2 j=l "Worst post-baseline: HIGH takes precedence over LOW, LOW over NORMAL.";
footnote3 j=l "n = subjects with a baseline and at least one post-baseline value; percentages are based on n.";
footnote4 j=l "Program: &progname..sas   Output: &progname..rtf   Run: &sysdate9 &systime";

proc report data=_t_final nowd split='|' missing
  style(report)=[font_face='Courier New' font_size=8pt]
  style(header)=[font_face='Courier New' font_size=8pt]
  style(column)=[font_face='Courier New' font_size=8pt];
  column paramn param ord2 label
         ("Placebo (N=&n1)|Worst post-baseline"      c1_L c1_N c1_H)
         ("ZX-101 10 mg (N=&n2)|Worst post-baseline" c2_L c2_N c2_H)
         ("ZX-101 20 mg (N=&n3)|Worst post-baseline" c3_L c3_N c3_H);
  define paramn / order noprint;
  define param  / order noprint;
  define ord2   / order noprint;
  define label  / display 'Parameter|   Baseline' style(column)=[cellwidth=2.2in asis=on];
  define c1_L / display 'Low'    style(column)=[cellwidth=0.8in just=c];
  define c1_N / display 'Normal' style(column)=[cellwidth=0.8in just=c];
  define c1_H / display 'High'   style(column)=[cellwidth=0.8in just=c];
  define c2_L / display 'Low'    style(column)=[cellwidth=0.8in just=c];
  define c2_N / display 'Normal' style(column)=[cellwidth=0.8in just=c];
  define c2_H / display 'High'   style(column)=[cellwidth=0.8in just=c];
  define c3_L / display 'Low'    style(column)=[cellwidth=0.8in just=c];
  define c3_N / display 'Normal' style(column)=[cellwidth=0.8in just=c];
  define c3_H / display 'High'   style(column)=[cellwidth=0.8in just=c];
  compute before param;
    line @1 param $60.;
  endcomp;
  compute after param;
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
  with repeats | converted | not resolved
------------------------------------------------------------------------------*/
