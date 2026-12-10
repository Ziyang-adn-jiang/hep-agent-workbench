# `SMbgfQCD_CMS_2Loop.mod` Independent Adversarial Physics Validation and Clean-Room Audit Report

**Audit Role**: `physics-verifier` (Independent Adversarial Physics & Clean-Room Auditor)  
**Generated Date**: 2026-11-22  
**Overall Verdict**: **PASS (All Gates 0–5 and all 3 mandatory negative controls NC-1..3 passed with zero relaxed thresholds and zero clean-room violations)**

---

## 1. Audit Scope, Artifact Fingerprints, and Explicit Physics Conventions

This validation covers the complete automated model-generation and two-loop renormalization artifact chain. All live evaluations were executed inside the confined `JobRunner` (`landlock+seccomp`, writes restricted strictly to `$HEP_AGENT_ROOT`, `$AllowInternet = False`). **Physical validity is never inferred from `exit_code == 0`**: every gate requires exact symbolic cancellation (`=== 0`) or high-precision numerical residuals `< 10^-70` (or `>= 70.00` matched significant digits), recorded in the machine-readable evidence ledger `research/bgf_cms_2loop_model_validation.json`.

### 1.1 Validated Artifact SHA-256 Fingerprints

| Artifact | Relative Path | SHA-256 |
|---|---|---|
| Generated Two-Loop Model | `fixtures/model_codegen/output/SMbgfQCD_CMS_2Loop.mod` | `7838ebe2d03f53b30d6efc7fb6c0548a6eaffec871f251bdd5077104420439ec` |
| Extended Generic Model | `fixtures/model_codegen/artifacts/Lorentzbgf_2Loop.gen` | Generated and SHA-256 locked across Steps 1–3 |
| Step 4A 2-Loop Counterterms ($\xi_Q = 1$) | `fixtures/model_codegen/artifacts/cms_2loop_ct_rules_xi1.m` | `165451acde5cbd8a44ef4ea230f9e53395666c92980b1f09f782d9d7ee5cc069` |
| Step 4A 2-Loop Counterterms ($\xi_Q = 2$) | `fixtures/model_codegen/artifacts/cms_2loop_ct_rules_xi2.m` | `e0063d2b1c73d9bbe4d7e5ce2886236065e74324c3f864ec9a9bf58c383fec8a` |
| Step 4A Counterterm Report | `fixtures/model_codegen/artifacts/step4_counterterms_report.json` | Verified & locked |
| Step 4B Multi-Process Report | `fixtures/model_codegen/artifacts/step4_multiprocess_report.json` | Verified & locked |

### 1.2 Explicit Physics Definitions, Normalization, and Precision Policy

- **Dimensional regularization**: $d = 4 - 2\epsilon$, renormalization scale $\mu_R = 1\text{ GeV}$.
- **FeynArts loop measure and `AMFlow 2.0` bridge**:
  $$\text{FeynArts}: \frac{\mu^{4-d}}{(2\pi)^d}\int \mathrm{d}^d q,\qquad I_{\text{ABISS}}^{(L,4)} = \left(i\pi^{(4-2\epsilon)/2}\right)^L I_{\text{AMF}}^{(L,4)}$$
- **Renormalization and Complex-Mass Scheme (`CMS + BGF + PRTS`)**: Exact rationalized complex pole masses $\mu_W, \mu_Z$, strict analytic continuation (zero `Re`, `Im`, or `Conjugate` operations outside CKM), six-massive-flavor $\alpha(0)$ input scheme (`alpha_0_massive_6f`), Parameter-Renormalized Tadpole Scheme (`PRTS`, $\delta t^{(1,2)} = -T^{H(1,2)}$), and Background-Field Gauge quantum parameter `GaugeXi[Q]` $\in \{1, 2\}$.
- **Causal $+i0$ prescription**: `AMFlow 2.0` is invoked explicitly with `Prescription -> {1, ...}` throughout.
- **FNPY two-loop infrared normalization**: Each loop factor divides explicitly by $S_\epsilon = (4\pi e^{-\gamma_E})^\epsilon$, expanding in $a_e = e^2/(16\pi^2)$ and $a_s = g_s^2/(16\pi^2)$.
- **Acceptance thresholds**: UV/IR pole residuals and quantum-gauge shifts strictly `< 10^-70`; Gate 5 overlapping counterterm subset agreement strictly `>= 70.00` digits.

