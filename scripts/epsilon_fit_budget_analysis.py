#!/usr/bin/env python3
"""Local-only H14 interpolation analysis using independent analytic bubble values.

Requires mpmath (validated locally with 1.3.0); adds no server/runtime dependency.
It does not run Kira, Wolfram, AMFlow or SSH. Optional --compare-report arguments
read already-copied H14 JSON reports. With no --output, JSON is printed only.
"""
from __future__ import annotations

import argparse
from fractions import Fraction
import json
from pathlib import Path
import re
import platform
import sys

try:
    import mpmath as mp
except ImportError as exc:
    raise SystemExit("This optional local analysis requires an environment with mpmath; do not add it to the server probes.") from exc


ARCHIVED_SERVER_TRIALS = [
    # Scientific error/probe times were read from these actual reports on 2026-10-30.
    # Outer job wall times additionally include the guarded worker overhead.
    {"run": "bubble_grid_20261030_a", "samples": 12, "wp": 154, "order": 308,
     "passed": True, "job_wall_seconds": 57.7648, "probe_seconds": 57.563415,
     "error": "9.11234211535325814774814571994127988e-42"},
    {"run": "grid_budget_20261030_a_n6", "samples": 6, "wp": 80, "order": 160,
     "passed": False, "job_wall_seconds": 33.2005, "probe_seconds": 33.038774,
     "error": "1.8449135763939304147210420698e-10"},
    {"run": "grid_budget_20261030_a_n8", "samples": 8, "wp": 80, "order": 160,
     "passed": True, "job_wall_seconds": 41.5006, "probe_seconds": 41.333260,
     "error": "9.9660888589438347997428784044349472859e-21"},
    {"run": "grid_budget_20261030_b_n9", "samples": 9, "wp": 80, "order": 160,
     "passed": True, "job_wall_seconds": 45.4440, "probe_seconds": 45.223951,
     "error": "1.075572166420463150522498154956488e-25"},
    {"run": "grid_budget_20261030_b_n12", "samples": 12, "wp": 80, "order": 160,
     "passed": True, "job_wall_seconds": 56.8599, "probe_seconds": 56.637626,
     "error": "9.12153783450206508780494406043223098e-42"},
    {"run": "grid_budget_20261030_c_n9", "samples": 9, "wp": 154, "order": 308,
     "passed": True, "job_wall_seconds": 45.3637, "probe_seconds": 45.207905,
     "error": "1.075572166420463150522497472973163e-25"},
]


def selected_indices(count: int) -> list[int]:
    # Exactly reproduces Round[Subdivide[1,12,count-1]], including ties-to-even.
    return [round(Fraction(1) + Fraction(11 * k, count - 1)) for k in range(count)]


def number(value) -> str:
    return mp.nstr(value, 18)


def wolfram_real(text: str):
    return mp.mpf(re.sub(r"`[0-9.]+", "", text).replace("*^", "e"))


def norm_inf(matrix):
    return max(sum(abs(matrix[i, j]) for j in range(matrix.cols)) for i in range(matrix.rows))


def elementary(values, degree: int):
    coeff = [mp.mpf(1)] + [mp.mpf(0)] * degree
    for value in values:
        for j in range(degree, 0, -1):
            coeff[j] += value * coeff[j - 1]
    return coeff[degree]


def tadpole_series(order: int, mu):
    # epsilon*T = mu*exp(log Gamma(1+epsilon)-log(1-epsilon)-epsilon*log(mu)).
    logarithm = [mp.mpf(0), 1 - mp.euler - mp.log(mu)]
    logarithm.extend((1 + (-1) ** k * mp.zeta(k)) / k for k in range(2, order + 1))
    series = [mp.mpf(1)]
    for n in range(1, order + 1):
        series.append(sum(k * logarithm[k] * series[n - k] for k in range(1, n + 1)) / n)
    return [mu * coefficient for coefficient in series]


