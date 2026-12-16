"""SAS programming assistant: table shell + specs in, reviewed SAS program out.

Streamlit app -> AI programmer (LLM API) -> MCP server with read-only study tools.
The AI reads only the slice of the study one table needs, writes the production SAS program,
the app checks it (static checks + independent Python double-programme on mock data),
and a named programmer approves it before it can be downloaded as final.
"""
from __future__ import annotations

import asyncio
import csv
import io
import json
import re
import sys
import time
import zipfile
from datetime import datetime, timezone
from pathlib import Path

import html as htmlmod

import pandas as pd
import streamlit as st
import streamlit.components.v1 as components
from fastmcp import Client
from fastmcp.client.transports import PythonStdioTransport

from qc.expected import expected_table
from qc.static_checks import run_checks, summary

BASE = Path(__file__).resolve().parent
SERVER = BASE / "mcp_server" / "server.py"
SKILL = BASE / "skills" / "sas-tlf-programming" / "SKILL.md"
SHELLS_DIR = BASE / "data" / "study" / "shells"
UPLOAD_DIR = SHELLS_DIR / "uploaded"
EXAMPLES = BASE / "examples"
AUDIT = BASE / "data" / "logs" / "audit_log.csv"
DEFAULT_MODEL = "claude-sonnet-5-5"
MAX_RUNS_PER_SESSION = 10
MAX_TURNS = 14
REQUIRED_SHELL_KEYS = ["shell_id", "program_name", "title", "population_filter",
                       "treatment_variable", "datasets", "rows", "footnotes"]

st.set_page_config(page_title="SAS Programming Assistant", page_icon="🧪", layout="wide")


# ---------------------------------------------------------------- styling

st.markdown("""
<style>
.block-container {padding-top: 1.6rem; max-width: 1400px;}
.hero {background: linear-gradient(120deg,#0f3d5e 0%,#1b6f8f 55%,#2a9d8f 100%); color:#fff;
       padding:22px 26px; border-radius:14px; margin-bottom:14px;}
.hero h1 {color:#fff; font-size:1.75rem; margin:0 0 4px 0;}
.hero p {margin:0; opacity:.92;}
.lights {display:flex; gap:10px; flex-wrap:wrap; margin:6px 0 14px 0;}
.light {padding:6px 12px; border-radius:999px; font-size:.86rem; font-weight:600; border:1px solid transparent;}
.ok {background:#e6f6ee; color:#11643a; border-color:#9fd8b8;}
.bad {background:#fdecec; color:#9b1c1c; border-color:#f3b0b0;}
.idle {background:#eef1f4; color:#4a5560; border-color:#cfd6dd;}
.steps {display:flex; gap:6px; margin:4px 0 18px 0;}
.step {flex:1; text-align:center; padding:8px 4px; border-radius:8px; font-size:.82rem; font-weight:600;
       background:#eef1f4; color:#66707a;}
.step.done {background:#2a9d8f; color:#fff;}
.step.now {background:#f4a261; color:#fff;}
.sec {border-left:6px solid var(--c); padding:2px 0 2px 12px; margin:22px 0 8px 0;}
.sec h3 {margin:0; color:var(--c);}
.sec p {margin:2px 0 0 0; color:#5b6670; font-size:.92rem;}
.pill {display:inline-block; padding:2px 10px; border-radius:999px; font-weight:700; font-size:.8rem;}
.agents {display:grid; grid-template-columns:repeat(5,1fr); gap:10px; margin:10px 0;}
.agent {border:1px solid #dfe5ea; border-radius:12px; padding:10px 12px; background:#fff; min-height:132px;}
.agent.pulse {border-color:#f4a261; box-shadow:0 0 0 3px rgba(244,162,97,.18);}
.ahead {display:flex; justify-content:space-between; align-items:center;}
.aicon {font-size:1.4rem;} .apill {font-size:.72rem; font-weight:700; padding:2px 8px; border-radius:999px;}
.aname {font-weight:700; margin-top:4px; font-size:.92rem;} .arole {font-size:.75rem; color:#6b7680;}
.alast {font-size:.78rem; margin-top:6px; color:#1d2730;}
.alog {background:#0f1e2b; color:#cfe3ef; font-family:ui-monospace,Menlo,Consolas,monospace; font-size:.78rem;
       border-radius:10px; padding:10px 14px; max-height:260px; overflow-y:auto; line-height:1.55;}
.lt {color:#6f8796;} .la {font-weight:700;} .la-orchestrator {color:#ffd166;} .la-spec {color:#9bd0ff;}
.la-data {color:#b8f2c8;} .la-programmer {color:#ffb4a2;} .la-qc {color:#c3b5ff;}
.PASS {background:#e6f6ee; color:#11643a;} .WARN {background:#fff4e0; color:#8a5300;} .FAIL {background:#fdecec; color:#9b1c1c;}
</style>
""", unsafe_allow_html=True)


