# LoopAgent

**LoopAgent** (`hep-agent-workflow`) is an open-source, sandbox-confined agentic workflow framework for high-precision multi-loop Standard Model perturbative calculations with the Background-Field Method (BFM) and Complex-Mass Scheme (CMS).

It couples a persistent, human-gated **LangGraph** state machine and Linux **Landlock + `libseccomp`** execution sandbox with an end-to-end six-stage multi-loop calculation pipeline (`ProcessCalculationSpec` v2) and a clean-room generated two-loop Standard Model (`SMbgfQCD_CMS_2Loop`).
<img src="https://raw.githubusercontent.com/Ziyang-adn-jiang/hep-agent-workbench/main/fig1_architecture.png" width="400">

---

## Key Capabilities

- **Declarative & Natural-Language Process Specification (`ProcessCalculationSpec` v2)**: SHA-256 locks standard model process quantum numbers, perturbative orders ($\mathcal{O}(\alpha^m\alpha_s^n)$ Born, 1PI/1PR virtual, and 1-/2-loop counterterms), rational kinematics, BFM quantum gauge parameter $\xi_Q$, Complex-Mass Scheme poles $\mu_V^2 = M_V^2 - i M_V \Gamma_V$, PRTS tadpole scheme, Kreimer $\gamma_5$ spinor ordering, $+i0$ causal prescription, and working/target precision.
- **Three Mandatory Physicist Review Gates**:
  - **Gate 1 (`AWAITING_PLAN_REVIEW`)**: Inspect locked physical conventions and 6-stage DAG before launching compute jobs.
  - **Gate 2 (`AWAITING_TASK_REVIEW`)**: Verify complete diagram-partition closure, one-loop UV cancellation, and $\xi_Q = 1 \leftrightarrow 2$ quantum-gauge invariance before releasing heavy two-loop IBP and master-integral stages.
  - **Gate 3 (`AWAITING_SCIENTIFIC_REVIEW`)**: Audit four-order ($\varepsilon^{-4}\dots\varepsilon^{-1}$) UV+IR pole cancellation, $\mu_R$ renormalization-scale invariance, Kreimer $\gamma_5$ reversed trace-ordering cancellation, and red-light negative controls (`NC-3A/3B/3C`). Synthetic `test_harness` approvals are rejected in `research` mode.
- **Six-Stage Multi-Loop Pipeline**:
  1. Diagram discovery, coupling-order partition closure, Born reference, and dynamic two-loop infrared operator construction (`ir_operator_2loop.py`).
  2. Extended one-loop evaluation ($\mathcal{O}(\varepsilon^{-2}\dots\varepsilon^2)$), multiplicative two-loop BFM+CMS counterterms, and $\xi_Q = 1 \leftrightarrow 2$ check.
  3. Shifted-dimension ($D_0 \in \{4, 6, 8\}$) scalar projection and cross-family Symanzik $(U, F)$ + Pak canonical deduplication.
  4. Tier-sharded `Kira 3` (`FireFly` + `Fermat`) IBP reduction with minimal sector-envelope closure verification.
  5. Single-variable-$d$ `LiteRed 2` Tarasov dimensional recurrence to $D_0 = 4$ and high-precision `AMFlow 2.0` (`C++ desolver`) master-integral evaluation.
  6. 320-digit Laurent series assembly, universal two-loop massive/massless QCD$\times$EW infrared subtraction, $\mu_R$ evolution check, and `Ordering I vs II` $\gamma_5$ check.
- **Strict Read-Only Source & Kernel-Level Confinement**: External HEP installations and repository files remain read-only; all mutable checkpoints, detached job locks, caches, and offline `$AllowInternet = False` Wolfram userbases reside strictly inside `$HEP_AGENT_ROOT`.

---

## Repository Layout

