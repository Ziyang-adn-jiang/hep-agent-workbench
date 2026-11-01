# Born physics probe

The v0 probe uses the installed ABISS/FeynArts implementation to generate the photon and Z Born diagrams for stable, on-shell `e- e+ -> t tbar` at a fixed, equal external colour. It then independently generates all nine possible top/antitop colour pairs, computes each pure-photon squared amplitude using `ABISS`'s `AmpSquare`, and adds their values. Initial spins are averaged and final spins summed. This is a real software integration check, not a simulated backend response.

The independent reference uses explicit four-dimensional Dirac matrices with metric `(+, -, -, -)`. It checks the Clifford algebra, on-shell momenta, momentum conservation, both contractions of the electron and top vector-current tensors, and the analytic photon square:

```text
|M_gamma|^2 = 2 Nc e^4 Qe^2 Qt^2 [(mt^2-t)^2+(mt^2-u)^2+2 mt^2 s]/s^2
```

The exact test point is `mt=17269/100`, `s=250000`, `cos(theta)=1/3`; the normalization is `e=1`, `Qe=-1`, `Qt=2/3`, `Nc=3`. The independent reference must equal the sum of the actual ABISS photon squares. Three diagonal colour pairs must each have one nonzero photon diagram; the six off-diagonal pairs must be zero. No colour normalization factor is fitted or multiplied into the generated result. Comparisons use exact algebra at this point; displayed numerical values have 60 digits.

## Boundaries of the test

This probe validates Born electromagnetic vector-current transversality and the photon squared-amplitude normalization. It only counts and saves the combined photon/Z Born amplitudes. It does not validate the full Z interference, axial-current/Goldstone Slavnov-Taylor identities, gauge-parameter independence of a loop amplitude, gamma5 conventions, UV renormalization, infrared subtraction, or any two-loop result. Those remain separate workflow gates. In particular a nonzero contraction of a massive axial Z current must not be treated like failure of an electromagnetic Ward identity.

## Execution contract

Use the confined, single-core agent worker. Do not directly run these fixtures against the original software installation.

- `HEP_AGENT_ROOT` is `/mnt/WG1/ziyanghuang/agent_build` on the shared server.
- `HEP_ABISS_PATH` points to the copied `vendor/Abiss/Abiss.m` inside that root.
- `HEP_PROBE_DIR` points to a fresh run directory inside that root.
- `abiss_born_probe.wls` loads the sibling `ward_probe.wls`, which only defines the independent reference function.
- Keep `HOME` and `CODEX_HOME` unchanged. Redirect temporary directories and XDG application caches inside the allowed root before starting Wolfram. Landlock rejects writes to the original home and other paths outside the root. Set OMP, MKL and OpenBLAS thread counts to one. The fixture does not call `LaunchKernels` or FeynArts `Paint`.
- A successful process prints `BORN_PROBE_PASS`, exits with code 0, and writes a `report.json` whose `passed` field is true. The report's scientific assertions are required; a zero exit code alone is not sufficient evidence.

Artifacts include generated amplitudes, the raw ABISS photon square, the evaluated square, the exact kinematics file and `report.json`. Unknown expressions or normalization mismatches fail the test; they are not silently replaced with the expected answer.

## Installed-source findings

Inspected on 2026-10-30:

- ABISS entry: `/home/ziyanghuang/ABISS/Abiss-main/Abiss.m` (the installed copy used by the previous project's scripts).
- FeynArts: `/home/ziyanghuang/ABISS/ABISS_beta-main/FeynArts-3.12/`.
- Existing process example: `/home/ziyanghuang/my_kira_project/Script_package_make/ABISS_part/abiss_auto/examples/1LTEST.abiss`.
- Required model: `SMbgfQCD_Anglerfish_Modified`, generic model `Lorentzbgf`. The QCD addendum imports `SMbgf_Anglerfish_Modified`; copy the full FeynArts Models directory. These are project-modified models, not a claim about the latest upstream distribution.
- ABISS `F[4,{3,...}]` in the old example is the bottom field. This probe explicitly uses `F[3,{3,...}]` for the top field and gives both final external legs nonzero `mt`.
- **Colour convention matters:** the old example explicitly uses the same colour symbol `o` on the two external quarks. This fixes their colour state and simplifies its Kronecker delta to one. The first real v0 probe reproduced this: its fixed-colour photon square was exactly one third of the colour-summed reference. The model declares `F[3]` indices `{Generation,Colour}` and `IndexRange[Index[Colour]]=NoUnfold[Range[3]]`; FeynArts `Analytic.m` around lines 550–560 attaches sums to unresolved `Index` objects, not arbitrary supplied symbols. The corrected probe therefore enumerates all nine external colour pairs explicitly. The failed first normalization report is retained; this discovery is not evidence that existing bbbar results have the same error, since their downstream conventions must be checked separately.
- ABISS load code around lines 218–240 can run `ln -s` to populate FeynArts Models. Loading the original package is therefore not read-only. Copy ABISS and FeynArts into `agent_build/vendor`, then patch the copied `config.m` to copied dependencies. Never patch the original files.
- The existing FeynArts Models directory contains two broken macOS absolute links (`SMbgf_VampireSquid.mod` and `Lorentzbgf_VampireSquid.gen`). Repair or replace only the copied links with the copied ABISS source files. Other valid relative model links should be preserved.
- The original `config.m` references a FormCalc installation belonging to another user, as well as specific AMFlow/SeaSyde paths. Vendor or otherwise explicitly resolve each dependency before execution. Installed older wrapper configs do not establish compatibility with newer tool versions.
- FeynArts 3.12 declares an obsolete `Discard` alias without an explicit context. On the installed newer Wolfram kernel this collides with protected ``System`Discard``. The fixture declares ``FeynArts`Discard`` before package loading, allowing the package's own alias to resolve locally; it does not unprotect or modify the Wolfram system symbol. The probe does not otherwise use this obsolete alias.
- FormCalc installs its ReadForm WSTP helper during loading even though this Born colour algebra does not call it. The default local transport stalled under the write boundary. Only the copied FormCalc was patched to use `Install[LinkLaunch[$ReadForm, LinkProtocol -> "TCPIP"]]`; the real package load then completed. This uses the documented [LinkLaunch protocol option](https://reference.wolfram.com/language/ref/LinkLaunch.html) and [Install with an existing LinkObject](https://reference.wolfram.com/language/ref/Install.html). The filesystem boundary remains enforced.

The filesystem boundary is enforced by the parent runner, not by string checks inside a Wolfram script. In particular deny writes and metadata changes outside the allowed root, and do not follow package symlinks into a writable original tree.