---

## 2. Gate Verification Summary (Gate 0 – Gate 5)

| Gate | Job ID (`JobRunner`) | Core Acceptance Criterion | Measured Result | Status |
|---|---|---|---|---|
| **Gate 0** Clean-Room Audit & Loading Contract | `verify-gate0-v5` + final rescan | `0` legacy model references; `0` warnings for `CTOrder=0/1/2` | `0` hits across 25 files; `0` warnings; `1,234` nonzero CT2 amplitudes | **PASS** |
| **Gate 1** 100% Official Native `CT1` Calibration | `verify-gate1-v5` | `Simplify[R1_Auto - Official_CT1] === 0` | `709/709` vertices match identically (incl. `340/340` nonzero official CT1, $A\leftrightarrow Z$ mixing, tadpoles) | **PASS** |
| **Gate 2** CMS AST & Propagator Insertion Calibration | `verify-gate2-v5` | `0` illegal `Re/Im/Conjugate`; 1st/2nd-order propagator diff `=== 0` | `0` illegal AST nodes; `Z, W, H, b, t` all vanish identically (`=== 0`) at orders 1 and 2 | **PASS** |
| **Gate 3** Zero-Integral Symbolic 2-Loop BGF Ward Identities | `verify-gate3-v8` | `A_ffbar, Z_ffbar, A_WW, Z_H_Z` vanish (`=== 0`) at orders 0/1/2 | All 4 channels vanish identically (`=== 0`) at orders 0, 1, and 2 (incl. $-\frac{1}{8}(\delta Z^{(1)})^2$ and $1\text{L}\times 1\text{L}$ cross terms) | **PASS** |
| **Gate 4.1** 1-Loop 5-Process + Tadpole ($\xi_Q=1,2$) | `verify-g4-1l-{eebb,eett,eemumu,eezh,eeww}-v15b` | Zero `.mod` edits; UV `< 10^-70` and $\xi_Q=1\leftrightarrow 2$ `< 10^-70` | 5/5 processes + tadpole pass: max UV residual `2.41e-75`, max gauge diff `4.28e-75` (bare gauge shift up to `2.14e5`) | **PASS** |
| **Gate 4.2a** 2-Loop $\mathcal{O}(\alpha^2\alpha_s)$ Zero-IR Pure UV | `verify-gate4a-2loop-v14-final` | Zero IR subtraction; $\epsilon^{-2}, \epsilon^{-1} < 10^{-70}$ | Full SM `AA, AZ, ZZ, WW` + off-shell $b$ scalar SE + off-shell $\hat{A}/\hat{Z} b\bar{b}$ pass; max residual `7.84e-72` | **PASS** |
| **Gate 4.2b** 2-Loop On-Shell Vertex FNPY IR Operator | `verify-gate4b-2loop-v14-final` | $\epsilon^{-4}\dots\epsilon^{-1} < 10^{-70}$ | $\hat{A}b\bar{b}$ and $\hat{Z}b\bar{b}$ four-order poles $\epsilon^{-4}\dots\epsilon^{-1}$ all `"0"` (`< 10^-75`) | **PASS** |
| **Gate 5** Post-Hoc Blind Cross-Check (unlocked after Gates 0–4) | `verify-gate5-final` | Overlapping subset `>= 70.00` digits; strict superset on Higgs/scalar & 3V/4V | `52/52` overlapping pole slots agree to **`85.00` digits**; Higgs/scalar CT2 `416 vs 32`; 3V/4V CT2 `44 vs 0` | **PASS** |

---

## 3. Detailed Physical Evidence by Gate