```text
.
├── benchmarks/                     # Sanitized machine-readable ledgers for the paper's Tables III–V
├── config/
│   ├── model.env.example           # Template for optional LLM planning/diagnostic environment variables
│   └── tools.example.json          # Template binding external read-only HEP solvers
├── docs/
│   └── INSTALLATION.md             # Complete installation, air-gapped HPC, and reproduction manual
├── fixtures/
│   ├── model_codegen/              # Clean-room SMbgfQCD_CMS_2Loop.mod, Lorentzbgf_2Loop.gen & CT rules
│   ├── process_compiler/           # Universal FeynArts/ABISS discovery, Born, and 1-loop drivers
│   ├── two_loop_engine/            # Tarasov d-shift, AMFlow 2.0 batching, and series assembly WLS
│   └── two_loop_pipeline/          # Stage 2/3 drivers & declarative two-loop spec JSON cards
├── scripts/
│   ├── solver_probes.py            # 1-minute live Kira 3 -> DE -> AMFlow 2.0 C++ smoke check
│   ├── two_loop_stage.py           # Confined 6-stage ProcessCalculationSpec v2 execution driver
│   └── verify_paper_benchmarks.py  # Fast laptop auditor reproducing Tables III–V from benchmarks/
├── src/hep_agent/                  # Python control plane, LangGraph state machine, CLI, and engines
└── tests/                          # Unit, static hygiene, state-machine, and numerical regression suite
```

---

## External Scientific Toolchain (Not Bundled)

`LoopAgent` does **not** bundle third-party or proprietary physics packages. External solvers are installed separately in read-only system directories and bound via `$HEP_AGENT_ROOT/config/tools.json` (see `config/tools.example.json` and [docs/INSTALLATION.md](docs/INSTALLATION.md)):

- **Wolfram Engine / Mathematica** (`>= 13.0`, CLI `WolframKernel`)
- **FeynArts 3.12**
- **OceaNN / ABISS** (`Abiss.m`, bound via `"abiss_original"` in `config/tools.json`)
- **LiteRed 2** (including `RNL/` and `FermatCode/`)
- **Kira 3** (built with **FireFly**) and **Fermat** (`fer64`)
- **AMFlow 2.0** (`AMFlow.m` and compiled C++ `diffeq_solver/desolver`, plus optional `SeaSyde.m`)

> **Laptop / Reviewer Mode (No External HEP Solvers Required)**: Installing the Python package alone (`pip install -e ".[science,test]"`) enables declarative `ProcessCalculationSpec` v2 compilation, full `pytest` verification, 100-digit two-loop infrared-operator evaluation, 3-gate `integration_test` DAG execution, and full offline auditing of the paper's benchmark ledgers (`scripts/verify_paper_benchmarks.py`).

---

## Quick Start

### 1. Install Python Package

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[science,test]"

hep-agent --help
```

### 2. Verify Paper Benchmarks & Test Suite Offline (Any Laptop, ~30 s)

```bash
# Audit Tables III, IV, and V (e-e+ -> b bbar and e-e+ -> Z H) at 120–320 digit precision
python scripts/verify_paper_benchmarks.py

# Run unit, static hygiene, IR-operator, and 3-gate workflow regression suite
pytest -q
```

### 3. Bind External Solvers & Reproduce Two-Loop Calculations

Copy `config/tools.example.json` to `$HEP_AGENT_ROOT/config/tools.json`, edit solver paths for your host, and follow the step-by-step instructions in **[docs/INSTALLATION.md](docs/INSTALLATION.md)**:

```bash
export HEP_AGENT_ROOT="/path/to/writable/workspace"
mkdir -p "$HEP_AGENT_ROOT/config"
cp config/tools.example.json "$HEP_AGENT_ROOT/config/tools.json"

# Inspect environment, Landlock ABI, and configured external solver paths
hep-agent --root "$HEP_AGENT_ROOT" doctor

# Compile the 6-stage DAG for e-e+ -> b bbar or e-e+ -> Z H
hep-agent --root "$HEP_AGENT_ROOT" two-loop-plan ee_bbbar_2l_pt1 \
  --spec fixtures/two_loop_pipeline/specs/ee_bbbar_2loop_spec.json

hep-agent --root "$HEP_AGENT_ROOT" window open --hours 12
hep-agent --root "$HEP_AGENT_ROOT" start ee_bbbar_2l_pt1
```

See **[docs/INSTALLATION.md](docs/INSTALLATION.md)** for air-gapped HPC wheelhouse installation, `vendor/` staging, Gate 1–3 review walkthroughs, and clean-room troubleshooting.

---

## License

Released under the [MIT License](LICENSE). External physics solvers (`Mathematica`, `FeynArts`, `OceaNN/ABISS`, `LiteRed 2`, `Kira 3`, `Fermat`, `AMFlow 2.0`, `SeaSyde`) remain subject to their respective upstream licenses and citation requirements.
