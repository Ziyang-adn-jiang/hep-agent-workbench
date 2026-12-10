# LoopAgent Installation and End-to-End Reproduction Guide

This manual documents how to install `LoopAgent` (`hep-agent-workflow`) from a clean source archive, support both online and air-gapped HPC Python environments, bind an isolated runtime workspace to read-only external high-energy physics (HEP) solvers, audit Linux Landlock / `seccomp` confinement and offline Wolfram initialization, run fast end-to-end verification checks, and reproduce the two-loop mixed QCD–electroweak benchmark calculations ($e^-e^+\to b\bar{b}$ and $e^-e^+\to ZH$) from declarative `ProcessCalculationSpec` v2 JSON cards.

Every command in this guide has been verified end-to-end in a clean-room Linux sandbox starting from a bare `git archive` tree without reusing pre-existing virtual environments, caches, or Wolfram userbases.

---

## 1. Architectural & Reproducibility Safeguards

`LoopAgent` enforces four strict runtime invariants in code (`src/hep_agent/`):

1. **Read-only source vs. confined writable workspace**: The repository (`src/`, `fixtures/`, `scripts/`, `tests/`) and system-installed HEP packages remain strictly read-only. All mutable state—SQLite workflow checkpoints, detached job locks, intermediate amplitudes, reduction tables, caches, and isolated Wolfram userbases—lives exclusively inside `$HEP_AGENT_ROOT` (`HEP_WRITE_ROOT`). Neither `$HOME` nor `$CODEX_HOME` is modified.
2. **Kernel-level write confinement & offline execution**: On Linux hosts, `JobRunner` and `hep_agent.confinement` confine every scientific child process group via Linux **Landlock** (`ABI >= 3`, denying all filesystem writes, renames, and truncations outside `$HEP_AGENT_ROOT`) plus **`libseccomp`** (denying path-level `chmod`, `chown`, xattr, mount, and `ptrace` mutations with `EPERM`), pin logical CPU affinity via `sched_setaffinity`, and invoke `WolframKernel -nopaclet -noprompt` against an isolated `WOLFRAM_USERBASE` whose `Kernel/init.m` enforces `$AllowInternet = False`.
3. **Immutable physics specifications & mandatory human review gates**: Physics conventions (reaction, rational kinematics, quantum gauge parameter $\xi_Q$, Complex-Mass Scheme poles $\mu_V^2$, PRTS tadpole renormalization, Kreimer $\gamma_5$ spinor ordering, renormalization scale $\mu_R$, $+i0$ prescription, $\varepsilon$-expansion depth, and precision goals) are SHA-256 locked prior to execution. Process exit code `0` never establishes physical validity. Every research run pauses at three mandatory human checkpoints—**Gate 1** (`AWAITING_PLAN_REVIEW`), **Gate 2** (`AWAITING_TASK_REVIEW`), and **Gate 3** (`AWAITING_SCIENTIFIC_REVIEW`)—and rejects synthetic `test_harness` approvals when `execution_mode="research"`.
4. **Zero credential persistence**: Optional LLM credentials are read exclusively from process environment variables; `JobRunner` rejects any job environment containing secret-bearing variable names (`KEY`, `TOKEN`, `PASSWORD`, `SECRET`), and log redaction scrubs tokens before writing diagnostics. Deterministic runs from an explicit `ProcessCalculationSpec` JSON card require **no LLM API key and no network connectivity**.

---

## 2. System Requirements

### 2.1 Operating System and Hardware

| Environment Tier | Supported OS & Kernel | Resource Requirements | Supported Capabilities |
| :--- | :--- | :--- | :--- |
| **Production multi-loop server** | Linux (`x86_64` or `aarch64`), kernel $\ge 6.2$ (`Landlock ABI >= 3`, tested on `ABI = 4`) + `libseccomp` | Multi-core CPU (two-loop benchmarks run on 256 logical cores; quick verification runs on 4–8 cores), `> 130 GiB` available RAM (`ResourceGuard` hard floor: `100 GiB`), `> 120 GiB` free disk on `$HEP_AGENT_ROOT` | Full confined two-loop and one-loop symbolic + IBP + differential-equation execution |
| **Workstation / reviewer laptop** | Linux or macOS (`x86_64` / `arm64`) | `>= 16 GiB` RAM, `>= 10 GiB` free disk | Declarative spec compilation, static anti-hardcoding & closure audits, 100-digit two-loop IR-operator checks, labeled `integration_test` 3-gate DAG verification, and `pytest` regression suite |

### 2.2 Python Control Plane (`pyproject.toml`)

- **Python**: `>= 3.11` (tested on Python `3.12`) with `venv` and `pip` (`setuptools >= 68`)
- **Core dependencies**:
  - `langgraph >= 1, < 2` and `langgraph-checkpoint-sqlite >= 2, < 4` (WAL-mode SQLite persistent state machine)
  - `pydantic >= 2, < 3` (strict schema validation for `ProcessCalculationSpec`, `TaskSpec`, `ValidationReport`, `ReviewDecision`)
  - `sympy >= 1.13, < 2` and `mpmath == 1.3.0`
  - `deepagents >= 0.3, < 1` and `langchain-openai >= 1, < 2` (optional explicit LLM planning/diagnostic client)
- **Optional extras** (recommended for all scientific and verification workflows):
  - `science`: `mpmath == 1.3.0` (arbitrary-precision complex arithmetic up to 360 working digits)
  - `test`: `pytest >= 8, < 10`

### 2.3 External Deterministic Scientific Toolchain

Full physics execution requires the following packages installed in read-only system or shared directories:

1. **Wolfram Engine / Mathematica** (`>= 13.0` / `14.x`, tested on `14.3.0`): batch CLI kernel (`WolframKernel`) with an active local or network license.
2. **FeynArts 3.12**: diagram generation engine consuming the repository's clean-room two-loop Background-Field Complex-Mass Standard Model (`fixtures/model_codegen/output/SMbgfQCD_CMS_2Loop.mod` and `fixtures/model_codegen/artifacts/Lorentzbgf_2Loop.gen`).
3. **OceaNN / ABISS** (`v1.0.0.beta`, `Abiss.m`; plus optional `FormCalc 9.10` for legacy single-core smoke probes): $d$-dimensional Lorentz, $\mathrm{SU}(3)_c$ color, and Kreimer-$\gamma_5$ Dirac projection into $D_0 \in \{4, 6, 8\}$ shifted-dimension scalar integral channels (decoupled from downstream reduction and integration through the canonical amplitude record).
4. **LiteRed 2** (complete package directory including `RNL/` and `FermatCode/`): symbolic dimensional-recurrence and counterterm pre-generation under `WolframKernel`.
5. **Kira 3** (`>= 3.0`, tested on `3.1`, compiled with **FireFly** + `FLINT` finite-field rational reconstruction) and **Fermat** (`fer64`): integration-by-parts (IBP) reduction of multi-scale complex-mass families.
6. **AMFlow 2.0** (`AMFlow.m`) with its compiled C++ differential-equation solver binary **`diffeq_solver/desolver`** (plus optional `SeaSyde.m`): high-precision $D_0 = 4$ master-integral evaluation.

---

## 3. Step-by-Step Installation & Workspace Binding

### 3.1 Unpack Source and Initialize Workspace Directories

Choose a read-only source directory (`$REPO_ROOT`) and a dedicated writable runtime directory (`$HEP_AGENT_ROOT`) on fast local storage (`> 120 GiB` free space for two-loop production runs). Direct all temporary and cache directories inside `$HEP_AGENT_ROOT/runtime` so `$HOME` remains untouched:

```bash
export REPO_ROOT="/opt/hep/LoopAgent"
export HEP_AGENT_ROOT="/var/lib/loopagent/workspace"
export HEP_WRITE_ROOT="$HEP_AGENT_ROOT"

mkdir -p "$HEP_AGENT_ROOT/config" \
         "$HEP_AGENT_ROOT/vendor/bin" \
         "$HEP_AGENT_ROOT/runtime/tmp" \
         "$HEP_AGENT_ROOT/runtime/cache/pip"

export TMPDIR="$HEP_AGENT_ROOT/runtime/tmp"
export TMP="$TMPDIR"
export TEMP="$TMPDIR"
export PIP_CACHE_DIR="$HEP_AGENT_ROOT/runtime/cache/pip"
export XDG_CACHE_HOME="$HEP_AGENT_ROOT/runtime/cache"
export PYTHONDONTWRITEBYTECODE=1
```

### 3.2 Create Virtual Environment and Install `LoopAgent`

#### Option A: Standard Online Installation (PyPI Access Available)

```bash
cd "$REPO_ROOT"
python3 -m venv .venv
.venv/bin/python -m pip install -e ".[science,test]"

# Verify CLI entry point
.venv/bin/hep-agent --help
```

#### Option B: Air-Gapped / Offline HPC Node Installation (Local Wheelhouse)

On HPC clusters where compute nodes lack external internet access, pre-download the wheelhouse once on an internet-connected login or build node (explicitly including `setuptools` and `wheel` for PEP 517 editable builds), then install offline with `--no-build-isolation --no-index --find-links`:

```bash
# 1. On a node with PyPI access: build the self-contained wheelhouse
export WHEELHOUSE="/var/lib/loopagent/wheelhouse"
mkdir -p "$WHEELHOUSE"
cd "$REPO_ROOT"
python3 -m pip download -d "$WHEELHOUSE" setuptools wheel ".[science,test]"
rm -f "$WHEELHOUSE"/hep_agent_workflow-*

# 2. On the air-gapped HPC node: create venv and install strictly offline
cd "$REPO_ROOT"
python3 -m venv .venv
.venv/bin/python -m pip install --no-index --find-links "$WHEELHOUSE" setuptools wheel
.venv/bin/python -m pip install --no-build-isolation --no-index --find-links "$WHEELHOUSE" -e ".[science,test]"

# Verify CLI entry point
.venv/bin/hep-agent --help
```

> **Note for minimal Linux distributions without `python3-venv` / `ensurepip`**: If `python3 -m venv .venv` fails due to a missing `ensurepip` module, bootstrap using `python3 -m venv --without-pip .venv` followed by `python3 -m pip --python .venv/bin/python install --no-index --find-links "$WHEELHOUSE" pip setuptools wheel`.

### 3.3 Configure `config/tools.json` and Bind Read-Only External Solvers

Create `$HEP_AGENT_ROOT/config/tools.json` pointing to your read-only system HEP installations:

```json
{
  "wolfram": "/usr/local/bin/WolframKernel",
  "abiss_original": "/opt/hep/abiss/Abiss.m",
  "feynarts_original": "/opt/hep/FeynArts-3.12",
  "kira": "/opt/hep/kira3/bin/kira",
  "amflow": "/opt/hep/amflow2/AMFlow.m",
  "desolver": "/opt/hep/amflow2/diffeq_solver/desolver",
  "seasyde": "/opt/hep/seasyde/SeaSyde.m",
  "default_cpu_ids": [0, 1, 2, 3]
}
```