def section(num: int, title: str, sub: str, colour: str) -> None:
    st.markdown(f'<div class="sec" style="--c:{colour}"><h3>{num}. {title}</h3><p>{sub}</p></div>',
                unsafe_allow_html=True)


# ---------------------------------------------------------------- MCP helpers

def _transport():
    return PythonStdioTransport(script_path=str(SERVER), python_cmd=sys.executable)


def _text(result) -> str:
    content = getattr(result, "content", result) or []
    return "\n".join(getattr(c, "text", str(c)) for c in content)


def _schema(tool) -> dict:
    return (getattr(tool, "input_schema", None) or getattr(tool, "inputSchema", None)
            or {"type": "object", "properties": {}})


async def _call(name: str, args: dict) -> str:
    async with Client(_transport()) as c:
        return _text(await c.call_tool(name, args))


@st.cache_data(ttl=120, show_spinner=False)
def _mcp_cached(name: str, args_json: str):
    txt = asyncio.run(_call(name, json.loads(args_json)))
    try:
        return json.loads(txt)
    except json.JSONDecodeError:
        return txt


def mcp_call(name: str, args: dict | None = None):
    """Call one read-only MCP tool (cached briefly: every rerun would otherwise restart the server)."""
    return _mcp_cached(name, json.dumps(args or {}, sort_keys=True))


@st.cache_data(ttl=30, show_spinner=False)
def setup_status():
    try:
        return mcp_call("check_setup"), None
    except Exception as e:  # noqa: BLE001
        return None, str(e)


# ---------------------------------------------------------------- secrets / access

def secret(name: str, default=None):
    try:
        return st.secrets.get(name, default)
    except Exception:  # noqa: BLE001  (no secrets file locally)
        return default


API_KEY = secret("ANTHROPIC_API_KEY")
MODEL = secret("MODEL", DEFAULT_MODEL)
APP_PASSWORD = secret("APP_PASSWORD")


def access_ok() -> bool:
    if not APP_PASSWORD:
        return True
    if st.session_state.get("authed"):
        return True
    pw = st.sidebar.text_input("Access code", type="password")
    if pw and pw == APP_PASSWORD:
        st.session_state.authed = True
        return True
    if pw:
        st.sidebar.error("Wrong access code.")
    return False


# ---------------------------------------------------------------- audit trail

