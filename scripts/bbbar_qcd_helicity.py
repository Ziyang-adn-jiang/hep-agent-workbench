#!/usr/bin/env python3
"""Contract the independently calculated QCD form factors with explicit spinors.

The phase convention is recorded in the output. This script compares spin sums
against the original ABISS Born and the independently assembled finite
interference; neither reference is used to adjust the amplitudes.
"""
from __future__ import annotations

import argparse
import itertools
import json
from pathlib import Path
import re
import time

import mpmath as mp


def number(text):
    return mp.mpf(re.sub(r"`{1,2}[^*]*", "", str(text)).replace("*^", "e"))


def complex_number(value):
    return mp.mpc(number(value["real"]), number(value["imaginary"]))


def saved(value):
    return {"real": mp.nstr(mp.re(value), 40), "imaginary": mp.nstr(mp.im(value), 40)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--baseline", type=Path, help="Actual archived-sector baseline report")
    parser.add_argument("--combined", type=Path, help="Actual independent complete-interference report")
    args = parser.parse_args()
    start = time.monotonic()
    root = args.root.resolve(strict=True)
    output = args.output.resolve()
    output.relative_to(root)
    output.mkdir(parents=True, exist_ok=False)
    source = json.loads(args.source.read_text())
    if source.get("passed") is not True:
        raise ValueError("Form-factor source has not passed its numerical checks")
    mp.mp.dps = 80
    eye2, eye4 = mp.eye(2), mp.eye(4)
    sigmas = [mp.matrix([[0, 1], [1, 0]]),
              mp.matrix([[0, -mp.j], [mp.j, 0]]),
              mp.matrix([[1, 0], [0, -1]])]
    gamma0 = mp.diag([1, 1, -1, -1])
    gammas = [gamma0]
    for sigma in sigmas:
        matrix = mp.zeros(4)
        for i in range(2):
            for j in range(2):
                matrix[i, j + 2] = sigma[i, j]
                matrix[i + 2, j] = -sigma[i, j]
        gammas.append(matrix)
    gamma5 = mp.j * gammas[0] * gammas[1] * gammas[2] * gammas[3]
    projectors = [(eye4 + gamma5) / 2, (eye4 - gamma5) / 2]
    metric = [1, -1, -1, -1]

    def slash(p):
        return sum((metric[i] * p[i] * gammas[i] for i in range(4)), mp.zeros(4))

    def bar(spinor):
        return spinor.H * gamma0

    def spinor(p, mass, helicity, antiparticle=False):
        momentum = mp.sqrt(sum(x*x for x in p[1:]))
        theta = mp.acos(p[3] / momentum)
        phi = mp.atan2(p[2], p[1])
        h = -helicity if antiparticle else helicity
        chi = (mp.matrix([mp.cos(theta/2), mp.exp(mp.j*phi)*mp.sin(theta/2)]) if h == 1
               else mp.matrix([-mp.exp(-mp.j*phi)*mp.sin(theta/2), mp.cos(theta/2)]))
        sigma_p = sum((p[i+1] * sigmas[i] for i in range(3)), mp.zeros(2))
        lower = sigma_p * chi / (p[0] + mass)
        upper, lower = (lower, chi) if antiparticle else (chi, lower)
        return mp.sqrt(p[0] + mass) * mp.matrix(list(upper) + list(lower))

    checks = []
    def check(name, error, tolerance="1e-60"):
        checks.append({"name": name, "passed": bool(error < mp.mpf(tolerance)),
                       "absolute_error": mp.nstr(error, 30), "threshold": tolerance})

    for i in range(4):
        for j in range(4):
            check(f"Clifford algebra {i}{j}", mp.norm(gammas[i]*gammas[j] + gammas[j]*gammas[i]
                                                     - (2*metric[i]*eye4 if i == j else mp.zeros(4))))
    s, t, mass = mp.mpf(6561), mp.mpf(-956), mp.mpf(209)/50
    energy = mp.sqrt(s)/2
    momentum = mp.sqrt(energy**2 - mass**2)
    cos_theta = (t - mass**2 + s/2) / (mp.sqrt(s)*momentum)
    sin_theta = mp.sqrt(1-cos_theta**2)
    momenta = [[energy, 0, 0, energy], [energy, 0, 0, -energy],
               [energy, momentum*sin_theta, 0, momentum*cos_theta],
               [energy, -momentum*sin_theta, 0, -momentum*cos_theta]]
    masses, antiparticles = [0, 0, mass, mass], [False, True, False, True]
    states = []
    for n, (p, m, anti) in enumerate(zip(momenta, masses, antiparticles), 1):
        pair = {h: spinor(p, m, h, anti) for h in [-1, 1]}
        states.append(pair)
        for h, v in pair.items():
            check(f"Dirac equation leg {n} helicity {h}", mp.norm((slash(p) + (m if anti else -m)*eye4)*v))
        completeness = sum((v*bar(v) for v in pair.values()), mp.zeros(4))
        check(f"Spin completeness leg {n}", mp.norm(completeness - slash(p) - (-m if anti else m)*eye4))
    check("Exact requested momentum transfer", abs(sum(metric[i]*(momenta[0][i]-momenta[2][i])**2 for i in range(4))-t))
    coefficients = source["form_factors"]
    if [row["basis"] for row in coefficients] != [f"ffB{i}" for i in range(1, 9)]:
        raise ValueError("This adapter requires the explicit documented eight-structure QCD basis")
    born_coeff = [complex_number(row["born"]) for row in coefficients]
    finite_coeff = [complex_number(row["finite"]) for row in coefficients]
    amplitudes = []
    born_sum, interference = mp.mpf(0), mp.mpc(0)
    for helicities in itertools.product([-1, 1], repeat=4):
        u1, v2, u3, v4 = [states[i][h] for i, h in enumerate(helicities)]
        electron = [[(bar(v2)*p*g*u1)[0] for g in gammas] for p in projectors]
        bottom = [[(bar(u3)*p*g*v4)[0] for g in gammas] for p in projectors]
        basis = [sum(metric[k]*electron[e][k]*bottom[b][k] for k in range(4))
                 for e, b in [(0,0), (0,1), (1,0), (1,1)]]
        basis += [(bar(u3)*projectors[b]*v4)[0] * (bar(v2)*projectors[e]*slash(momenta[2])*u1)[0]
                  for e, b in [(0,0), (0,1), (1,0), (1,1)]]
        born = sum(c*b for c,b in zip(born_coeff, basis))
        finite = sum(c*b for c,b in zip(finite_coeff, basis))
        born_sum += abs(born)**2/4
        interference += finite*mp.conj(born)/4
        amplitudes.append({"helicities": list(helicities), "born_over_EL2": saved(born),
                           "qcd_finite_over_EL2_GS2": saved(finite)})
    baseline = json.loads((args.baseline or root/"experiments/bbbar_v1_20261031/baseline_b/report.json").read_text())
    born_sector = next(row for row in baseline["result_summary"]["sector_laurent_coefficients"] if row["channel"] == "Born")
    born_reference = complex_number(next(row["constant"] for row in born_sector["coefficients"] if row["epsilon_power"] == 0))
    combined = json.loads((args.combined or root/"experiments/bbbar_v1_20261031/combined_b/report.json").read_text())
    interference_reference = complex_number(combined["result_summary"]["QCD"]["finite"]["constant"])
    check("Independent ABISS Born spin sum", abs(born_sum-born_reference)/max(1,abs(born_reference)), "1e-20")
    check("Independent finite QCD Born interference", abs(interference-interference_reference)/max(1,abs(interference_reference)), "1e-20")
    report = {"passed": all(row["passed"] for row in checks), "checks": checks,
              "process": "e- e+ -> b bbar", "point": {"s_GeV2": "6561", "t_GeV2": "-956", "mb_GeV": "4.18", "mu_GeV": "1", "cos_theta": mp.nstr(cos_theta,40)},
              "basis": "ffB1..4=(vbar2 P_e gamma^mu u1)(ubar3 P_b gamma_mu v4); ffB5..8=(ubar3 P_b v4)(vbar2 P_e slash(p3) u1); (e,b)=(+,+),(+,-),(-,+),(-,-)",
              "spinor_convention": "Dirac representation, metric +---; chi+=(cos(theta/2),exp(i phi)sin(theta/2)), chi-=(-exp(-i phi)sin(theta/2),cos(theta/2)); u=sqrt(E+m)(chi_h,sigma.p chi_h/(E+m)); v=sqrt(E+m)(sigma.p chi_-h/(E+m),chi_-h). helicity list=(e-,e+,b,bbar), labels twice physical helicity.",
              "normalization": "Fixed external colour; no Nc. Amplitudes have no spin average. Spin-sum comparisons average initial spins by 1/4. Ordered interference, no 2Re. Minimal Laurent pole IR subtraction.",
              "couplings": "Born EL^2; QCD finite EL^2 GS^2", "EW_amplitude_included": False,
              "scientific_acceptance": False, "source": str(args.source), "source_decimal_digits": 40,
              "helicity_amplitudes": amplitudes, "born_spin_average": saved(born_sum),
              "ordered_interference": saved(interference), "reference_interference": saved(interference_reference),
              "elapsed_seconds": time.monotonic()-start}
    (output/"report.json").write_text(json.dumps(report, indent=2)+"\n")
    print(json.dumps({"passed": report["passed"], "checks": len(checks), "failed": [r["name"] for r in checks if not r["passed"]], "report": str(output/"report.json")}))
    return 0 if report["passed"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