def analytic_grid(epsilon_values):
    gamma_coeff = [mp.mpf(1), -mp.euler,
                   mp.euler ** 2 / 2 + mp.pi ** 2 / 12,
                   -mp.euler ** 3 / 6 - mp.euler * mp.pi ** 2 / 12 - mp.zeta(3) / 3]
    data = []
    for mu in [mp.mpf(1), mp.mpf(6) / 5, mp.mpf(7) / 5]:
        truth_t = tadpole_series(3, mu)
        raw_t = [mp.gamma(1 + e) * mu ** (1 - e) / (e * (1 - e)) for e in epsilon_values]
        for s in [-1, -2, -3]:
            moments = [mp.mpf(1)] + [mp.quad(
                lambda z, n=n: mp.log(mu - s * z * (1 - z)) ** n, [0, 1]
            ) for n in [1, 2, 3]]
            truth_b = [sum(gamma_coeff[k] * (-1) ** (n - k) * moments[n - k] /
                           mp.factorial(n - k) for k in range(n + 1)) for n in range(4)]
            # Direct closed form of the Feynman-parameter integral in the Euclidean domain.
            raw_b = [mp.gamma(e) * mu ** (-e) * mp.hyp2f1(e, 1, mp.mpf(3) / 2,
                     mp.mpf(s) / (4 * mu)) for e in epsilon_values]
            data.append({"s": s, "mu": mu, "raw": [raw_t, raw_b], "truth": [truth_t, truth_b]})
    return data


def analyze(count: int, all_epsilon, grid) -> dict:
    indices = selected_indices(count)
    epsilon = [all_epsilon[i - 1] for i in indices]
    scale = epsilon[0]
    matrix = mp.matrix([[(e / scale) ** n for n in range(count)] for e in epsilon])
    inverse = matrix ** -1
    condition = norm_inf(matrix) * norm_inf(inverse)
    rows = []
    amplifications = []
    seed_tadpole_amplification = None
    for point in grid:
        for master, raw_all, truths in zip(["T", "B"], point["raw"], point["truth"]):
            raw = [raw_all[i - 1] for i in indices]
            fitted = inverse * mp.matrix([e * e * v for e, v in zip(epsilon, raw)])
            for offset, power in enumerate([-1, 0, 1, 2]):
                j = power + 2
                truth = truths[offset]
                estimate = fitted[j] / scale ** j
                error = abs(estimate - truth) / max(1, abs(truth))
                rows.append({"error_value": error, "master": master, "s": point["s"],
                             "mu": number(point["mu"]), "epsilon_power": power})
            amplification = sum(abs(inverse[4, i] * epsilon[i] ** 2 * raw[i] / scale ** 4)
                                for i in range(count)) / max(1, abs(truths[3]))
            amplifications.append(amplification)
            if master == "T" and point["s"] == -1 and point["mu"] == 1:
                seed_tadpole_amplification = amplification
    worst = max(rows, key=lambda item: item["error_value"])
    seed_leading_error = abs(tadpole_series(count - 1, mp.mpf(1))[count - 1] *
                             elementary(epsilon, count - 4))
    return {
        "sample_count": count, "source_sample_indices": indices,
        "epsilon_samples": [number(e) for e in epsilon],
        "maximum_coefficient_normalized_error": number(worst["error_value"]),
        "worst_location": {k: v for k, v in worst.items() if k != "error_value"},
        "passes_fixed_1e_minus20_coefficient_threshold": bool(worst["error_value"] < mp.mpf("1e-20")),
        "log10_scaled_vandermonde_condition_inf": number(mp.log10(condition)),
        "log10_seed_tadpole_relative_input_to_c2_error_amplification": number(mp.log10(seed_tadpole_amplification)),
        "log10_grid_max_relative_input_to_c2_error_amplification": number(mp.log10(max(amplifications))),
        "leading_seed_tadpole_c2_truncation_estimate": number(seed_leading_error),
        "per_power_maximum_errors": {str(power): number(max(row["error_value"] for row in rows
                                                   if row["epsilon_power"] == power)) for power in [-1, 0, 1, 2]},
    }