### 3.1 Gate 0: Clean-Room Audit and FeynArts/ABISS Loading Contract

- Throughout Gates 0–4, all code-generation scripts, verification drivers, and output artifacts were strictly isolated from any pre-existing historical model files. A final static scan across all **25 files** under `src/hep_agent/model_builder/`, `fixtures/model_codegen/step*.wls`, `fixtures/model_codegen/output/`, and `fixtures/model_codegen/artifacts/` confirmed **`0`** forbidden legacy references.
- Loading `SMbgfQCD_CMS_2Loop.mod` + `Lorentzbgf_2Loop.gen` inside `FeynArts 3.12 + ABISS` at `CTOrder = 0, 1, 2` produced **`0`** syntax or symbol-shadowing warnings, cleanly extracted all 7 one-/two-point channels (`H_tadpole, AA_2pt, AZ_2pt, ZZ_2pt, WW_2pt, HH_2pt, bb_2pt`), and generated `1,234` nonzero clean `CTOrder = 2` amplitudes across five benchmark reactions (`ee_bb: 238`, `ee_tt: 238`, `ee_mumu: 198`, `ee_ZH: 266`, `ee_WW: 294`).

### 3.2 Gate 1: 100% Official Native `CT1` Symbolic Calibration

- `verify-gate1-v5` compared every one-loop counterterm entry `R1_Auto` generated by the clean-room compiler against official FeynArts `SMbgf + SMQCD` native `CT1`: all **`709/709`** coupling-matrix entries satisfied `Simplify[R1_Auto - Official_CT1] === 0`, including all `340/340` nonzero one-loop counterterms, $A \leftrightarrow Z$ two-point mixing (`1/1`), and Higgs tadpoles (`2/2`).

### 3.3 Gate 2: CMS Zero-Spurious-Conjugation AST Scan and 1st/2nd-Order Propagator Calibration

- **AST scan**: Full abstract-syntax-tree inspection of `M$CouplingMatrices` and CMS renormalization definitions confirmed **`0`** illegal `Re`, `Im`, or `Conjugate` calls outside CKM matrix elements.
- **1st- and 2nd-order propagator expansion**: Expanding tree-level propagators under $\mu_V^2 \to \mu_V^2 + \delta\mu_V^{2(1)} + \delta\mu_V^{2(2)}$ and $m_f \to m_f + \delta m_f^{(1)} + \delta m_f^{(2)}$ through second order and subtracting the 2-point counterterm insertions generated by `CreateCTTopologies[1|2, 1->1]` (both iterated 1L chains and single 2L insertions) yielded exact zeros across all sectors:
  - Gauge bosons (`gauge_Z`, `gauge_W`): order-1 residual `0`, order-2 residual `0`;
  - Fermions (`fermion_b`, `fermion_t`): order-1 residual `{{0, 0}, {0, 0}}`, order-2 residual `{{0, 0}, {0, 0}}`;
  - Scalar boson (`scalar_H`): order-1 residual `0`, order-2 residual `0`.

### 3.4 Gate 3: Zero-Integral Purely Symbolic Two-Loop Renormalized BGF Ward Identities

- Without substituting numerical loop integrals, `verify-gate3-v8` expressed the CMS on-shell counterterms in terms of unevaluated symbolic self-energies $\Sigma_{T,L}^{(1,2)}(k^2)$, $\Sigma_{L,R,S}^{f(1,2)}$, and $T^{H(1,2)}$, inserted them into the two-loop renormalized background-field Green functions generated from `SMbgfQCD_CMS_2Loop.mod`, contracted external background-field momenta, and simplified symbolically:
  - `A_ffbar`: order-0 `=== 0`, order-1 `{0, 0, 0, 0, 0, 0}`, order-2 `{0, 0, 0, 0, 0, 0}`;
  - `Z_ffbar`: order-0 `=== 0`, order-1 `{0, 0, 0, 0, 0, 0}`, order-2 `{0, 0, 0, 0, 0, 0}`;
  - `A_WW`: order-0 `=== 0`, order-1 `{0, 0, 0, 0, 0}`, order-2 `{0, 0, 0, 0, 0}`;
  - `Z_H_Z`: order-0 `=== 0`, order-1 `{0, 0}`, order-2 `{0, 0}`.
