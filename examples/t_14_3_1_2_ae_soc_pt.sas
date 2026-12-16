/*******************************************************************************
* Program      : t_14_3_1_2_ae_soc_pt.sas
* Study        : ZX101-301 (fictional mock study)
* Shell        : T-14.3.1.2  Table 14.3.1.2 Treatment-Emergent Adverse Events by
*                System Organ Class and Preferred Term
* Population   : Safety Analysis Set, by actual treatment
* Inputs       : ADAM.ADSL (big N), ADAM.ADAE (events)
* Output       : t_14_3_1_2_ae_soc_pt.rtf
* Author       : Reference programme (hand-written gold standard for the demo)
*
* Modification history
* Date        Who         Change
* ----------  ----------  ------------------------------------------------------
* 2026-12-16  Reference   Initial version
*******************************************************************************/

options validvarname=upcase msglevel=i nodate nonumber orientation=landscape missing=' ';

%let study    = ZX101-301;
%let shellid  = T-14.3.1.2;
%let progname = t_14_3_1_2_ae_soc_pt;
%let adampath = /studies/zx101-301/data/adam;
%let outpath  = /studies/zx101-301/output/tables;
%let popfl    = saffl;
%let trtvar   = trt01an;

libname adam "&adampath" access=readonly;

/* Big N from ADSL, not ADAE: subjects without AEs stay in the denominator (shell big_n rule) */
proc sql noprint;
  select sum(&trtvar = 1), sum(&trtvar = 2), sum(&trtvar = 3), count(*)
    into :n1 trimmed, :n2 trimmed, :n3 trimmed, :n99 trimmed
  from adam.adsl
  where &popfl = 'Y';
quit;

/* Treatment-emergent events in the Safety Analysis Set, with a Total column (99) */
data _t_ae;
  set adam.adae(where=(&popfl = 'Y' and trtemfl = 'Y'));
  output;
  &trtvar = 99;
  output;
run;

/* Subject counts at three levels; count(distinct usubjid) counts each subject once per row */
proc sql;
  create table _t_any as
    select 1 as ord1, 'ANY' as aebodsys length=200, ' ' as aedecod length=200,
           &trtvar, count(distinct usubjid) as n
    from _t_ae group by &trtvar;
  create table _t_soc as
    select 2 as ord1, aebodsys, ' ' as aedecod length=200, &trtvar, count(distinct usubjid) as n
    from _t_ae group by aebodsys, &trtvar;
  create table _t_pt as
    select 3 as ord1, aebodsys, aedecod, &trtvar, count(distinct usubjid) as n
    from _t_ae group by aebodsys, aedecod, &trtvar;
quit;

data _t_cnt;
  set _t_any _t_soc _t_pt;
run;

/* Dummy frame: every row x every treatment column, so zero cells show 0 */
proc sql;
  create table _t_frame as
  select r.ord1, r.aebodsys, r.aedecod, t.&trtvar
  from (select distinct ord1, aebodsys, aedecod from _t_cnt) as r,
       (select 1 as &trtvar from _t_cnt(obs=1) union select 2 from _t_cnt(obs=1)
        union select 3 from _t_cnt(obs=1) union select 99 from _t_cnt(obs=1)) as t;
quit;

proc sort data=_t_frame; by ord1 aebodsys aedecod &trtvar; run;
proc sort data=_t_cnt;   by ord1 aebodsys aedecod &trtvar; run;

data _t_cells;
  merge _t_frame(in=a) _t_cnt;
  by ord1 aebodsys aedecod &trtvar;
  if a;
  if missing(n) then n = 0;
  if      &trtvar = 1  then den = &n1;
  else if &trtvar = 2  then den = &n2;
  else if &trtvar = 3  then den = &n3;
  else if &trtvar = 99 then den = &n99;
  length value $20;
  if n = 0 then value = '0';
  else value = strip(put(n, 3.)) || ' (' || strip(put(round(100 * n / den, 0.1), 5.1)) || ')';
run;

/* Sort keys from the Total column: descending frequency, then alphabetical (shell sort_order) */
proc sql;
  create table _t_socord as
    select aebodsys, n as socn from _t_cells where ord1 = 2 and &trtvar = 99;
  create table _t_ptord as
    select aebodsys, aedecod, n as ptn from _t_cells where ord1 = 3 and &trtvar = 99;
quit;

proc transpose data=_t_cells out=_t_wide(drop=_name_) prefix=col;
  by ord1 aebodsys aedecod;
  id &trtvar;
  var value;
run;

proc sql;
  create table _t_final as
  select w.*,
         case when w.ord1 = 1 then 0 else -s.socn end as sortsoc,
         case when w.ord1 = 3 then -p.ptn else 0 end as sortpt,
         case when w.ord1 = 1 then 'Subjects with at least one TEAE'
              when w.ord1 = 2 then w.aebodsys
              else '   ' || w.aedecod end as label length=210
  from _t_wide as w
       left join _t_socord as s on w.aebodsys = s.aebodsys
       left join _t_ptord  as p on w.aebodsys = p.aebodsys and w.aedecod = p.aedecod
  order by sortsoc, aebodsys, ord1, sortpt, aedecod;
quit;

/* Numeric block per SOC (in display order) so PROC REPORT can put a blank line after each SOC */
data _t_final;
  set _t_final;
  by sortsoc aebodsys notsorted;
  retain blk 0;
  if first.aebodsys then blk + 1;
  ordrow = _n_;
run;

ods listing close;
ods escapechar = '^';
ods rtf file="&outpath/&progname..rtf" style=journal bodytitle;

title1 j=l "&study" j=r "Page ^{thispage} of ^{lastpage}";
title2 "Table 14.3.1.2 Treatment-Emergent Adverse Events by System Organ Class and Preferred Term";
title3 "Safety Analysis Set";
footnote1 j=l "TEAE = treatment-emergent adverse event (start on or after first dose of study drug).";
footnote2 j=l "MedDRA version 28.1. A subject is counted once per SOC and once per PT.";
footnote3 j=l "N = number of subjects in the Safety Analysis Set; percentages are based on N.";
footnote4 j=l "SOCs and PTs are sorted by descending frequency in the Total column.";
footnote5 j=l "Program: &progname..sas   Output: &progname..rtf   Run: &sysdate9 &systime";

proc report data=_t_final nowd split='|' missing
  style(report)=[font_face='Courier New' font_size=9pt]
  style(header)=[font_face='Courier New' font_size=9pt]
  style(column)=[font_face='Courier New' font_size=9pt];
  column blk ordrow label col1 col2 col3 col99;
  define blk    / order noprint;
  define ordrow    / order noprint;
  define label  / display 'System Organ Class|   Preferred Term' style(column)=[cellwidth=3.6in asis=on];
  define col1   / display "Placebo|(N=&n1)"      style(column)=[cellwidth=1.3in just=c];
  define col2   / display "ZX-101 10 mg|(N=&n2)" style(column)=[cellwidth=1.3in just=c];
  define col3   / display "ZX-101 20 mg|(N=&n3)" style(column)=[cellwidth=1.3in just=c];
  define col99  / display "Total|(N=&n99)"       style(column)=[cellwidth=1.3in just=c];
  compute after blk;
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
