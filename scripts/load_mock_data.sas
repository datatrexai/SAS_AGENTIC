/*******************************************************************************
* Program : load_mock_data.sas
* Purpose : Load the mock ADaM CSVs (data/adam/*.csv) into SAS datasets so the
*           generated table programs can run, e.g. in SAS OnDemand for Academics.
* Usage   : Upload data/adam/*.csv to &csvpath, set &adampath, run this program,
*           then run any table program with the same &adampath.
*******************************************************************************/

%let csvpath  = /home/&sysuserid/zx101-301/csv;
%let adampath = /home/&sysuserid/zx101-301/adam;

options dlcreatedir;
libname adam "&adampath";

%macro load(ds, datevars=);
  proc import datafile="&csvpath/&ds..csv" out=work._&ds dbms=csv replace;
    guessingrows=max;
  run;

  /* PROC IMPORT reads ISO 8601 dates (YYYY-MM-DD) as numeric SAS dates; apply DATE9. as in the ADaM spec */
  data adam.&ds;
    set work._&ds;
    %if %length(&datevars) %then %do;
      format &datevars date9.;
    %end;
  run;
%mend load;

%load(adsl, datevars=RANDDT TRTSDT TRTEDT)
%load(adae, datevars=ASTDT)
%load(adlb, datevars=)

proc contents data=adam._all_ nods; run;