- This establishes exact symbolic BGF Ward-identity consistency at two loops, including the $-\frac{1}{8}(\delta Z^{(1)})^2$ wave-function expansion term and all $1\text{L}\times 1\text{L}$ counterterm cross terms.

### 3.5 Gate 4.1: 70+ Digit One-Loop Multi-Process UV Cancellation and $\xi_Q = 1 \leftrightarrow 2$ Gauge Invariance

With `SMbgfQCD_CMS_2Loop.mod` SHA-256 locked (`7838ebe2...`, **zero file edits**) and using the Step 4A counterterm tables (`cms_2loop_ct_rules_xi1.m` and `cms_2loop_ct_rules_xi2.m`) at `working_precision = 100`, `amflow_precision_goal = 82`, and internal analytic reduction precision `wp + 110 = 210` digits, all five Scattering processes and the Higgs tadpole were verified:

- **One-loop Higgs tadpole**:
  - $\xi_Q = 1$: bare pole `807748.3343`, renormalized residuals $\epsilon^{-1} = \text{"0"}$, $\epsilon^{0} = \text{"0"}$ (`< 10^-75`);
  - $\xi_Q = 2$: bare pole `793857.4468`, renormalized residuals $\epsilon^{-1} = \text{"0"}$, $\epsilon^{0} = \text{"0"}$ (`< 10^-75`).

| Process | Job ID | Kinematics $(s, t)\ [\text{GeV}^2]$ | Diagrams `(Born / 1L / CT1)` | UV Residual ($\xi_Q=1 / 2$ EW, QCD) | Bare Gauge Shift $|\Delta\mathcal{M}_{\text{bare}}|$ | Renormalized Gauge Diff $|\Delta\mathcal{M}_{\text{ren}}(\xi_Q=2-1)|$ | Status |
|---|---|---|---|---|---|---|---|
| $e^- e^+ \to b\bar{b}$ | `verify-g4-1l-eebb-v15b` | `(6561, -956)` | `4 / 404 / 18` | `0 / 0`, QCD `0` | `67109.49` | **`0`** (`< 10^-75`) | **PASS** |
| $e^- e^+ \to t\bar{t}$ | `verify-g4-1l-eett-v15b` | `(250000, -65000)` | `4 / 404 / 18` | `0 / 0`, QCD `2.41e-75` | `213805.82` | **`4.28e-75`** (80.7-digit cancellation) | **PASS** |
| $e^- e^+ \to \mu^-\mu^+$ | `verify-g4-1l-eemumu-v15b` | `(6561, -2187)` | `4 / 370 / 18` | `0 / 0` | `18760.81` | **`0`** (`< 10^-75`) | **PASS** |
| $e^- e^+ \to Z H$ | `verify-g4-1l-eezh-v15b` | `(62500, -15000)` | `4 / 443 / 17` | `0 / 0` | `64.32` | **`0`** (`< 10^-75`) | **PASS** |
| $e^- e^+ \to W^+ W^-$ | `verify-g4-1l-eeww-v15b` | `(62500, -16000)` | `4 / 553 / 16` | `0 / 0` | `16046.98` | **`0`** (`< 10^-75`) | **PASS** |

> **Engineering Note**: Initial $\xi_Q = 2$ high-$s$ runs exhibited `10^-67 ~ 10^-47` numerical floor noise in `ee_ttbar`. Diagnostic job `verify-diag-eezh-xi2` isolated `AMFlow 2.0` master integrals (confirming full `82.00`-digit accuracy) from the analytic `A0/B0` tensor reducer in `verify_gates.wls`, tracing the precision loss to intermediate `wp + 30 = 130`-digit arithmetic in high-rank $\xi_Q = 2$ box reduction. Raising the internal reducer precision to `wp + 110 = 210` digits (with zero model/counterterm changes and zero `AMFlow 2.0` recomputations) immediately reduced all 5/5 gauge differences below `4.28e-75`.