Next, link the read-only `fixtures` and `scripts` directories from `$REPO_ROOT` into `$HEP_AGENT_ROOT` and stage workspace-local solver adapters under `$HEP_AGENT_ROOT/vendor/` so that configuration headers (such as `AMFlow`'s `ibp_interface/Kira/install.m` and `Abiss/config.m`) bind to your local solver paths **without modifying upstream read-only installations**:

```bash
# 1. Link read-only repository fixtures and scripts into $HEP_AGENT_ROOT
ln -sfn "$REPO_ROOT/fixtures" "$HEP_AGENT_ROOT/fixtures"
ln -sfn "$REPO_ROOT/scripts"  "$HEP_AGENT_ROOT/scripts"

# 2. Stage FeynArts 3.12 and OceaNN/Abiss (v1.0.0.beta)
mkdir -p "$HEP_AGENT_ROOT/vendor/OceaNN_Abiss"
cp -R /opt/hep/FeynArts-3.12 "$HEP_AGENT_ROOT/vendor/FeynArts-3.12"
ln -sfn /opt/hep/oceann_abiss/Abiss "$HEP_AGENT_ROOT/vendor/OceaNN_Abiss/Abiss"

# (Optional: if running legacy single-core smoke-plan probes, also stage legacy Abiss + FormCalc 9.10
#  under $HEP_AGENT_ROOT/vendor/Abiss and $HEP_AGENT_ROOT/vendor/FormCalc-9.10 with LinkProtocol -> "TCPIP")
cp -R /opt/hep/abiss "$HEP_AGENT_ROOT/vendor/Abiss"

# 3. Stage the complete LiteRed 2 directory (must include RNL/ and FermatCode/ sub-packages)
cp -R /opt/hep/LiteRed2 "$HEP_AGENT_ROOT/vendor/LiteRed2"
# Ensure LiteRed.m points to the primary package file if named LiteRed2026.m:
if [ ! -e "$HEP_AGENT_ROOT/vendor/LiteRed2/LiteRed.m" ] && [ -e "$HEP_AGENT_ROOT/vendor/LiteRed2/LiteRed2026.m" ]; then
  ln -sfn "$HEP_AGENT_ROOT/vendor/LiteRed2/LiteRed2026.m" "$HEP_AGENT_ROOT/vendor/LiteRed2/LiteRed.m"
fi

# 4. Stage AMFlow 2.0 + Kira 3 / Fermat wrapper without altering read-only /opt/hep/amflow2
cat > "$HEP_AGENT_ROOT/vendor/bin/kira_boundary" << 'EOF'
#!/bin/sh
exec /opt/hep/kira3/bin/kira "$@"
EOF
chmod +x "$HEP_AGENT_ROOT/vendor/bin/kira_boundary"

mkdir -p "$HEP_AGENT_ROOT/vendor/amflow2_boundary/ibp_interface"
cp /opt/hep/amflow2/AMFlow.m "$HEP_AGENT_ROOT/vendor/amflow2_boundary/AMFlow.m"
cp -R /opt/hep/amflow2/ibp_interface/* "$HEP_AGENT_ROOT/vendor/amflow2_boundary/ibp_interface/"
cat > "$HEP_AGENT_ROOT/vendor/amflow2_boundary/ibp_interface/Kira/install.m" << EOF
\$KiraExecutable = "$HEP_AGENT_ROOT/vendor/bin/kira_boundary";
\$FermatExecutable = "/opt/hep/fermat/fer64";
\$RatracerExecutable = "";
EOF
```

At runtime, all mutable state is strictly confined to `$HEP_AGENT_ROOT`:

```text
$HEP_AGENT_ROOT/
├── config/
│   └── tools.json                 # External HEP solver paths & default CPU IDs
├── fixtures -> $REPO_ROOT/fixtures
├── scripts  -> $REPO_ROOT/scripts
├── vendor/                        # Workspace-local solver wrappers (upstream stays read-only)
│   ├── FeynArts-3.12/
│   ├── OceaNN_Abiss/Abiss/
│   ├── Abiss/
│   ├── LiteRed2/                  # Complete directory including RNL/ and FermatCode/
│   ├── amflow2_boundary/          # Local Kira/Fermat binding for AMFlow 2.0
│   └── bin/kira_boundary
├── state/
│   └── workflow.sqlite            # Persistent LangGraph WAL-mode checkpoint database
├── runs/
│   └── <run_id>/                  # Per-run locked spec, 6-stage artifacts, reports & dossier
├── jobs/
│   └── <job_id>/                  # Detached worker lock, spec.json, status.json, result.json, logs
└── runtime/
    ├── execution_window.json      # Operator execution-window lease & deadline
    ├── tmp/                       # Confined TMPDIR / TMP / TEMP
    ├── cache/                     # Confined XDG / pip / pytest / master-integral caches
    └── wolfram_userbase/          # Isolated Wolfram userbase ($AllowInternet = False)
```

### 3.4 Optional LLM Planning & Diagnostic Configuration

If you wish to use the optional LLM-driven channel planner or runtime bottleneck diagnostic agent (**not required** for executing any `ProcessCalculationSpec` JSON card), export the OpenAI-Responses-compatible variables in your shell:

```bash
# Optional: only for natural-language planning or runtime recovery suggestions
export HEP_MODEL="your-model-name"
export HEP_REASONING_EFFORT="high"
export OPENAI_API_KEY="sk-..."
# Optional custom Responses-compatible gateway:
# export OPENAI_BASE_URL="https://api.example.org/v1"
```

Never place API keys inside `ProcessCalculationSpec` JSON files, `config/tools.json`, or run notes.

---

## 4. Environment, Sandbox, and End-to-End Verification

### 4.1 Read-Only Inventory and Landlock Audit (`hep-agent doctor`)

Run `doctor` against `$HEP_AGENT_ROOT`:

```bash
"$REPO_ROOT/.venv/bin/hep-agent" --root "$HEP_AGENT_ROOT" doctor
```

Verify in the emitted JSON:
- `"dependencies"`: installed versions for `langgraph`, `langgraph-checkpoint-sqlite`, `deepagents`, `langchain-openai`, and `pydantic`.
- `"landlock_abi"`: integer `>= 3` on Linux kernels $\ge 6.2$ (e.g., `4` on Linux `6.8`; `null` on macOS).
- `"tools"`: `"exists": true` for all configured solver paths.
- `"vendor_abiss_exists"`: `true`.
- `"free_disk_GiB"`: `> 120.0` before launching a full two-loop run.
- `"scope"`: `"Read-only inventory; executable presence is not numerical validation"`.

### 4.2 Verify Active Landlock + `libseccomp` Write Confinement (Linux)

To confirm actively that kernel-level confinement blocks out-of-workspace writes and path-level permission mutations:

```bash
"$REPO_ROOT/.venv/bin/python" -c '
import errno, json, os
from pathlib import Path
from hep_agent.confinement import restrict_writes

ws = Path(os.environ["HEP_AGENT_ROOT"]).resolve()
info = restrict_writes(ws)

# 1. Writes inside $HEP_AGENT_ROOT succeed
p_in = ws / "runtime/tmp/confinement_ok.txt"
p_in.write_text("ok")
p_in.unlink()

# 2. Writes outside $HEP_AGENT_ROOT fail under Landlock
outside_blocked = False
try:
    Path("/tmp/loopagent_must_fail.txt").write_text("denied")
except PermissionError:
    outside_blocked = True

# 3. Path-level chmod fails with EPERM under libseccomp
chmod_blocked = False
p_ch = ws / "runtime/tmp/chmod_probe.txt"
p_ch.write_text("x")
try:
    os.chmod(p_ch, 0o600)
except PermissionError as exc:
    chmod_blocked = (exc.errno == errno.EPERM)
finally:
    p_ch.unlink()

print(json.dumps({
    "confinement": info,
    "outside_write_blocked": outside_blocked,
    "chmod_metadata_blocked": chmod_blocked,
}, indent=2))
assert outside_blocked and chmod_blocked
'
```

### 4.3 Run Core Unit, Static Audit, and State-Machine Tests (`pytest`)

Run the core verification suite while keeping all temporary files inside `$HEP_AGENT_ROOT/runtime`:

```bash
cd "$REPO_ROOT"
TMPDIR="$HEP_AGENT_ROOT/runtime/tmp" \
HEP_WRITE_ROOT="$HEP_AGENT_ROOT" \
PYTHONDONTWRITEBYTECODE=1 \
  .venv/bin/python -m pytest -q \
  tests/test_process_compiler_ws1.py \
  tests/test_ir_operator_2loop.py \
  tests/test_workflow.py \
  tests/test_task_review.py \
  tests/test_cli.py \
  tests/test_runner.py \
  -o tmp_path_retention_policy=failed \
  --basetemp "$HEP_AGENT_ROOT/runtime/pytest_tmp" \
  -o cache_dir="$HEP_AGENT_ROOT/runtime/cache/pytest"

rm -rf "$HEP_AGENT_ROOT/runtime/pytest_tmp"
```

### 4.4 Quick End-to-End `JobRunner` Verification Workflows

#### A. Live Solver Chain Verification (`plan --suite smoke`, ~1 min on 1 core)

Exercises `JobRunner`, Landlock + `seccomp`, offline `WolframKernel`, `FeynArts/ABISS` Born algebra, and the live `Kira 3 -> differential equation -> AMFlow 2.0 C++ desolver` tadpole chain:

```bash
"$REPO_ROOT/.venv/bin/hep-agent" --root "$HEP_AGENT_ROOT" window open \
  --hours 2 --purpose "Initial installation smoke check"

"$REPO_ROOT/.venv/bin/hep-agent" --root "$HEP_AGENT_ROOT" plan smoke_verify_001 --suite smoke
"$REPO_ROOT/.venv/bin/hep-agent" --root "$HEP_AGENT_ROOT" start smoke_verify_001
"$REPO_ROOT/.venv/bin/hep-agent" --root "$HEP_AGENT_ROOT" review smoke_verify_001 \
  --reviewer test_harness --approve --note "Approve smoke plan"
"$REPO_ROOT/.venv/bin/hep-agent" --root "$HEP_AGENT_ROOT" watch smoke_verify_001 --timeout 300
"$REPO_ROOT/.venv/bin/hep-agent" --root "$HEP_AGENT_ROOT" review smoke_verify_001 \
  --reviewer test_harness --approve --note "Confirm smoke reports"
```

The final output reports `"status": "TEST_COMPLETE"` with zero failures.

#### B. Offline Verification of Paper Two-Loop Benchmark Ledgers (~2 s, No External HEP Solvers Needed)

Reproduces and audits all self-consistency checks and literature comparisons in Tables III, IV, and V of the manuscript ($e^-e^+\to b\bar{b}$ and $e^-e^+\to ZH$) directly from the sanitized machine-readable ledgers in `benchmarks/` using high-precision `mpmath` arithmetic:

```bash
"$REPO_ROOT/.venv/bin/python" "$REPO_ROOT/scripts/verify_paper_benchmarks.py"
```

The script verifies `10,338`-diagram closure, `70` canonical families, four-order UV+IR pole cancellation ($\le 2.73\times 10^{-61}$), $\mu_R$ invariance, Kreimer $\gamma_5$ spinor-ordering cancellation, `12/12` scheme-invariant matches against Ref. [Devoto et al.], and the $e^-e^+\to ZH$ `5,655`-diagram closure, `18` families, pure-UV pole cancellation ($\le 9.56\times 10^{-64}$), and 2017 *Phys. Rev. D* cross-section reproductions.

#### C. Laptop 6-Stage, 3-Gate State-Machine Dry-Run (`integration_test`, ~17 s, No HEP Solvers Needed)

Exercises the complete six-stage two-loop LangGraph DAG and all three mandatory review interrupts (`AWAITING_PLAN_REVIEW` $\to$ `AWAITING_TASK_REVIEW` $\to$ `AWAITING_SCIENTIFIC_REVIEW` $\to$ `TEST_COMPLETE`) via `JobRunner` without requiring multi-hour solver budgets:

```bash
export IT_RUN="ee_bbbar_3gate_verify"

PYTHONPATH="$REPO_ROOT/src" "$REPO_ROOT/.venv/bin/python" -c '
import os
from pathlib import Path
from hep_agent.paths import atomic_json
from hep_agent.two_loop_pipeline import compile_two_loop_workflow_plan

root = Path(os.environ["HEP_AGENT_ROOT"])
repo = Path(os.environ["REPO_ROOT"])
run_id = os.environ["IT_RUN"]
out = compile_two_loop_workflow_plan(
    root,
    repo / "fixtures/two_loop_pipeline/specs/ee_bbbar_2loop_spec.json",
    run_id,
    execution_mode="integration_test",
    stage_script=repo / "scripts/two_loop_stage.py",
)
for task in out["plan"]:
    task["env"]["HEP_INTEGRATION_TEST_MODE"] = "1"
atomic_json(root / "runs" / run_id / "spec.json", out["workflow_spec"])
atomic_json(root / "runs" / run_id / "plan.json", out["plan"])
'

"$REPO_ROOT/.venv/bin/hep-agent" --root "$HEP_AGENT_ROOT" start "$IT_RUN"
"$REPO_ROOT/.venv/bin/hep-agent" --root "$HEP_AGENT_ROOT" review "$IT_RUN" --reviewer test_harness --approve --note "IT Gate 1"
"$REPO_ROOT/.venv/bin/hep-agent" --root "$HEP_AGENT_ROOT" watch "$IT_RUN" --timeout 60
"$REPO_ROOT/.venv/bin/hep-agent" --root "$HEP_AGENT_ROOT" review "$IT_RUN" --reviewer test_harness --approve --note "IT Gate 2"
"$REPO_ROOT/.venv/bin/hep-agent" --root "$HEP_AGENT_ROOT" watch "$IT_RUN" --timeout 60
"$REPO_ROOT/.venv/bin/hep-agent" --root "$HEP_AGENT_ROOT" review "$IT_RUN" --reviewer test_harness --approve --note "IT Gate 3"
```

In `integration_test` mode, the terminal state is strictly `"TEST_COMPLETE"` (never `"COMPLETE"`), preventing synthetic test runs from being confused with physical production results.

---

## 5. Worked Example 1: Two-Loop Mixed QCD–EW Corrections to $e^-e^+\to b\bar{b}$

This walkthrough reproduces the complete two-loop $\mathcal{O}(\alpha^2\alpha_s)$ mixed QCD–electroweak calculation (entering the unpolarized Born–loop interference at $\mathcal{O}(\alpha^3\alpha_s)$) for $e^-(p_1)\,e^+(p_2)\to b(p_3)\,\bar{b}(p_4)$ at $s = 6561\,\mathrm{GeV}^2$ ($\sqrt{s} = 81\,\mathrm{GeV}$), $t = -956\,\mathrm{GeV}^2$, and $\mu_R = 1\,\mathrm{GeV}$, using `fixtures/two_loop_pipeline/specs/ee_bbbar_2loop_spec.json`.

### 5.1 Inspect the Declarative Specification

`fixtures/two_loop_pipeline/specs/ee_bbbar_2loop_spec.json` declares all physical conventions explicitly under `hep_agent.process_calculation_spec.v2`:
- **Reaction & order**: `["e-", "e+"] -> ["b", "bbar"]`, `loop_order: 2`, Born $\mathcal{O}(\alpha^1\alpha_s^0)$, virtual $\mathcal{O}(\alpha^2\alpha_s^1)$, `include_reducible_1pr: true`, `include_counterterms: true`, `ct_orders: [1, 2]`.
- **Two-loop model**: `SMbgfQCD_CMS_2Loop` (`Lorentzbgf_2Loop`), `NoQuarkMixing`, `retain_closed_fermion_masses: true`.
- **Physics scheme**: Background-Field Gauge (`quantum_gauge_xi: "1"`, `gauge_check_xi_values: ["1", "2"]`), `complex_mass_scheme` (exact Gaussian-rational $\mu_W, \mu_Z$ and rational $m_b = 209/50\,\mathrm{GeV}$, $m_t = 17269/100\,\mathrm{GeV}$, $M_H = 501/4\,\mathrm{GeV}$), `tadpole_scheme: "PRTS"`, `gamma5_scheme: "Kreimer"`, `spinor_ordering: "ordering_ii"`, `alpha_scheme: "alpha_0_massive_6f"`, `regularization: "CDR"`, `dim_convention: "4 - 2*eps"`, `i0_prescription: "+i0"`, `renormalization_scale_GeV: "1"`.
- **Precision policy**: `working_digits: 95`, `target_digits: 65`, `eps_order_min: -4`, `eps_order_max: 0`, `amflow_precision_goal: 75`, `amflow_eps_order: 6`.

### 5.2 Compile the 6-Stage Workflow DAG and Open an Execution Window

```bash
export RUN_ID="ee_bbbar_2l_pt1"
# Optional: restrict to an explicit logical CPU slice (defaults to full process CPU affinity)
# export HEP_CPU_IDS="0-255"

PYTHONPATH="$REPO_ROOT/src" "$REPO_ROOT/.venv/bin/python" -c '
import os
from pathlib import Path
from hep_agent.paths import atomic_json
from hep_agent.two_loop_pipeline import compile_two_loop_workflow_plan

root = Path(os.environ["HEP_AGENT_ROOT"])
repo = Path(os.environ["REPO_ROOT"])
run_id = os.environ["RUN_ID"]

compiled = compile_two_loop_workflow_plan(
    root,
    repo / "fixtures/two_loop_pipeline/specs/ee_bbbar_2loop_spec.json",
    run_id,
    stage_script=repo / "scripts/two_loop_stage.py",
    run_ordering_check=True,
    run_negative_controls=True,
)
atomic_json(root / "runs" / run_id / "spec.json", compiled["workflow_spec"])
atomic_json(root / "runs" / run_id / "plan.json", compiled["plan"])
print("Compiled spec SHA-256:", compiled["workflow_spec"]["conventions"]["spec_sha256"])
'

"$REPO_ROOT/.venv/bin/hep-agent" --root "$HEP_AGENT_ROOT" window open \
  --hours 12 --purpose "Two-loop mixed QCD-EW e-e+ -> b bbar benchmark"
```

### 5.3 Start Workflow & Pass Gate 1 (Plan Review)

Initialize the persistent LangGraph run. Execution halts immediately before job submission at **Gate 1** (`"status": "AWAITING_PLAN_REVIEW"`):

```bash
"$REPO_ROOT/.venv/bin/hep-agent" --root "$HEP_AGENT_ROOT" start "$RUN_ID"
"$REPO_ROOT/.venv/bin/hep-agent" --root "$HEP_AGENT_ROOT" inspect "$RUN_ID"
```

Approve Gate 1 under a named reviewer identity (replace `physicist_id` with your identifier; `"test_harness"` is rejected in `research` mode):

```bash
"$REPO_ROOT/.venv/bin/hep-agent" --root "$HEP_AGENT_ROOT" review "$RUN_ID" \
  --reviewer physicist_id --approve \
  --note "Gate 1: verified BGF+CMS scheme, rational kinematics, and 6-stage plan."
```

### 5.4 Execute Stages 1–2 & Pass Gate 2 (Mid-Stage Ward / UV Task Review)

```bash
"$REPO_ROOT/.venv/bin/hep-agent" --root "$HEP_AGENT_ROOT" watch "$RUN_ID" --timeout 7200
"$REPO_ROOT/.venv/bin/hep-agent" --root "$HEP_AGENT_ROOT" inspect "$RUN_ID"
```

The workflow pauses automatically at **Gate 2** (`"status": "AWAITING_TASK_REVIEW"` on `stage_2_one_loop_and_ward_uv`). Verify the Stage 1 and Stage 2 reports before releasing heavy two-loop resources:
- **Stage 1 (`discover_and_born`)**: anti-hardcoding static audit `passed: true`; complete diagram partition closed at **`10,338` diagrams** (`born: 4`, `1pi: 528`, `1pr: 5439` comprising `4,963` $\mathcal{O}(\alpha^2\alpha_s)$ and `476` $\mathcal{O}(\alpha\alpha_s^2)$ diagrams, `ct1: 18`, `ct2: 4353`); Born reference and dynamic two-loop infrared operator exported.
- **Stage 2 (`one_loop_and_ward_uv`)**: one-loop ultraviolet pole residual $\sim 10^{-72}$ and $\xi_Q = 1 \leftrightarrow 2$ quantum-gauge difference $\sim 10^{-70}$ across extended one-loop ($\mathcal{O}(\varepsilon^{-2}\dots\varepsilon^2)$) and counterterm sectors.

Approve Gate 2 to release Stages 3–6:

```bash
"$REPO_ROOT/.venv/bin/hep-agent" --root "$HEP_AGENT_ROOT" review "$RUN_ID" \
  --reviewer physicist_id --approve \
  --note "Gate 2: verified 10338-diagram closure, 1L UV cancellation, and xi_Q=1<->2 invariance."
```

### 5.5 Execute Stages 3–6 & Pass Gate 3 (Final Scientific Review)

Advance Stages 3 through 6 (`two_loop_ir_and_pak_dedup` $\to$ `kira_reduction` $\to$ `tarasov_and_amflow2` $\to$ `assemble_and_verify`; total wall-clock time $\approx 5.49\,\mathrm{h}$ on a 256-core node):

```bash
"$REPO_ROOT/.venv/bin/hep-agent" --root "$HEP_AGENT_ROOT" watch "$RUN_ID" --timeout 28800
"$REPO_ROOT/.venv/bin/hep-agent" --root "$HEP_AGENT_ROOT" inspect "$RUN_ID"
```

When Stage 6 finishes, the run pauses at **Gate 3** (`"status": "AWAITING_SCIENTIFIC_REVIEW"`). Confirm all self-consistency checks in `$HEP_AGENT_ROOT/runs/$RUN_ID/stage_6_assemble_and_verify/report.json`:
- **Symanzik–Pak deduplication (Stage 3)**: `70` canonical two-loop integral families (`> 90%` reduction in shifted-dimension master-integral evaluations across $D_0 \in \{4, 6, 8\}$).
- **Four-order UV+IR pole cancellation**:
  - $|\mathrm{res}(\varepsilon^{-4})| \approx 4.80 \times 10^{-101}$
  - $|\mathrm{res}(\varepsilon^{-3})| \approx 1.28 \times 10^{-63}$
  - $|\mathrm{res}(\varepsilon^{-2})| \approx 4.87 \times 10^{-62}$
  - $|\mathrm{res}(\varepsilon^{-1})| \approx 2.73 \times 10^{-61}$ (maximum relative pole residual $2.41 \times 10^{-65}$)
- **Renormalization-scale ($\mu_R$) invariance**: comparing $\mu_R = 1\,\mathrm{GeV}$ against $\mu_R = \operatorname{Re}(\mu_Z)$ agrees to $1.20 \times 10^{-59}$ (relative difference $4.51 \times 10^{-64}$).
- **Kreimer $\gamma_5$ spinor-ordering invariance**: `ordering_i` vs. `ordering_ii` two-loop box shift ($185.640746669018$) cancels against the one-loop $\mathcal{O}(\varepsilon^1)\times \mathbf{I}_{\mathrm{QCD}}^{(1)}$ shift to $2.16 \times 10^{-60}$ with **`0` master-integral recomputations**.
- **Literature agreement**: all `12` scheme-invariant benchmark quantities match `arXiv:2611.17171` across all `29–31` printed digits.

Record final physicist sign-off at Gate 3 to transition the run to `"status": "COMPLETE"`:

```bash
"$REPO_ROOT/.venv/bin/hep-agent" --root "$HEP_AGENT_ROOT" review "$RUN_ID" \
  --reviewer physicist_id --approve \
  --note "Gate 3: verified 4-order UV+IR cancellation (<=2.7e-61), mu_R and gamma5 checks."
"$REPO_ROOT/.venv/bin/hep-agent" --root "$HEP_AGENT_ROOT" status "$RUN_ID"
```

---

## 6. Worked Example 2: Zero-Code-Modification Generalization to $e^-e^+\to ZH$

Using the exact same frozen repository (`0` modified lines across `src/` and `fixtures/`), switch the input specification to `fixtures/two_loop_pipeline/specs/ee_zh_2loop_spec.json` (`"final": ["Z", "H"]`, $s = 62500\,\mathrm{GeV}^2$, $t = -15000\,\mathrm{GeV}^2$, $\mu_R = 1\,\mathrm{GeV}$):

```bash
export ZH_RUN="ee_zh_2l_pt1"

PYTHONPATH="$REPO_ROOT/src" "$REPO_ROOT/.venv/bin/python" -c '
import os
from pathlib import Path
from hep_agent.paths import atomic_json
from hep_agent.two_loop_pipeline import compile_two_loop_workflow_plan

root = Path(os.environ["HEP_AGENT_ROOT"])
repo = Path(os.environ["REPO_ROOT"])
run_id = os.environ["ZH_RUN"]

compiled = compile_two_loop_workflow_plan(
    root,
    repo / "fixtures/two_loop_pipeline/specs/ee_zh_2loop_spec.json",
    run_id,
    stage_script=repo / "scripts/two_loop_stage.py",
)
atomic_json(root / "runs" / run_id / "spec.json", compiled["workflow_spec"])
atomic_json(root / "runs" / run_id / "plan.json", compiled["plan"])
'

"$REPO_ROOT/.venv/bin/hep-agent" --root "$HEP_AGENT_ROOT" start "$ZH_RUN"
"$REPO_ROOT/.venv/bin/hep-agent" --root "$HEP_AGENT_ROOT" review "$ZH_RUN" \
  --reviewer physicist_id --approve --note "Gate 1: locked e-e+ -> Z H spec"
"$REPO_ROOT/.venv/bin/hep-agent" --root "$HEP_AGENT_ROOT" watch "$ZH_RUN" --timeout 7200
"$REPO_ROOT/.venv/bin/hep-agent" --root "$HEP_AGENT_ROOT" review "$ZH_RUN" \
  --reviewer physicist_id --approve --note "Gate 2: verified 1L UV & gauge invariance"
"$REPO_ROOT/.venv/bin/hep-agent" --root "$HEP_AGENT_ROOT" watch "$ZH_RUN" --timeout 10800
"$REPO_ROOT/.venv/bin/hep-agent" --root "$HEP_AGENT_ROOT" review "$ZH_RUN" \
  --reviewer physicist_id --approve --note "Gate 3: verified 67-order pure UV pole cancellation"
```

Expected end-to-end verification metrics for $e^-e^+\to ZH$:
- **Automatic external-leg introspection**: identifies spin-1 ($Z$) and spin-0 ($H$) color-singlet bosonic final legs directly from `SMbgfQCD_CMS_2Loop`.
- **Diagram partition closure**: **`5,655` diagrams** (`1pi = 0`, automatically confirming zero two-loop irreducible mixed QCD–EW box diagrams and setting $\mathbf{I}_{\mathrm{mixed}}^{(1,1)} \equiv 0$).
- **Integral reduction & master evaluation**: **`18` canonical two-loop families** (`330` unique master integrals), completing end to end in **`86.5 min`** on 256 logical cores.
- **Pole cancellation & $\mu_R$ invariance**: bare two-loop amplitude plus multiplicative BPHZ counterterms cancel $\varepsilon^{-4}\dots\varepsilon^{-1}$ pure ultraviolet poles across 67 orders of magnitude to **`9.6e-64`**, with 65-digit $\mu_R$ scale invariance (relative difference **`7.8e-65`**).

---

## 7. CLI Reference & Clean-Room Troubleshooting

### 7.1 Core `hep-agent` Commands

| Command | Purpose |
| :--- | :--- |
| `hep-agent --root "$HEP_AGENT_ROOT" doctor` | Read-only audit of Python packages, Landlock ABI, `config/tools.json` binaries, `vendor/Abiss`, CPU affinity, and free disk space |
| `hep-agent --root "$HEP_AGENT_ROOT" model-status` | Read-only check of optional LLM environment variables (`HEP_MODEL`, `OPENAI_API_KEY`) |
| `hep-agent --root "$HEP_AGENT_ROOT" window status` | Inspect active or expired operator execution window |
| `hep-agent --root "$HEP_AGENT_ROOT" window open --hours H` | Authorize job submissions under `$HEP_AGENT_ROOT` for `H` hours |
| `hep-agent --root "$HEP_AGENT_ROOT" two-loop-plan <run_id> --spec <spec.json>` | Compile a declarative `ProcessCalculationSpec` v2 JSON card into `runs/<run_id>/{spec,plan}.json` |
| `hep-agent --root "$HEP_AGENT_ROOT" start <run_id>` | Register a new run in `state/workflow.sqlite` and pause at Gate 1 (`AWAITING_PLAN_REVIEW`) |
| `hep-agent --root "$HEP_AGENT_ROOT" inspect <run_id>` | Display structured run status, pending review gates, check summaries, and report paths |
| `hep-agent --root "$HEP_AGENT_ROOT" status <run_id> [--full]` | Query current checkpoint state without modifying or advancing jobs |
| `hep-agent --root "$HEP_AGENT_ROOT" review <run_id> --reviewer <id> --approve` | Record human approval (or `--reject`) at Gate 1, Gate 2, or Gate 3 |
| `hep-agent --root "$HEP_AGENT_ROOT" watch <run_id> --timeout SEC` | Poll detached workers and advance completed stages until the next gate, failure, or timeout |
| `hep-agent --root "$HEP_AGENT_ROOT" retry-task <run_id> <task_id> --timeout SEC` | Retry a single timed-out/failed stage in a fresh attempt folder while reusing verified per-family checkpoints under locked physics |
| `hep-agent --root "$HEP_AGENT_ROOT" recover <run_id>` | Replay an interrupted controller node and reconnect idempotently to running `job_id` workers |
| `hep-agent --root "$HEP_AGENT_ROOT" job-status <job_id>` | Inspect low-level worker PID, confinement metadata, CPU affinity, and log paths |
| `hep-agent --root "$HEP_AGENT_ROOT" cancel-job <job_id>` | Request clean process-group termination (`SIGTERM` $\to$ `SIGKILL`) of an active job attempt |

### 7.2 Clean-Room Troubleshooting Notes

- **`WolframKernel` exits immediately with code `70` under isolated `WOLFRAM_USERBASE`**: Redirecting `WOLFRAM_USERBASE` into `$HEP_AGENT_ROOT/runtime/wolfram_userbase` keeps `$HOME` untouched, which hides any user-directory Wolfram license file if the host does not install a system-wide license under `/usr/share/Mathematica/Licensing/`. `AbissBackend` passes `-pwfile` automatically when a user license file is detected; for custom probes or non-standard license locations, set `WOLFRAMINIT="-pwfile /path/to/wolfram_license_file"`.
- **`LiteRed` reports `Get::noopen: Cannot open Vectors`` during startup**: `LiteRed 2` loads companion sub-packages (`Vectors.m`, `LinearFunctions.m`, `Numbers.m`) from its `RNL/` subdirectory. Stage or link the complete `LiteRed2/` directory into `$HEP_AGENT_ROOT/vendor/LiteRed2/` rather than linking only `LiteRed.m` in isolation.
- **`AMFlow` fails to invoke `Kira` or `Fermat`**: Upstream `AMFlow 2.0` ships author placeholder paths in `ibp_interface/Kira/install.m`. Ensure `$HEP_AGENT_ROOT/vendor/amflow2_boundary/ibp_interface/Kira/install.m` points `$KiraExecutable` and `$FermatExecutable` to your local `kira` and `fer64` binaries as shown in Section 3.3.
- **Offline `pip install -e .` fails attempting to download `setuptools`**: Always install `setuptools` and `wheel` from your local wheelhouse first and pass `--no-build-isolation --no-index --find-links "$WHEELHOUSE"` during the editable install (Section 3.2, Option B).
- **SSH disconnection during multi-hour stages**: Detached `hep_agent.worker` sessions run in their own process groups (`start_new_session=True`) and survive terminal disconnects. Reconnect and run `hep-agent --root "$HEP_AGENT_ROOT" watch <run_id> --timeout 28800` (or `recover <run_id>` if the controller process itself was interrupted mid-transition). Completed `Kira` and `AMFlow` families with verified `completion.json` vouchers are skipped in `< 1 ms`.
- **`ExecutionWindowClosed` error**: Open a fresh window via `hep-agent --root "$HEP_AGENT_ROOT" window open --hours 12` (or `window archive` when no deadline enforcement is desired).
- **`ResourceGuard rejected <stage>`**: Production two-loop stages verify `MemAvailable > 100 GiB` (waiting up to `HEP_RESOURCE_WAIT_SECONDS`, default `1800` s, for `> 130 GiB`) and `DiskFree > 120 GiB` on `$HEP_AGENT_ROOT` before dispatching heavy `Kira`/`AMFlow` batches.
- **`RefineBasisForbiddenError`**: Under the Complex-Mass Scheme ($\mu_V^2 \in \mathbb{C}$), `AMFlow`'s `RefineBasis -> True` can induce singular basis transformations on multi-mass double-box topologies; `RefineBasis -> False` is therefore permanently locked in production.
