"""Explicit four-dimensional spinors and FormCalc Dirac-chain evaluation.

Negative projector codes antisymmetrize only the gamma product, with 1/n!.
This convention is stated in the official FormCalc 9 manual and independently
tested against the installed FORM HelicityME implementation.
"""
from __future__ import annotations
from functools import lru_cache
import itertools
import math

import mpmath as mp


class Spinors:
    def __init__(self, s="6561", t="-956", mass="4.18"):
        self.s, self.t, self.mass = map(mp.mpf, (s, t, mass))
        self.eye = mp.eye(4)
        self.metric = [1, -1, -1, -1]
        self.sigma = [mp.matrix([[0, 1], [1, 0]]), mp.matrix([[0, -mp.j], [mp.j, 0]]), mp.diag([1, -1])]
        self.gamma = [mp.diag([1, 1, -1, -1])]
        for sigma in self.sigma:
            matrix = mp.zeros(4)
            for i in range(2):
                for j in range(2):
                    matrix[i, j+2], matrix[i+2, j] = sigma[i,j], -sigma[i,j]
            self.gamma.append(matrix)
        self.gamma5 = mp.j*self.gamma[0]*self.gamma[1]*self.gamma[2]*self.gamma[3]
        self.projector = {1: self.eye, 5: self.gamma5, 6: (self.eye+self.gamma5)/2, 7: (self.eye-self.gamma5)/2}
        energy = mp.sqrt(self.s)/2
        momentum = mp.sqrt(energy**2-self.mass**2)
        self.cos_theta = (self.t-self.mass**2+self.s/2)/(mp.sqrt(self.s)*momentum)
        sin_theta = mp.sqrt(1-self.cos_theta**2)
        self.momenta = [[energy,0,0,energy], [energy,0,0,-energy],
                        [energy,momentum*sin_theta,0,momentum*self.cos_theta],
                        [energy,-momentum*sin_theta,0,-momentum*self.cos_theta]]
        self.states = []
        for p, mass, anti in zip(self.momenta, [0,0,self.mass,self.mass], [False,True,False,True]):
            self.states.append({h:self.spinor(p,mass,h,anti) for h in (-1,1)})
        self.helicities = list(itertools.product((-1,1),repeat=4))

    def slash(self, p):
        return sum((self.metric[i]*p[i]*self.gamma[i] for i in range(4)),mp.zeros(4))

    def spinor(self,p,mass,helicity,anti):
        momentum=mp.sqrt(sum(x*x for x in p[1:]));theta=mp.acos(p[3]/momentum);phi=mp.atan2(p[2],p[1])
        h=-helicity if anti else helicity
        chi=(mp.matrix([mp.cos(theta/2),mp.exp(mp.j*phi)*mp.sin(theta/2)]) if h==1
             else mp.matrix([-mp.exp(-mp.j*phi)*mp.sin(theta/2),mp.cos(theta/2)]))
        sigma_p=sum((p[i+1]*self.sigma[i] for i in range(3)),mp.zeros(2))
        small=sigma_p*chi/(p[0]+mass)
        return mp.sqrt(p[0]+mass)*mp.matrix(list(small)+list(chi) if anti else list(chi)+list(small))

    def bar(self, v):
        return v.H*self.gamma[0]

    @lru_cache(maxsize=None)
    def chain_matrix(self, projector, antisymmetrized, operators):
        matrices=[self.gamma[index] if kind=='lorentz' else self.slash(self.momenta[index-1]) for kind,index in operators]
        def product(order):
            result=self.eye
            for i in order:result=result*matrices[i]
            return result
        if antisymmetrized:
            result=mp.zeros(4)
            for permutation in itertools.permutations(range(len(matrices))):
                parity=sum(permutation[i]>permutation[j] for i in range(len(permutation)) for j in range(i+1,len(permutation)))
                result+=(-1 if parity%2 else 1)*product(permutation)
            result/=math.factorial(len(matrices))
        else:result=product(range(len(matrices)))
        return self.projector[projector]*result

    @lru_cache(maxsize=None)
    def bilinear(self,left,right,hleft,hright,projector,antisymmetrized,operators):
        matrix=self.chain_matrix(projector,antisymmetrized,operators)
        return (self.bar(self.states[left-1][hleft])*matrix*self.states[right-1][hright])[0]

    def evaluate_basis(self, record, helicities):
        chains=record['chains']
        if len(chains)!=2:raise ValueError('Expected two external fermion chains')
        lorentz=sorted({op['index'] for c in chains for op in c['operators'] if op['kind']=='lorentz'})
        for index in lorentz:
            if sum(op['kind']=='lorentz' and op['index']==index for c in chains for op in c['operators'])!=2:
                raise ValueError('Every Lorentz index must occur exactly twice')
        total=mp.mpc(0)
        for components in itertools.product(range(4),repeat=len(lorentz)):
            assignment=dict(zip(lorentz,components));term=mp.mpf(math.prod(self.metric[i] for i in components))
            for chain in chains:
                operators=tuple((op['kind'],assignment[op['index']] if op['kind']=='lorentz' else op['index']) for op in chain['operators'])
                term*=self.bilinear(chain['left'],chain['right'],helicities[chain['left']-1],helicities[chain['right']-1],chain['projector'],chain['antisymmetrized'],operators)
            total+=term
        return total

    def evaluate_all(self,records):
        return {r['basis']:[self.evaluate_basis(r,h) for h in self.helicities] for r in records}