### 3.6 Gate 4.2a: Two-Loop Mixed $\mathcal{O}(\alpha^2 \alpha_s)$ Zero-IR Pure UV Verification

Job `verify-gate4a-2loop-v14-final` (277.8 s, **zero IR subtraction**, using `cms_2loop_ct_rules_xi1.m` SHA-256 `165451ac...` and locked model SHA-256 `7838ebe2...`):

| Sector | Channel & Kinematics | Bare Pole Magnitude $(\epsilon^{-2}, \epsilon^{-1})$ | Renormalized $|\epsilon^{-2}|$ | Renormalized $|\epsilon^{-1}|$ | Finite Part $|\epsilon^{0}|$ | Status |
|---|---|---|---|---|---|---|
| **Full SM Gauge-Boson Propagator Block** | `AA` ($s = 6561\text{ GeV}^2$) | `(0, 0.3857)` | **`0`** | **`2.53e-74`** | `79.3103` | **PASS** |
| | `AZ` ($s = 6561\text{ GeV}^2$) | `(0, 0.5051)` | **`0`** | **`7.84e-72`** | `100.4287` | **PASS** |
| | `ZZ` ($s = 6561\text{ GeV}^2$) | `(41.4549, 742.8577)` | **`1.11e-73`** | **`7.14e-72`** | `61.8917` | **PASS** |
| | `WW` ($s = 6561\text{ GeV}^2$) | `(32.2159, 540.0713)` | **`1.68e-72`** | **`4.48e-72`** | `8.2403` | **PASS** |
| **Full SM Off-Shell Fermion Scalar Self-Energy** | `b -> b` ($p_{\text{off}}^2 = -100\text{ GeV}^2$) | `max = 0.2016` | **`1.41e-73`** | **`1.41e-72`** | — | **PASS** |
| **Off-Shell $\hat{V} b\bar{b}$ Vertex Block (`qed_qcd` + full SM boson CT)** | `A_bbbar` ($s=6561, p_{\text{off}}^2=-100$) | `max = 1.20e-4` | **`0`** | **`0`** | `3.782e-3` | **PASS** |
| | `Z_bbbar` ($s=6561, p_{\text{off}}^2=-100$) | `max = 3.41e-4` | **`0`** | **`1.27e-74`** | `1.139e-2` | **PASS** |

### 3.7 Gate 4.2b: Two-Loop On-Shell Final-State Vertex Block with Exact Abelianized FNPY IR Operator

Job `verify-gate4b-2loop-v14-final` (85.8 s, $s = 6561\text{ GeV}^2$, $p_3^2 = p_4^2 = m_b^2 = (209/50)^2\text{ GeV}^2$, $Q_b = -1/3$, exact abelianized `QED x QCD` $C_F Q_b^2$ sector retaining full SM bosonic BGF counterterms, explicitly divided by $S_\epsilon^L$):

| Channel | 1L EW / QCD IR Residual | $|\epsilon^{-4}|$ | $|\epsilon^{-3}|$ | $|\epsilon^{-2}|$ | $|\epsilon^{-1}|$ | Finite Part $|\epsilon^{0}|$ | Status |
|---|---|---|---|---|---|---|---|
| $\hat{A} \to b\bar{b}$ | `0` / `0` | **`0`** | **`0`** | **`0`** | **`0`** | `172.9807` | **PASS** |
| $\hat{Z} \to b\bar{b}$ | `0` / `0` | **`0`** | **`0`** | **`0`** | **`0`** | `520.7840` | **PASS** |

- All four pole orders ($\epsilon^{-4}, \epsilon^{-3}, \epsilon^{-2}, \epsilon^{-1}$) cancel strictly below `10^-75` (reported as `"0"`), simultaneously confirming the nontrivial two-loop bosonic BGF Ward identity $\delta_{\text{boson}}\Gamma^{\hat{Z}b\bar{b}} = 0$ on the chiral neutral-current vertex $\hat{Z} b\bar{b}$.