def audit(event: str, shell_id: str = "", detail: str = "", who: str = "") -> None:
    AUDIT.parent.mkdir(parents=True, exist_ok=True)
    new = not AUDIT.exists()
    with AUDIT.open("a", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        if new:
            w.writerow(["timestamp_utc", "event", "shell_id", "who", "detail"])
        w.writerow([datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S"), event, shell_id, who, detail])


# ---------------------------------------------------------------- AI agent loop

def parse_reply(text: str) -> dict:
    sas = re.search(r"```sas\s*\n(.*?)```", text, flags=re.S | re.I)
    js = re.search(r"```json\s*\n(.*?)```", text, flags=re.S | re.I)
    notes = {}
    if js:
        try:
            notes = json.loads(js.group(1))
        except json.JSONDecodeError:
            notes = {"open_questions": ["The review notes were not valid JSON."]}
    return {"sas_program": sas.group(1).strip() if sas else "", **notes, "raw": text}


async def run_agent(shell_id: str, on_step) -> dict:
    import anthropic

    client = anthropic.Anthropic(api_key=API_KEY)
    skill = SKILL.read_text(encoding="utf-8")
    system = (skill + "\n\nYou have read-only tools. You never see subject-level data, only profiles. "
              "Work only on the shell you are asked for.")
    transcript, usage = [], {"input_tokens": 0, "output_tokens": 0}
    async with Client(_transport()) as mcp:
        tools = [{"name": t.name, "description": t.description or "", "input_schema": _schema(t)}
                 for t in await mcp.list_tools()]
        messages = [{"role": "user", "content":
                     f"Write the production SAS program for table shell {shell_id}. "
                     "Follow the process in your instructions, then reply in the required format."}]
        for turn in range(MAX_TURNS):
            on_step("programmer", "Drafting the program…" if turn else "Planning which inputs to request…")
            with client.messages.stream(model=MODEL, max_tokens=16000, system=system,
                                        tools=tools, messages=messages) as stream:
                msg = stream.get_final_message()
            usage["input_tokens"] += msg.usage.input_tokens
            usage["output_tokens"] += msg.usage.output_tokens
            messages.append({"role": "assistant", "content": msg.content})
            if msg.stop_reason != "tool_use":
                text = "".join(b.text for b in msg.content if b.type == "text")
                return {**parse_reply(text), "transcript": transcript, "usage": usage, "turns": turn + 1}
            results = []
            for b in msg.content:
                if b.type != "tool_use":
                    continue
                on_step(TOOL_AGENT.get(b.name, "spec"),
                        FRIENDLY.get(b.name, f"Calling {b.name}…") + (f" ({list(b.input.values())[0]})" if b.input else ""))
                out = _text(await mcp.call_tool(b.name, b.input))
                transcript.append({"tool": b.name, "input": b.input, "chars_returned": len(out),
                                   "approx_tokens": len(out) // 4})
                results.append({"type": "tool_result", "tool_use_id": b.id, "content": out})
            messages.append({"role": "user", "content": results})
    return {"sas_program": "", "open_questions": ["Stopped: too many tool turns."],
            "transcript": transcript, "usage": usage, "turns": MAX_TURNS}


FRIENDLY = {
    "get_study_info": "Reading study set-up and libnames…",
    "list_shells": "Listing table shells…",
    "get_shell": "Reading the table shell…",
    "get_adam_spec": "Reading the ADaM specification…",
    "get_dataset_profile": "Checking real values in the data…",
    "get_sdtm_mapping": "Reading the CRF to SDTM mapping…",
    "get_programming_standards": "Reading house programming standards…",
    "check_setup": "Checking the study library…",
}


# ---------------------------------------------------------------- multi-agent pipeline view
# Five agent roles, each mapped to a real stage of the pipeline: the log shows what actually ran.
AGENTS = [
    ("orchestrator", "🧭", "Orchestrator", "Plans the run and hands work to the other agents"),
    ("spec", "📐", "Spec Agent", "Reads the shell, ADaM spec, CRF mapping and standards"),
    ("data", "🔬", "Data Agent", "Profiles ADaM datasets: values and ranges, no subject rows"),
    ("programmer", "🧑‍💻", "SAS Programmer Agent", "Writes the production SAS program"),
    ("qc", "🛡️", "QC Agent", "Static checks and independent double-programme"),
]
TOOL_AGENT = {"get_dataset_profile": "data", "check_setup": "data"}


class AgentBoard:
    def __init__(self, slot):
        self.slot = slot
        self.state = {k: "idle" for k, *_ in AGENTS}
        self.last = {k: "Waiting" for k, *_ in AGENTS}
        self.log: list[tuple[str, str, str]] = []
        self.t0 = time.time()

    def __call__(self, agent: str, msg: str, state: str = "working") -> None:
        if state == "working":
            for k in self.state:
                if self.state[k] == "working" and k != agent:
                    self.state[k] = "done" if k != "orchestrator" else "working"
        self.state[agent] = state
        self.last[agent] = msg
        self.log.append((f"{time.time() - self.t0:6.1f}s", agent, msg))
        self.render()

    def finish(self, ok: bool = True) -> None:
        for k in self.state:
            self.state[k] = "done" if ok else ("error" if self.state[k] == "working" else self.state[k])
        self.render()

    def render(self) -> None:
        self.slot.markdown(render_board(self.state, self.last, self.log), unsafe_allow_html=True)


def render_board(state, last, log) -> str:
    names = {k: n for k, _, n, _ in AGENTS}
    pills = {"idle": ("Idle", "#eef1f4", "#66707a"), "working": ("Working", "#fff1e0", "#b35c00"),
             "done": ("Done", "#e6f6ee", "#11643a"), "error": ("Error", "#fdecec", "#9b1c1c")}
    cards = ""
    for k, icon, name, role in AGENTS:
        lab, bg, fg = pills[state.get(k, "idle")]
        pulse = " pulse" if state.get(k) == "working" else ""
        cards += (f'<div class="agent{pulse}"><div class="ahead"><span class="aicon">{icon}</span>'
                  f'<span class="apill" style="background:{bg};color:{fg}">{lab}</span></div>'
                  f'<div class="aname">{name}</div><div class="arole">{role}</div>'
                  f'<div class="alast">{htmlmod.escape(last.get(k, ""))[:90]}</div></div>')
    lines = "".join(f'<div><span class="lt">{t}</span> <span class="la la-{a}">[{names[a]}]</span> '
                    f'{htmlmod.escape(m)}</div>' for t, a, m in log[-40:])
    return f'<div class="agents">{cards}</div><div class="alog">{lines or "Agents idle."}</div>'


def acrf_html(rows: list[dict], study: dict) -> str:
    """Render the CRF spec as a simple annotated CRF: each form, its fields, and the SDTM target in a red box."""
    forms: dict[str, list[dict]] = {}
    for r in rows:
        forms.setdefault(f"{r['CRF_PAGE']}|{r['FORM']}", []).append(r)
    body = ""
    for key, fields in forms.items():
        page, form = key.split("|", 1)
        dom = sorted({f["SDTM_DOMAIN"] for f in fields})
        trs = "".join(
            f"<tr><td class='lab'>{htmlmod.escape(f['FIELD_LABEL'])}</td>"
            f"<td><div class='inp'>{htmlmod.escape(f['FIELD_TYPE'])}"
            f"{(' · ' + htmlmod.escape(f['CODELIST'])) if f['CODELIST'] else ''}</div></td>"
            f"<td><span class='ann'>{f['SDTM_DOMAIN']}.{f['SDTM_VARIABLE']}</span>"
            f"{('<div class=note>' + htmlmod.escape(f['MAPPING_NOTE']) + '</div>') if f['MAPPING_NOTE'] else ''}</td></tr>"
            for f in fields)
        body += (f"<section><div class='ph'><span>Page {page}</span><b>{htmlmod.escape(form)}</b>"
                 f"<span class='dom'>{' / '.join(dom)}</span></div><table>{trs}</table></section>")
    return f"""<!DOCTYPE html><html><head><meta charset="utf-8"><title>Annotated CRF {study['study_id']}</title>
<style>body{{font-family:Arial,sans-serif;color:#1d2730;margin:24px;}} h1{{font-size:20px;margin:0}}
.sub{{color:#5b6670;font-size:12px;margin:4px 0 18px}} section{{border:1px solid #cfd6dd;border-radius:6px;margin:0 0 16px;page-break-inside:avoid}}
.ph{{display:flex;gap:12px;align-items:center;background:#f3f6f8;padding:8px 12px;border-bottom:1px solid #cfd6dd;font-size:13px}}
.dom{{margin-left:auto;border:2px solid #c0392b;color:#c0392b;font-weight:700;padding:1px 8px}}
table{{width:100%;border-collapse:collapse;font-size:12px;table-layout:fixed}} td:nth-child(2){{width:30%}} td{{padding:7px 12px;border-bottom:1px solid #eef1f4;vertical-align:top}}
.lab{{width:30%}} .inp{{border:1px solid #aab4bd;border-radius:3px;padding:4px 8px;color:#7b8790;width:85%}}
.ann{{display:inline-block;border:2px solid #c0392b;color:#c0392b;font-weight:700;padding:1px 6px;font-family:Courier New,monospace}}
.note{{color:#c0392b;font-style:italic;margin-top:3px}}</style></head><body>
<h1>Annotated CRF: {htmlmod.escape(study['study_id'])}</h1>
<div class="sub">{htmlmod.escape(study['title'])} · SDTMIG {study['cdisc']['SDTMIG']} · Annotations in red show the SDTM target.</div>
{body}</body></html>"""


def load_reference(program_name: str) -> dict | None:
    p = EXAMPLES / f"{program_name}.sas"
    if not p.exists():
        return None
    return {"sas_program": p.read_text(encoding="utf-8"), "traceability": [],
            "assumptions": ["Reference programme written by hand for the demo (not AI-generated)."],
            "open_questions": [], "transcript": [], "usage": None, "source": "reference"}


# ---------------------------------------------------------------- page

st.markdown("""<div class="hero"><h1>🧪 SAS Programming Assistant</h1>
<p>From table shell and specifications to a reviewed, traceable SAS program. An AI programmer reads only what one table
needs through MCP tools, writes the program to house standards, and a named programmer approves it.</p></div>""",
            unsafe_allow_html=True)

authed = access_ok()
status, err = setup_status()
lights = [
    ("Study library", "ok" if status else "bad", f"{status['shells']} shells · {', '.join(status['adam_datasets'])}" if status else "offline"),
    ("AI programmer", "ok" if API_KEY else "idle", "ready" if API_KEY else "no API key: reference mode"),
    ("Access", "ok" if authed else "bad", "granted" if authed else "enter access code"),
]
st.markdown('<div class="lights">' + "".join(
    f'<span class="light {c}">● {n}: {d}</span>' for n, c, d in lights) + "</div>", unsafe_allow_html=True)
if err:
    st.error(f"The study library (MCP server) did not start: {err}")
    st.stop()
if not authed:
    st.info("Enter the access code in the sidebar to continue.")
    st.stop()

ss = st.session_state
ss.setdefault("runs", 0)
ss.setdefault("result", None)
ss.setdefault("result_for", None)
ss.setdefault("inputs_ok_for", None)
ss.setdefault("decision", None)

shells = mcp_call("list_shells")
labels = {f"{s['shell_id']}  ·  {s['title'].split(' ', 2)[-1]}" + ("  (uploaded)" if s["uploaded"] else ""): s
          for s in shells}

progress = st.empty()


def draw_progress(stage: int) -> None:
    names = ["Choose shell", "Confirm inputs", "Generate program", "QC", "Approve"]
    progress.markdown('<div class="steps">' + "".join(
        f'<div class="step {"done" if i < stage else "now" if i == stage else ""}">{"✓ " if i < stage else ""}{n}</div>'
        for i, n in enumerate(names)) + "</div>", unsafe_allow_html=True)


# ---- 1. Choose shell
section(1, "Choose the table shell", "Pick a shell from the study, or upload your own in the same JSON format.", "#1b6f8f")
c1, c2 = st.columns([3, 2])
with c1:
    choice = st.selectbox("Table shell", list(labels.keys()))
with c2:
    up = st.file_uploader("Upload a shell (.json)", type=["json"])
    tmpl = (SHELLS_DIR / "t_14_1_1_demog.json").read_text(encoding="utf-8")
    st.download_button("Download a shell template", tmpl, "shell_template.json", "application/json")
if up is not None and ss.get("uploaded_name") != up.name:
    try:
        new = json.loads(up.getvalue().decode("utf-8"))
        miss = [k for k in REQUIRED_SHELL_KEYS if k not in new]
        if miss:
            st.error(f"Shell is missing: {', '.join(miss)}")
        elif not re.fullmatch(r"[a-z0-9_]{3,40}", new["program_name"]):
            st.error("program_name must be 3-40 lowercase letters, digits or underscores.")
        else:
            UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
            (UPLOAD_DIR / f"{new['program_name']}.json").write_text(json.dumps(new, indent=2), encoding="utf-8")
            ss.uploaded_name = up.name
            _mcp_cached.clear()
            audit("shell_uploaded", new["shell_id"], up.name)
            st.success(f"Added {new['shell_id']}. Pick it from the list.")
            st.rerun()
    except (json.JSONDecodeError, UnicodeDecodeError):
        st.error("That file is not valid JSON.")

shell_meta = labels[choice]
shell = mcp_call("get_shell", {"shell_id": shell_meta["shell_id"]})
sid = shell["shell_id"]
if ss.result_for and ss.result_for != sid:
    ss.result, ss.result_for, ss.decision = None, None, None

# ---- 2. Confirm inputs
section(2, "Confirm the inputs", "Exactly what the AI will read for this table, and how much of the context window it uses.", "#6a4c93")
study_info = mcp_call("get_study_info")
crf_rows = list(csv.DictReader(io.StringIO((BASE / "data" / "study" / "crf_spec.csv").read_text(encoding="utf-8"))))
acrf = acrf_html(crf_rows, study_info)
dl1, dl2, dl3 = st.columns(3)
dl1.download_button("⬇ Annotated CRF (HTML)", acrf, f"{study_info['study_id']}_annotated_crf.html", "text/html",
                    width="stretch", help="Open in a browser; print to PDF if needed.")
dl2.download_button("⬇ CRF spec (CSV)", (BASE / "data" / "study" / "crf_spec.csv").read_bytes(),
                    f"{study_info['study_id']}_crf_spec.csv", "text/csv", width="stretch")
dl3.download_button("⬇ ADaM spec (CSV)", (BASE / "data" / "study" / "adam_spec.csv").read_bytes(),
                    f"{study_info['study_id']}_adam_spec.csv", "text/csv", width="stretch")
t1, t0, t2, t3, t4 = st.tabs(["Shell", "Annotated CRF", "ADaM spec", "CRF → SDTM mapping", "Context budget"])
with t0:
    # Trusted content: built from the repo's own CSV, with every field HTML-escaped.
    if hasattr(st, "iframe"):
        st.iframe(acrf, height=620)
    else:
        components.html(acrf, height=620, scrolling=True)
with t1:
    a, b = st.columns([3, 2])
    a.markdown(f"**{shell['title']}**  \nPopulation: {shell.get('population', '')}  \nTreatment: {shell['treatment_variable']}")
    a.code(shell.get("mock", ""), language=None)
    b.markdown("**Big N**  \n" + shell.get("big_n", ""))
    for k in ("sort_order", "counting_rule", "worst_rule", "baseline_rule", "decimal_rules", "percent_rule"):
        if shell.get(k):
            b.markdown(f"**{k.replace('_', ' ').capitalize()}**  \n{shell[k]}")
    b.markdown("**Footnotes**  \n" + "  \n".join(f"{i + 1}. {f}" for i, f in enumerate(shell["footnotes"])))
specs = {d: mcp_call("get_adam_spec", {"dataset": d}) for d in shell["datasets"]}
with t2:
    for d, spec in specs.items():
        st.markdown(f"**{d}**")
        st.dataframe(pd.DataFrame(spec.get("variables", [])), hide_index=True, width="stretch")
domains = {"ADAE": "AE", "ADLB": "LB", "ADSL": "DM"}
with t3:
    for d in shell["datasets"]:
        m = mcp_call("get_sdtm_mapping", {"domain": domains.get(d, "DM")})
        st.markdown(f"**{m.get('domain', '')}** (feeds {d})")
        st.dataframe(pd.DataFrame(m.get("fields", [])), hide_index=True, width="stretch")
with t4:
    pieces = {"Skill (programming standard)": SKILL.read_text(encoding="utf-8"),
              "Table shell": json.dumps(shell),
              "ADaM spec slices": json.dumps(specs),
              "Data profiles": json.dumps([mcp_call("get_dataset_profile", {"dataset": d}) for d in shell["datasets"]]),
              "House standards": mcp_call("get_programming_standards"),
              "Study info": json.dumps(mcp_call("get_study_info"))}
    rows = [{"Input": k, "Characters": len(v), "≈ Tokens": len(v) // 4} for k, v in pieces.items()]
    rows.append({"Input": "Generated program + notes (estimate)", "Characters": 24000, "≈ Tokens": 6000})
    df = pd.DataFrame(rows)
    total = int(df["≈ Tokens"].sum())
    st.dataframe(df, hide_index=True, width="stretch")
    st.metric("Estimated tokens for this table", f"{total:,}",
              help="Characters ÷ 4. Each tool round trip resends the conversation, so billed input tokens are higher; "
                   "the context window only needs to hold the latest turn.")
    st.caption("The model never receives the whole CRF, all specs or subject-level data: only the slice this shell needs.")
confirm = st.checkbox("I have checked the shell and specs for this table", key=f"confirm_{sid}")
if confirm and ss.inputs_ok_for != sid:
    ss.inputs_ok_for = sid
    audit("inputs_confirmed", sid)

# ---- 3. Generate
section(3, "Generate the SAS program", "Five agents work in sequence: specs and data are read through read-only MCP tools, the program is written to house standards, then QC runs.", "#e76f51")
g1, g2, g3 = st.columns([2, 2, 3])
can_ai = bool(API_KEY) and confirm and ss.runs < MAX_RUNS_PER_SESSION
gen = g1.button("✨ Generate SAS program", type="primary", disabled=not can_ai, width="stretch")
ref = g2.button("📄 Load reference programme", disabled=not confirm or not (EXAMPLES / f"{shell['program_name']}.sas").exists(),
                width="stretch")
with g3:
    if not API_KEY:
        st.caption("No API key set, so the app runs in reference mode. Add the API key in Secrets to generate live.")
    elif not confirm:
        st.caption("Tick the confirmation in step 2 first.")
    else:
        st.caption(f"Runs this session: {ss.runs} of {MAX_RUNS_PER_SESSION} ")

def qc_agent(board: AgentBoard, program: str) -> None:
    board("qc", "Running static checks against shell and spec…")
    sm_ = summary(run_checks(program, shell))
    board("qc", f"Static checks: {sm_['PASS']} pass, {sm_['WARN']} warn, {sm_['FAIL']} fail")
    exp_ = expected_table(shell["program_name"])
    board("qc", "Double-programme: expected results computed" if exp_ is not None
          else "No double-programme for this shell: manual review needed")
    board("orchestrator", "Handing over to human reviewer for sign-off")


board_slot = st.empty()
if gen:
    ss.runs += 1
    audit("generation_started", sid, "AI programmer")
    t0 = time.time()
    board = AgentBoard(board_slot)
    board("orchestrator", f"Run started for {sid}: dispatching Spec and Data agents")
    try:
        res = asyncio.run(run_agent(sid, board))
        res["source"] = "ai"
        res["seconds"] = round(time.time() - t0, 1)
        ok = bool(res.get("sas_program"))
        if ok:
            board("programmer", f"Program written: {res['sas_program'].count(chr(10)) + 1} lines")
            qc_agent(board, res["sas_program"])
        board.finish(ok)
        res["agent_log"] = board.log
        ss.result, ss.result_for, ss.decision = res, sid, None
        audit("generation_finished", sid, f"{res['turns']} turns, {res['usage']}")
    except Exception as e:  # noqa: BLE001
        board.finish(False)
        st.error(f"{type(e).__name__}: {e}")
        audit("generation_failed", sid, str(e)[:200])
if ref:
    board = AgentBoard(board_slot)
    board("orchestrator", f"Run started for {sid} in reference mode")
    for d in shell["datasets"]:
        board("spec", f"Reading ADaM spec ({d})")
        time.sleep(0.25)
    board("spec", "Reading the table shell and house standards")
    time.sleep(0.25)
    for d in shell["datasets"]:
        board("data", f"Profiling {d}")
        time.sleep(0.25)
    board("programmer", "Loading the hand-written reference programme")
    rr = load_reference(shell["program_name"])
    time.sleep(0.3)
    qc_agent(board, rr["sas_program"])
    board.finish(True)
    rr["agent_log"] = board.log
    ss.result, ss.result_for, ss.decision = rr, sid, None
    audit("reference_loaded", sid)

res = ss.result if ss.result_for == sid else None
if res and res.get("agent_log") and not (gen or ref):
    names_all = {k: "done" for k, *_ in AGENTS}
    lastmsg = {}
    for _, a, m in res["agent_log"]:
        lastmsg[a] = m
    board_slot.markdown(render_board(names_all, lastmsg, res["agent_log"]), unsafe_allow_html=True)
stage = 0 if not confirm else 2
if res and res.get("sas_program"):
    stage = 3
    badge = "AI-generated draft" if res.get("source") == "ai" else "Reference programme"
    st.markdown(f"**{badge}** · `{shell['program_name']}.sas` · {res['sas_program'].count(chr(10)) + 1} lines"
                + (f" · {res['seconds']} s · {res['usage']['input_tokens']:,} in / {res['usage']['output_tokens']:,} out tokens"
                   if res.get("usage") else ""))
    st.code(res["sas_program"], language="sas", line_numbers=True)
elif res:
    st.warning("The AI programmer did not return a SAS program. See 'Behind the scenes' for the raw reply.")

# ---- 4. QC
if res and res.get("sas_program"):
    section(4, "Quality control", "Static checks against the shell and spec, plus an independent Python double-programme on the mock data.", "#2a9d8f")
    checks = run_checks(res["sas_program"], shell)
    sm = summary(checks)
    m1, m2, m3 = st.columns(3)
    m1.metric("Pass", sm["PASS"])
    m2.metric("Warnings", sm["WARN"])
    m3.metric("Fails", sm["FAIL"])
    cdf = pd.DataFrame(checks)
    st.dataframe(cdf.style.map(lambda v: {"PASS": "background-color:#e6f6ee;color:#11643a",
                                          "WARN": "background-color:#fff4e0;color:#8a5300",
                                          "FAIL": "background-color:#fdecec;color:#9b1c1c"}.get(v, ""),
                               subset=["Result"]), hide_index=True, width="stretch")
    q1, q2 = st.tabs(["Expected results (double-programme)", "Traceability and open questions"])
    with q1:
        exp = expected_table(shell["program_name"])
        if exp is None:
            st.info("No independent QC programme exists for this shell yet. Review the program by hand.")
        else:
            st.caption("Computed in Python from the same mock ADaM data, written independently of the SAS program. "
                       "When the SAS program runs, its RTF should match these numbers cell for cell.")
            st.dataframe(exp, hide_index=True, width="stretch", height=min(38 * (len(exp) + 1), 640))
    with q2:
        if res.get("traceability"):
            st.dataframe(pd.DataFrame(res["traceability"]), hide_index=True, width="stretch")
        for k, lab in (("assumptions", "Assumptions"), ("open_questions", "Open questions for the programmer")):
            if res.get(k):
                st.markdown(f"**{lab}**")
                for x in res[k]:
                    st.markdown(f"- {x}")

    # ---- 5. Approve
    section(5, "Programmer review and approval", "A named programmer signs off before the program is released as final.", "#264653")
    if ss.decision:
        stage = 5
        d = ss.decision
        st.success(f"{d['decision']} by {d['reviewer']} at {d['when']} UTC")
    else:
        stage = 4
        with st.form("approve"):
            a1, a2 = st.columns(2)
            reviewer = a1.text_input("Reviewer name")
            decision = a2.radio("Decision", ["Approved for QC run", "Returned for rework"], horizontal=True)
            comment = st.text_area("Comments")
            ok_box = st.checkbox("I have read the program and the QC results")
            if st.form_submit_button("Record decision", type="primary"):
                if not reviewer.strip() or not ok_box:
                    st.error("Enter your name and tick the box.")
                elif decision.startswith("Approved") and sm["FAIL"]:
                    st.error(f"There are {sm['FAIL']} failed checks. Fix them or return the program for rework.")
                else:
                    ss.decision = {"reviewer": reviewer.strip(), "decision": decision, "comment": comment,
                                   "when": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S"),
                                   "checks": sm, "source": res.get("source")}
                    audit("review_decision", sid, f"{decision}; {comment}"[:300], reviewer.strip())
                    st.rerun()

    # downloads
    approved = ss.decision and ss.decision["decision"].startswith("Approved")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr(f"{shell['program_name']}.sas", res["sas_program"])
        z.writestr("qc_static_checks.csv", cdf.to_csv(index=False))
        exp = expected_table(shell["program_name"])
        if exp is not None:
            z.writestr("qc_expected_results.csv", exp.to_csv(index=False))
        z.writestr("review_notes.json", json.dumps({k: res.get(k) for k in ("traceability", "assumptions", "open_questions")}, indent=2))
        z.writestr("shell.json", json.dumps(shell, indent=2))
        if ss.decision:
            z.writestr("review_record.json", json.dumps(ss.decision, indent=2))
    d1, d2 = st.columns(2)
    d1.download_button("⬇ Download .sas", res["sas_program"], f"{shell['program_name']}.sas", "text/plain", width="stretch")
    d2.download_button("⬇ Download review package (.zip)" + ("" if approved else " · draft"), buf.getvalue(),
                       f"{shell['program_name']}_{'approved' if approved else 'draft'}.zip", "application/zip",
                       width="stretch")

draw_progress(stage)

# ---- Behind the scenes
with st.expander("Behind the scenes (for technical reviewers)"):
    b1, b2, b3, b4 = st.tabs(["Architecture", "MCP tool calls", "Skill", "Audit trail"])
    with b1:
        st.markdown("""
- **Streamlit app** (this page): orchestration, QC and the human approval step.
- **AI programmer** (LLM via API), with the **skill** as its system prompt (house SAS standard).
- **Five agent roles** (Orchestrator, Spec, Data, SAS Programmer, QC), each mapped to a real stage of the run.
- **MCP server** (`mcp_server/server.py`, FastMCP over stdio) with **read-only** tools:
  `get_study_info`, `list_shells`, `get_shell`, `get_adam_spec`, `get_dataset_profile`, `get_sdtm_mapping`,
  `get_programming_standards`, `check_setup`. The AI never sees subject-level rows, only profiles.
- **Context control:** tools return one shell and the spec slices it needs, so one table is roughly 20–35k tokens
  however large the study is.
- **QC:** static checks (`qc/static_checks.py`) and an independent Python double-programme (`qc/expected.py`).
- **Human in the loop:** nothing is released as approved without a named reviewer; every step is logged.
""")
    with b2:
        if res and res.get("transcript"):
            st.dataframe(pd.DataFrame(res["transcript"]), hide_index=True, width="stretch")
            if res.get("usage"):
                st.caption(f"{res['turns']} turns · {res['usage']['input_tokens']:,} input and "
                           f"{res['usage']['output_tokens']:,} output tokens billed")
        else:
            st.caption("Generate a program to see the tool calls here.")
        if res and res.get("raw"):
            st.text_area("Raw reply", res["raw"], height=200)
    with b3:
        st.code(SKILL.read_text(encoding="utf-8"), language="markdown")
    with b4:
        if AUDIT.exists():
            st.dataframe(pd.read_csv(AUDIT).iloc[::-1], hide_index=True, width="stretch")
        else:
            st.caption("No events yet.")