def compare(path: Path, analyses: dict[int, dict]) -> dict:
    report = json.loads(path.read_text())
    mathematics = report.get("mathematical_evidence") or report.get("mathematical_report")
    if not mathematics:
        raise ValueError(f"No mathematical report found in {path}")
    count = mathematics["epsilon_sample_count"]
    observed = max(wolfram_real(point["max_coefficient_normalized_error"])
                   for point in mathematics["point_reports"])
    predicted = mp.mpf(analyses[count]["maximum_coefficient_normalized_error"])
    return {"report": str(path), "sample_count": count, "observed_passed": report.get("passed"),
            "observed_maximum_error": number(observed), "analytic_interpolation_prediction": number(predicted),
            "observed_to_predicted_ratio": number(observed / predicted),
            "relative_difference": number(abs(observed - predicted) / predicted)}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dps", type=int, default=110)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--compare-report", type=Path, action="append", default=[])
    args = parser.parse_args()
    if args.dps < 90:
        parser.error("Use at least 90 digits to resolve the twelve-sample cancellation.")
    mp.mp.dps = args.dps
    epsilon = [mp.mpf(100 + i) / 31622700 for i in range(1, 13)]
    grid = analytic_grid(epsilon)
    analyses = {count: analyze(count, epsilon, grid) for count in [6, 8, 9, 12]}
    report = {
        "scope": "local analytic-input reproduction of H14 epsilon interpolation truncation and conditioning",
        "mpmath_version": mp.__version__, "working_decimal_digits": args.dps,
        "runtime": {"python_executable": sys.executable,
                    "python_version": platform.python_version(),
                    "mpmath_module_path": mp.__file__, "argv": sys.argv},
        "raw_inputs": "Gamma and hypergeometric functions evaluated directly; no DE solver outputs used",
        "coefficient_references": "Gamma-series coefficients and independent logarithmic parameter-integral moments",
        "sample_source": "H4: epsilon_i=(100+i)/31622700 for i=1,...,12",
        "fit": "degree N-1 polynomial interpolation of epsilon^2 I at scaled nodes epsilon/epsilon_1",
        "results": list(analyses.values()),
        "archived_server_comparisons": [dict(trial,
            report_path="/mnt/WG1/ziyanghuang/agent_build/runs/" + trial["run"] + "/grid/report.json",
            analytic_interpolation_prediction=analyses[trial["samples"]]["maximum_coefficient_normalized_error"],
            observed_to_predicted_ratio=number(mp.mpf(trial["error"]) /
                mp.mpf(analyses[trial["samples"]]["maximum_coefficient_normalized_error"])))
            for trial in ARCHIVED_SERVER_TRIALS],
        "bounded_recommendation": {
            "optional_grid_arguments": ["--samples", "9"],
            "working_precision_and_order": "inherit the unchanged H4 seed settings (154/308)",
            "default_baseline_unchanged": True,
            "observed_wall_time_reduction_percent": 100 * (1 - 45.3637 / 57.7648),
            "observed_speedup_factor": 57.7648 / 45.3637,
            "scope": "only this already-validated one-loop Euclidean grid experiment",
        },
        "observed_report_comparisons": [compare(path, analyses) for path in args.compare_report],
        "limitations": [
            "This analysis does not include numerical transport error; matching observed residuals identifies truncation dominance.",
            "Noise amplification is a worst-case linear bound, not a prediction for correlated DE truncation errors.",
            "The source absolute boundary was generated at all twelve high-precision samples; that generation cost was not reduced.",
            "The conclusions are specific to this bubble family, epsilon spacing and grid, not a universal production policy.",
        ],
    }
    content = json.dumps(report, indent=2) + "\n"
    if args.output:
        args.output.write_text(content)
        print(json.dumps({"output": str(args.output), "sample_counts": [6, 8, 9, 12]}))
    else:
        print(content, end="")


if __name__ == "__main__":
    main()