### 3.8 Gate 5: Post-Hoc Blind Cross-Check (Unlocked Only After Gates 0–4 Pass)

After Gates 0–4 and NC-1..3 passed in clean-room isolation, job `verify-gate5-final` (2.84 s) performed a read-only post-hoc comparison against a reference 1-loop/partial-2-loop BGF model:

1. **High-precision agreement on overlapping BGF counterterm subset**:
   - Across `7` overlapping physical vertex channels and **`52` nonzero pole slots** ($e^-e^+\hat{A}/\hat{Z}$ CT1, $b\bar{b}\hat{A}/\hat{Z}$ CT1+CT2, $t\bar{t}\hat{A}/\hat{Z}$ CT1+CT2, $b\bar{b}g$ CT1), the minimum matched precision was **`85.00` digits** (exceeding the `>= 70.00`-digit gate requirement with `0` failures).
2. **Two-loop counterterm coverage expansion**:
   - Total coupling entries: `731` (clean-room 2-loop model) vs. `719` (legacy partial model);
   - Nonzero two-loop (`CT2`) entries: **`499` vs. `62`** ($8.0\times$ coverage increase);
   - Higgs / scalar `CT2` entries: **`416` vs. `32`** (adds complete pure-scalar and gauge-scalar two-loop counterterms);
   - Triple/quartic gauge-boson (`3V/4V`) `CT2` entries: **`44` vs. `0`**.

---

## 4. Mandatory Adversarial Negative Controls (`NC-1` – `NC-3`)

Automated mutation tests confirm genuine physical discriminating power and rule out false positives:

| Control ID | Injected Physical Defect | Target Gates & Job IDs | Expected Outcome | Measured Quantitative Response | Verdict |
|---|---|---|---|---|---|
| **NC-1** | Wrap `dCW1/dCW2` in `Re[...]` (violating CMS analytic continuation) | Gate 2 (`verify-nc1-gate2-v5`) & Gate 4.1 (`verify-nc1-g4-1l-v15`) | Both must reject | Gate 2 flags **`474`** illegal `Re[dCW1/2]` AST nodes; Gate 4.1 `ee_bbbar` UV pole degrades to **`6.557901140718404`** (rejected at $\xi_Q=1,2$) | **Rejected as Expected (PASS)** |
| **NC-2** | Swap `dZAZ1/2 <-> dZZA1/2` | Gate 3 (`verify-nc2-gate3-v8`) | Must reject | Nonzero order-1 and order-2 symbolic Ward residuals in `A_ffbar, Z_ffbar, A_WW`; rejected immediately by Gate 3 | **Rejected as Expected (PASS)** |
| **NC-3** | Drop the second-order $-\frac{1}{8}(\delta Z^{(1)})^2$ cross term | Gate 3 (`verify-nc3-gate3-v8`) & Gate 4.2a (`verify-nc3-gate4a-v14-final`) | Both must reject | Gate 3 order-2 symbolic Ward residuals nonzero in all 4 channels; Gate 4.2a off-shell $b$ scalar self-energy jumps to `ren_eps_m2 = 4.878e-4`, `ren_eps_m1 = 4.676e-3` (+69 orders of magnitude above `1.41e-73`) | **Rejected as Expected (PASS)** |

---

## 5. Regression Suite Verification

- **AMFlow cache confinement**: All `AMFlow` `SolveIntegrals` invocations inside `step4_onshell_litered_ct.wls` isolate `AMFlow`CacheDirectory` inside `workDir`, ensuring zero scratch leakage into `fixtures/model_codegen/`.
- **Automated `pytest` contract**: `tests/test_bgf_cms_2loop_model_codegen.py` enforces all static clean-room checks, symbol contracts, mutation harnesses, and quantitative Gate 0–5 + `NC-1..3` thresholds (`6 passed, 0 failed`).
