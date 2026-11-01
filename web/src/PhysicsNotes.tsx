import { useState, type ReactNode } from 'react';
import { MathFormula, SourceCode } from './NotebookMath';
import { physicsCode } from './physicsCode';
import evidence from './physicsEvidence.json';
import abissAudit from './abissAudit.json';
import type { RunDossier } from './RunDossier';

type Evidence = (id: string) => void;
type Props = { data: RunDossier; onEvidence: Evidence };
function Note({ title, children }: { title: string; children: ReactNode }) { return <aside className="physics-explanation"><strong>{title}</strong><div>{children}</div></aside>; }
function KeyCode({ id, children, data, onEvidence }: Props & { id: keyof typeof physicsCode; children: ReactNode }) {
  const fragment = physicsCode[id], full = data.snippets.find(s => s.id === fragment.source)!;
  return <div className="physics-implementation"><SourceCode code={fragment.code} compact /><div className="code-commentary">{children}</div><details className="note-details full-code"><summary>展开这一步的完整代码与来源</summary><SourceCode {...full}/><button className="note-action" onClick={() => onEvidence(`code-${full.id}`)}>打开完整源文件 ↗</button></details></div>;
}
function Links({ items, onEvidence }: { items: [string, string][]; onEvidence: Evidence }) { return <div className="note-evidence-links">{items.map(([id, label]) => <button key={id} onClick={() => onEvidence(id)}>{label} ↗</button>)}</div>; }
export function RunScope({ data, onEvidence }: Props) {
  return <div className="physics-scope">
    <p>计算标准模型背景场方法下的 <strong>e⁻e⁺ → bb̄ 一圈虚振幅</strong>。以光子与 Z 交换的 Born 振幅为基准，分别求 QCD 和电弱修正；加入场、参数及一点函数反项后，按指定的红外减除方案定义有限余项。</p>
    <MathFormula tex={String.raw`\mathcal M(h)=\mathcal M^{(0)}(h)+\mathcal M_{\mathrm{QCD}}^{(1)}(h)+\mathcal M_{\mathrm{EW}}^{(1)}(h)`}/>
    <MathFormula tex={String.raw`h=(h_{e^-},h_{e^+},h_b,h_{\bar b}),\qquad h_i=\pm\tfrac12,\qquad \mathcal M_h\equiv\mathcal M(h)`}/>
    <p>h 表示按 e⁻、e⁺、b、b̄ 顺序排列的四个外态螺旋度。下文把它简写成振幅的下标，表示选定一组外态；它不是 Lorentz 指标，也不表示隐含求和。四个二态自旋共有 16 种组合，其中振幅可以为零。</p>
    <p>本页给出固定外态色的 16 组螺旋度系数，以及与 Born 的干涉。振幅中保留电磁、强耦合和强子真空极化输入的依赖；目标数值精度为 15 位。</p>
    <div className="physics-setting-grid"><div><h3>外态与运动学</h3><MathFormula tex={String.raw`p_1+p_2=p_3+p_4,\quad p_1^2=p_2^2=0,\quad p_3^2=p_4^2=m_b^2`}/><MathFormula tex={String.raw`s=(p_1+p_2)^2,\quad t=(p_1-p_3)^2,\quad u=2m_b^2-s-t`}/><p>电子外态及开放电子线采用无质量近似；底夸克稳定在壳。内部闭合电子环保留电子质量，具体处理在第三节展开。</p></div><div><h3>正规化与重整化</h3><MathFormula tex={String.raw`d=4-2\epsilon,\qquad \xi_Q=1,\qquad c_W=\frac{M_W}{M_Z},\quad s_W^2=1-c_W^2`}/><p>采用既有在壳重整化常数并作复质量解析延拓。Higgs 一点函数与局域反项显式相消（PRTS）；红外减除采用 minimal Laurent poles。CKM 矩阵取单位矩阵。</p></div></div>
    <h3 className="dossier-subtitle">本次计算的组成</h3>
    <div className="physics-contribution-list"><p><strong>Born 与裸圈振幅</strong>γ/Z 树图；电子与底夸克顶点、中性传播子自能及混合、盒图和一点函数插入。</p><p><strong>重整化</strong>外部费米子场反项、Born 参数变分，以及完整 Higgs 一点函数的抵消。</p><p><strong>验证与有限结果</strong>分别检验背景场恒等式、UV 抵消与 IR 因子化，最后比较逐外态装配和独立的 Born 干涉。</p></div>
    <details className="note-details"><summary>查看全部质量、耦合与精度约定</summary><div className="dossier-table-scroll"><table className="dossier-table parameter-table"><tbody>
      <tr><th>闭合轻子环</th><td>mₑ = 0.000510998，mμ = 0.10566，mτ = 1.77686 GeV</td></tr>
      <tr><th>其他实质量</th><td>mₜ = 172.69，M_H = 125.25 GeV；mᵤ = m𝒹 = mₛ = m𝒸 = 0</td></tr>
      <tr><th>复质量 M_W</th><td>约 80.3647543734 − 1.04191242358 i GeV</td></tr>
      <tr><th>复质量 M_Z</th><td>约 91.1620296742 − 1.24703330906 i GeV</td></tr>
      <tr><th>耦合与颜色</th><td>e、gₛ 与 H = Δαₕₐ𝒹⁽⁵⁾/α 保留为参数；固定外态色。仅在干涉中做初态自旋平均。</td></tr>
      <tr><th>数值判据</th><td>目标 15 位；报告使用的缩放残差门槛为 10⁻²⁰。复质量计算使用原始有理数输入，以上小数仅用于阅读。</td></tr>
    </tbody></table></div><Links items={[[ 'run-input','精确参数'],['scope-clarification','约定说明']]} onEvidence={onEvidence}/></details>
    <Note title="现有结果来自两条明确不同的计算路线"><p>Born 干涉的参考结果来自原 ABISS 路线；16 个逐外态振幅来自后来单独生成的 FeynArts / FormCalc 支路。当时为获得未与 Born 收缩的结构系数，另加了这条支路。这不意味着 ABISS 不能生成原始振幅，也不意味着整轮已由 ABISS 统一生成。</p><MathFormula tex={String.raw`\mathcal V=\frac14\sum_h\mathcal M_h^{(1)}\mathcal M_h^{(0)*}\quad\text{只给出 Born 投影，不能还原每个 }\mathcal M_h^{(1)}`}/><p>后续统一流程应在 ABISS 的原始振幅处保存同一份图集，再按所需输出进行投影。当前页面保留已执行支路的真实来源；统一生成后的完整一圈对照尚未完成。</p></Note>
    <details className="note-details"><summary>γ₅：各路线采用什么，比较证明了什么？</summary><p>原 ABISS 干涉参考使用 Kreimer 约定。螺旋度支路调用 FormCalc 的 d 维代数，使用其 <code>Gamma5Test=False</code>、<code>ToEps=False</code> 默认设置；“保留 d 维”本身不等于采用同一个 γ₅ 方案。</p><p>实际闭合迹只涉及一点与两点函数。已保存的检查处理了这个范围内的奇 γ₅ 积分，没有执行完整系数的方案转换。Born 干涉相符也不能单独验证与 Born 正交的有限分量。</p><Links items={[[ 'gamma5-scope','实际闭合迹的检查范围']]} onEvidence={onEvidence}/></details>
    <p className="note-scope">这里计算固定点的有限虚余项。主积分及有限重整化常数使用已有同点材料；实辐射、初态共线处理和可观测截面不在本次结果中。</p>
  </div>;
}

export function ExecutedSteps(props: Props) {
  const { onEvidence } = props;
  return <div className="physics-method">
    <p className="section-lead">每一步先给出物理定义，再对应到实际代码。下面区分原生 ABISS 输入、已执行的螺旋度支路和新完成的接口对照；它们不混作同一次计算。</p>
    <article className="physics-chapter"><header><span>3.1</span><h3>图的选择与电子质量近似</h3></header>
      <h4>把电弱圈图与外态重整化分开处理</h4>
      <p>电弱裸图包含顶点、自能与混合、盒图和一点函数插入。生成时不显式插入外腿自能拓扑；与外态有关的场重整化项随后单独加入。这个选择只确定各项如何组织，外腿效应仍需在最终重整化振幅中计入。</p>
      <MathFormula tex={String.raw`\mathcal M^{(1)}_{\mathrm{ren}}=\mathcal M^{(1)}_{\mathrm{bare}}+\delta\mathcal M_{\mathrm{field}}+\delta\mathcal M_{\mathrm{par}}+\Delta\mathcal M_{\mathrm{tad}}`}/>
      <KeyCode {...props} id="topology"><p><code>WFCorrections</code> 是 FeynArts 的外腿自能拓扑类别。该行只从此批裸图中排除它们；场反项的构造在 3.3 节说明。</p></KeyCode>
      <p>同一批图只生成电弱贡献，因此排除胶子及其对应鬼场。夸克环仍保留，QCD 底夸克顶点及其反项由独立计算加入。</p>
      <KeyCode {...props} id="ew"><p>本模型中 <code>V[5]</code> 表示胶子，<code>U[5]</code> 表示相应鬼场；这里没有排除夸克。</p></KeyCode>
      <h4>外部无质量条件首先写在 ABISS 的运动学文件中</h4>
      <p>本过程应在 <code>input/kinematics.m</code> 中统一定义外部标量积，再由 ABISS 的 <code>ImportInput</code> 读入。电子、正电子的外动量在壳条件是 p₁² = p₂² = 0；这与底夸克质量、s、t、u 的定义属于同一份运动学输入。</p>
      <MathFormula tex={String.raw`p_1^2=p_2^2=0,\quad p_3^2=p_4^2=m_b^2,\quad s+t+u=2m_b^2`}/>
      <SourceCode code={abissAudit.kinematics.code} compact/>
      <p className="code-commentary">这是原有 ABISS 输入文件中的完整运动学规则。当前输入适配器已把 bb̄ 与 tt̄ 的这组规则抽成一个函数，由末态质量生成同一格式的文件；外部条件不再在各脚本中分别抄写。</p>
      <h4>团队原生代码按贡献区分零质量规则</h4>
      <p>原生 gA／gW／gZ 脚本将运动学文件与零质量规则一起交给 ABISS。这里不增加修改外部旋量的共用函数；<code>SetZeroMassParticles</code> 在原生干涉运算中执行指定的质量替换。</p>
      <SourceCode code={'zeroMass = {mu -> 0, md -> 0, mc -> 0, ms -> 0, me -> 0};\nSetZeroMassParticles[zeroMass];'} compact/>
      <p className="code-commentary">这是原生 gZ 生成脚本中的设置。它属于该贡献的定义，不能不加区分地套用于需要保留闭合电子质量的另一部门。</p>
      <p>团队处理闭合电子环时采用另一份贡献配置：外部轻子用第二代标签，令 mμ → 0；闭合电子仍使用第一代标签并保留 mₑ。无质量极限下外部轻子的电弱量子数相同，而两种质量符号可以分别控制。这份配置还同时指定图和顶点选择。</p>
      <MathFormula tex={String.raw`p_1^2=p_2^2=0,\qquad m_{\ell,\mathrm{external}}=m_\mu\to0,\qquad S_e(k)=\frac{i(\not k+m_e)}{k^2-m_e^2+i0}`}/>
      <Note title="原生输入以整份贡献配置为单位"><p>过程、图选择、零质量规则、运动学与干涉投影一起保存。先前展示的 <code>HepMasslessIncomingElectrons</code> 是我们额外编写的接口实验，不是团队实际生产步骤；它已从这里的原生路线中移除。新入口不以整张图是否含闭合迹来猜测质量策略。</p><details className="note-details"><summary>查看原团队的代码位置</summary><p>gZ：<code>/mnt/WG1/j.fagnoni/2L_Tran_g_Z/00_generate_amplitudes.wl</code>，zeroMass 和 SetZeroMassParticles；闭合电子部门：<code>/mnt/WG1/j.fagnoni/EW_QCD_BFM_WORK/NNLO/factorizable/se1L+vtx1L_vtx1L/VV+eeV_bbg/VVeL_bbg/00_generate_amplitudes.wl</code>。原始文件只读。</p></details></Note>
      <details className="note-details"><summary>历史螺旋度结果实际采用的质量处理，以及为什么需要整理</summary><p>本页已有 16 组结果来自下面这段 FeynArts / FormCalc 适配代码。它按整张图是否含 <code>MatrixTrace</code> 决定替换范围；这不是 ABISS 的运动学接口，也不是可直接推广到任意过程或更高圈的粒子线判据。</p><KeyCode {...props} id="electron"><p>没有闭合迹时，代码在整张图中令 <code>ME → 0</code>；有闭合迹时，仅替换入射旋量质量。这里如实记录历史操作，不能把它解释成只施加了 p₁² = p₂² = 0。</p></KeyCode></details>
      <Note title="顶点选择应一次明确，避免先删图再补图"><p>历史生成器全局筛除了电子–标量顶点，连闭合电子 Higgs 一点函数也被删掉，随后不得不补回。这个额外步骤来自适配器的筛选规则，不是 ABISS 要求。统一生成规则时应分别处理开放电子线的近似和闭合环的质量依赖；改变图集后仍需重新验证一点函数与反项的抵消。3.4 节保留的是历史补回方法及其已保存证明。</p></Note>
      <Links items={[[ 'code-generation','图生成与质量处理原始代码'],['actual-ew-sectors','实际贡献覆盖']]} onEvidence={onEvidence}/>
    </article>

    <article className="physics-chapter"><header><span>3.2</span><h3>从圈振幅到标量积分与主积分</h3></header>
      <p>先保留外态旋量结构，将圈振幅写成一组结构基底的线性组合。张量积分约化后，每个结构系数由标量积分和有理系数组成。</p>
      <MathFormula tex={String.raw`\mathcal M^{(1)}_h=\sum_r F_r(s,t,\epsilon)\,\mathcal S_{r,h},\qquad F_r=\sum_a c_{ra}(s,t,\{m^2\},\epsilon)\,I_a`}/>
      <MathFormula tex={String.raw`I_a=\sum_j R_{aj}(s,t,\{m^2\},\epsilon)\,J_j,\qquad J_j=\sum_k\epsilon^k J_j^{[k]}`}/>
      <p>本次电弱振幅出现 55 个标量积分对象：46 个直接匹配已有主积分，6 个通过显式解析关系处理，3 个需要 Kira 约化。这里的对象数是不同积分的计数，不是费曼图数。</p>
      <h4>直接匹配时，必须同时匹配定义与测度</h4>
      <p>匹配依据是传播子质量、外部运动学不变量和积分幂次。已有 AMFlow 文件与当前标量积分约定之间还要乘测度转换因子；在这套输入文件的定义下，代码采用：</p>
      <MathFormula tex={String.raw`I_a^{\mathrm{PV}}=\mathcal N(\epsilon)\,J_{\sigma(a)}^{\mathrm{file}},\qquad \mathcal N(\epsilon)=\frac{(2\pi)^{2\epsilon}}{i\pi^2}`}/>
      <p className="note-caption">这个因子属于本项目两套积分定义的转换，并非所有 AMFlow 输出都通用的归一化。其 ε 展开必须与主积分一起保留。</p>
      <KeyCode {...props} id="direct"><p><code>enRaw</code> 是同点主积分展开，<code>enMeasure</code> 是上式的测度因子。替换进入振幅的是二者的乘积。</p></KeyCode>
      <h4>例：在壳泡积分如何化为蝌蚪积分</h4>
      <p>令 d = 4 − 2ε，并在相同积分测度下定义 A₀、B₀。对一个无质量、一个质量为 m 的传播子，在 p² = m² 时，Feynman 参数分母变为 x²m²。</p>
      <MathFormula tex={String.raw`B_0(m^2;0,m^2)=\mathcal C_\epsilon\Gamma(\epsilon)(m^2)^{-\epsilon}\int_0^1dx\,x^{-2\epsilon}=\frac{\mathcal C_\epsilon\Gamma(\epsilon)(m^2)^{-\epsilon}}{1-2\epsilon}`}/>
      <MathFormula tex={String.raw`\frac{A_0(m^2)}{m^2}=\frac{\mathcal C_\epsilon\Gamma(\epsilon)(m^2)^{-\epsilon}}{1-\epsilon}\quad\Longrightarrow\quad B_0(m^2;0,m^2)=\frac{1-\epsilon}{1-2\epsilon}\frac{A_0(m^2)}{m^2}`}/>
      <p>共同的测度因子 𝒞ε 在比值中消去；端点积分按维数正规化解析延拓。这就是代码中底夸克在壳泡积分的替换规则。</p>
      <KeyCode {...props} id="bubble"><p><code>enEta</code> 对应 ε，<code>enA</code> 对应 A₀(mᵦ²)，<code>enM</code> 对应 mᵦ。该规则保留完整 ε 依赖，再与其余系数一起展开。</p></KeyCode>
      <details className="note-details"><summary>其余解析关系与需要 IBP 的三个对象</summary><MathFormula tex={String.raw`\begin{aligned}B_0(0;0,M^2)&=A_0(M^2)/M^2,\quad M=M_W,M_Z,\\B_0(0;0,0)&=0,\\C_0(0,s,0;0,0,0)&=\frac{1-2\epsilon}{\epsilon s}B_0(s;0,0),\\C_0(m_b^2,s,m_b^2;0,m_b^2,m_b^2)&=\frac{(1-2\epsilon)B_0(s;m_b^2,m_b^2)-(1-\epsilon)A_0(m_b^2)/m_b^2}{\epsilon(s-4m_b^2)}.\end{aligned}`}/><p>以上采用当前标量函数的参数顺序。无尺度泡积分在维数正规化中为零；它的零值不能独自用于区分 UV 与 IR 来源。</p><MathFormula tex={String.raw`C_0(0,m_b^2,t;0,0,m_b^2),\quad C_0(0,m_b^2,u;0,0,m_b^2),\quad C_0(0,s,0;0,0,M_Z^2)`}/><p>这三个对象分别映射到相应积分族，由 Kira 给出约化规则，再代入同点主积分。通用 IBP 关系来自维数正规化下的全导数：</p><MathFormula tex={String.raw`0=\int d^d\ell\,\frac{\partial}{\partial\ell^\mu}\!\left[\frac{v^\mu}{D_1^{a_1}\cdots D_n^{a_n}}\right]`}/><KeyCode {...props} id="ibp"><p><code>target</code> 是指定幂次的积分；<code>rr</code> 是 Kira 输出的约化规则。约化后的主积分再经过相同测度转换。</p></KeyCode></details>
      <Note title="ε 展开在乘积之后截断"><MathFormula tex={String.raw`[c(\epsilon)J(\epsilon)]_{\epsilon^0}=\sum_k c^{[-k]}J^{[k]}`}/><p>系数本身若含 ε 极点，主积分的正 ε 阶会进入常数项。本次标量积分保留到 ε²，并在装配时一起展开；不能先只取每个主积分的有限项。</p></Note>
    </article>

    <article className="physics-chapter"><header><span>3.3</span><h3>从 Born 振幅构造场与参数反项</h3></header>
      <p>树级 γ/Z 交换固定了反项作用的对象。将裸参数和场写成重整化量加一阶修正，然后只保留一圈阶数。</p>
      <MathFormula tex={String.raw`e_0=(1+\delta Z_e)e,\quad M_{Z,0}^2=M_Z^2+\delta M_Z^2,\quad s_{W,0}^2=s_W^2+\delta s_W^2`}/>
      <MathFormula tex={String.raw`\psi_{f,0}=\left[1+\frac12\delta Z_f^L P_L+\frac12\delta Z_f^R P_R\right]\psi_f,\qquad P_{L,R}=\frac{1\mp\gamma_5}{2}`}/>
      <p>场替换产生费米子流的场反项。参数反项则作用于 Born 的耦合和传播子；二者单独构造后相加。复质量方案沿用解析延拓后的场反项，不能机械地对复质量常数取共轭。</p>
      <h4>三个参数变分项分别来自哪里？</h4>
      <p>Born 振幅含两个电磁耦合，因此电荷变分贡献为 2δZₑ𝓜₀。弱混合角满足 cW² + sW² = 1，故：</p>
      <MathFormula tex={String.raw`\delta s_W=\frac{\delta s_W^2}{2s_W},\qquad\delta c_W=-\frac{\delta s_W^2}{2c_W},\qquad\delta s_W^2=-c_W^2\left(\frac{\delta M_W^2}{M_W^2}-\frac{\delta M_Z^2}{M_Z^2}\right)`}/>
      <MathFormula tex={String.raw`\boxed{\delta\mathcal M_{\mathrm{par}}=2\delta Z_e\mathcal M_0+\delta s_W^2\left(\frac{\partial_{s_W}}{2s_W}-\frac{\partial_{c_W}}{2c_W}\right)\mathcal M_0+\delta M_Z^2\partial_{M_Z^2}\mathcal M_0}`}/>
      <KeyCode {...props} id="parameters"><p>三行依次对应电荷、弱混合角和 Z 质量变分。<code>ecBornParam</code> 是同一 Born 振幅的显式参数表达式，<code>ecZ2</code> 是作为独立求导变量的 MZ²。这些反项由 Born 构造，没有从待抵消的极点反推出系数。</p></KeyCode>
      <h4>Z 质量反项必须作用于传播子</h4>
      <MathFormula tex={String.raw`\frac{1}{s-(M_Z^2+\delta M_Z^2)}=\frac{1}{s-M_Z^2}+\frac{\delta M_Z^2}{(s-M_Z^2)^2}+O(\delta^2)`}/>
      <p>第二项就是质量插入产生的双传播子结构。因此在求导前，要把传播子缩写展开成显式有理式；否则无法得到这里需要的具体质量导数。</p>
      <KeyCode {...props} id="propagator"><p><code>Den</code> 的第二个参数表示质量平方。替换后才对 MZ² 求导，并检查三个参数变分系数非零、总反项等于三项之和。</p></KeyCode>
      <p className="formula-reference">重整化定义沿用 <a href="https://arxiv.org/html/hep-ph/9410338v2" target="_blank" rel="noreferrer">Denner–Weiglein–Dittmaier，§4</a>。上面的链式求导是对本次 Born 参数化的展开；有限重整化常数来自既有 OS / CMS 数值库。</p>
      <Links items={[[ 'ew-uv','电弱场反项与 UV 检查'],['scope-clarification','重整化约定与来源']]} onEvidence={onEvidence}/>
    </article>

    <article className="physics-chapter"><header><span>3.4</span><h3>补齐 Higgs 一点函数，并完成 PRTS 抵消</h3></header>
      <p>全局电子–标量顶点筛选删去了闭合电子 Higgs 环。原始图集中，两类 Higgs 一点函数附着各有 16 图；独立生成的完整 Higgs 一点函数有 17 图，差别正是这一电子环。</p>
      <MathFormula tex={String.raw`\Gamma_H^{\mathrm{full}}=\Gamma_H^{\mathrm{generated}}+\Gamma_H^{(e)},\qquad\Gamma_H^{\mathrm{full}}+i\delta T_H=0`}/>
      <p>从真实图中切开零动量 Higgs 线，得到与圈动量无关的附着因子 𝒜ₐ。对 H–ZZ 和 H–Zχ 两类附着，分别比较：</p>
      <MathFormula tex={String.raw`\mathcal M_{a,\mathrm{source}}=\mathcal A_a\Gamma_H^{\mathrm{generated}},\quad\mathcal M_{a,e}=\mathcal A_a\Gamma_H^{(e)},\quad\mathcal M_{a,\mathrm{CT}}=\mathcal A_a i\delta T_H`}/>
      <MathFormula tex={String.raw`\mathcal M_{a,\mathrm{source}}+\mathcal M_{a,e}+\mathcal M_{a,\mathrm{CT}}=\mathcal A_a\left(\Gamma_H^{\mathrm{full}}+i\delta T_H\right)=0`}/>
      <Note title="为什么最后装配时会减去原始一点函数插入？"><p>裸振幅已包含原来的 16 图，而“补回电子环＋完整反项”等于这 16 图贡献的负值。因此相消验证完成后，总振幅中可直接减去原始插入：</p><MathFormula tex={String.raw`\Delta\mathcal M_{\mathrm{tad}}=\mathcal M_{\mathrm{missing}}+\mathcal M_{\mathrm{CT,tad}}=-\mathcal M_{\mathrm{source,tad}}`}/><p>这一步依据独立一点函数和实际附着的精确匹配。其余 24 个 Z/χ 一点函数插入约化后为零；两类 Higgs 插入则在补齐后与反项精确抵消。完整的一点函数反项在装配中只计入一次。</p></Note>
      <p className="physics-check-result">已保存的检查：两类附着均精确相消；遗漏反项或反转反项符号会留下非零项；补回的电子环本身非零。复质量和耦合保持复数，不对一点函数取实部。</p>
      <Links items={[[ 'prts','一点函数分解、符号与相消证明'],['code-finite','振幅装配中的实际实现']]} onEvidence={onEvidence}/>
    </article>
  </div>;
}

function ScientificNumber({ value }: { value: string }) {
  const [mantissa, power] = Number(value).toExponential(2).split('e');
  return <span className="scientific-number">{mantissa} × 10<sup>{Number(power)}</sup></span>;
}

export function PhysicsDerivations({ data, onEvidence }: Props) {
  const [tab, setTab] = useState('ward');
  return <div className="physics-derivations physics-validation"><p>三类检验约束不同的问题：Ward 恒等式检查规范结构，UV 检查裸贡献与反项，IR 检查重整化后的软／共线极点。它们分别与独立关系比较。</p>
    <div className="formula-tabs" role="tablist" aria-label="物理检查推导">{[['ward','Ward 恒等式'],['uv','UV 极点抵消'],['ir','IR 与有限余项']].map(([id, label]) => <button key={id} role="tab" aria-selected={tab === id} onClick={() => setTab(id)}>{label}</button>)}</div>
    {tab === 'ward' && <article className="derivation-note">
      <p className="provenance-label">文献恒等式 · 代入本次生成的顶点与两点函数</p>
      <h3>纵向收缩要与哪些对象比较？</h3>
      <p>背景场方法保留背景规范对称性。帽号表示背景场；以下采用文献的所有外动量流入约定。中性两点函数的纵向部分应满足：</p>
      <MathFormula tex={String.raw`\Sigma_L^{\hat A\hat A}=\Sigma_L^{\hat A\hat Z}=0,\qquad\Sigma_L^{\hat Z\hat Z}-iM_Z\Sigma^{\hat Z\hat\chi}=0`}/>
      <MathFormula tex={String.raw`k^2\Sigma^{\hat Z\hat\chi}-iM_Z\Sigma^{\hat\chi\hat\chi}+\frac{ie}{2c_Ws_W}T^{\hat H}=0`}/>
      <p>第二式显式包含 Higgs 一点函数，因此不能只拿 Z 与 Goldstone 两点函数相减。检查顶点时，同样必须把两侧费米子自能纳入：</p>
      <MathFormula tex={String.raw`\begin{aligned}k^\mu\Gamma_\mu^{\hat Z\bar f f}-iM_Z\Gamma^{\hat\chi\bar f f}={}&e\,\Gamma^{\bar f f}(\bar p)(v_f-a_f\gamma_5)\\&-e(v_f+a_f\gamma_5)\Gamma^{\bar f f}(-p).\end{aligned}`}/>
      <MathFormula tex={String.raw`v_f=\frac{I_f^3-2s_W^2Q_f}{2s_Wc_W},\qquad a_f=\frac{I_f^3}{2s_Wc_W}`}/>
      <p className="formula-reference">来源：<a href="https://arxiv.org/pdf/hep-ph/9410338#page=9" target="_blank" rel="noreferrer">Denner–Weiglein–Dittmaier，式 (24)–(30)、(37)</a>。本次先以树级 Z/χ 关系固定实际源图的动量与相位转换，再对圈图投影、约化并比较各独立结构。</p>
      <h4>如何防止检查变成“把目标等式代回自身”？</h4>
      <p>以光子两点函数为例，从真实图的纵向收缩分子出发，将张量积分约化为独立的 A₀、B₀；只有这些积分前的系数分别相消，纵向部分才为零。Ward 关系本身不作为积分约化规则。</p>
      <details className="note-details"><summary>推导笔记：纵向分子中的 k·q 怎样约化？</summary><p>为展示这一步，定义 D₀ = k² − m²、D₁ = (k+q)² − m²、q² = s，并省略共同测度与 i0。令 A = ∫1/D₀，B = ∫1/(D₀D₁)。</p>
        <MathFormula tex={String.raw`2k\!\cdot q=D_1-D_0-s,\qquad \int\frac{k\!\cdot q}{D_0D_1}=-\frac{s}{2}B,\qquad \int\frac{k^2}{D_0D_1}=A+m^2B`}/>
        <p>第一条积分关系利用了平移不变性 ∫1/D₁ = ∫1/D₀。将分母恒等式平方，再去掉维数正规化中无尺度的多项式积分，可得：</p>
        <MathFormula tex={String.raw`\int\frac{(k\!\cdot q)^2}{D_0D_1}=\frac{s}{2}A+\frac{s^2}{4}B`}/>
        <p>这是对本次约化规则的代数说明。将实际 qμqνΠμν 的分子展开后逐项代入，连同四点顶点的圈图一起求和。</p><details className="note-details full-code"><summary>查看对应的完整 Mathematica 实现</summary><SourceCode {...data.snippets.find(s => s.id === 'ward-reduction')!}/></details>
      </details>
      <Note title="本次检查结果与范围"><p>已保存的中性两点函数、底夸克 γ/Zχ 顶点和电子端适用恒等式检查通过；删图、改变相位或使用错误反项的负对照破坏相消。检查覆盖 ξQ = 1 下声明的对象，没有以此替代完整振幅的规范参数扫描。</p></Note>
      <Links items={[[ 'ward-aa','光子纵向系数'],['ward-neutral','中性混合与一点函数'],['ward-zbb','底夸克 Z / χ 关系'],['ward-lepton','电子端恒等式']]} onEvidence={onEvidence}/>
    </article>}
    {tab === 'uv' && <article className="derivation-note"><p className="provenance-label">源图 UV 提取 · 与独立场及参数反项比较</p>
      <h3>裸振幅与反项的紫外残数如何相消？</h3>
      <p>先对各物理部门单独提取 UV 极点，再把第三节构造的场、参数和一点函数反项加入。这里标记 εUV 是为了指出极点的来源；数值装配仍统一使用 d = 4 − 2ε。</p>
      <MathFormula tex={String.raw`\mathcal M_{\mathrm{bare}}^{(1)}\big|_{\mathrm{UV}}=\frac{U_{\mathrm{bare}}}{\epsilon_{\mathrm{UV}}},\quad\delta\mathcal M\big|_{\mathrm{UV}}=\frac{U_{\mathrm{CT}}}{\epsilon_{\mathrm{UV}}},\quad U_{\mathrm{bare}}+U_{\mathrm{CT}}=0`}/>
      <div className="physics-contribution-list"><p><strong>顶点与场反项</strong>对未收缩的 QCD / EW 费米子顶点检查各 Dirac 结构，分别加入独立场反项。</p><p><strong>中性自能与参数反项</strong>将传播子修正与 Born 参数变分对应，检查剩余 UV 系数的抵消。本次部分比较在参考点完成。</p><p><strong>盒图</strong>九张实际盒图在 s + t + u = 2mᵦ² 后，单图 UV 残数为零。</p><p><strong>一点函数</strong>两类 Higgs 附着补齐电子环后与局域反项精确抵消，其余 Z/χ 一点函数插入为零。</p></div>
      <MathFormula tex={String.raw`\mathcal M_{\mathrm{ren}}^{(1)}=\frac{R_{-2}^{\mathrm{IR}}}{\epsilon^2}+\frac{R_{-1}^{\mathrm{IR}}}{\epsilon}+R_0+O(\epsilon)`}/>
      <p>因此，UV 抵消后仍可存在双极点和单极点。它们应与独立 IR 预测比较，不能把所有 1/ε 项都当作紫外发散，也不能仅凭最后的极点匹配反推 UV 已正确处理。</p>
      <Links items={[[ 'full-source-uv','各部门的 UV 残数与抵消'],['qcd-uv','QCD 顶点与场反项'],['ew-uv','EW 顶点与场反项'],['prts','一点函数相消']]} onEvidence={onEvidence}/>
    </article>}
    {tab === 'ir' && <article className="derivation-note"><p className="provenance-label">文献因子化结构 · 本过程电荷与质量 · 明确的有限减除方案</p>
      <h3>剩余红外极点应当是什么？</h3>
      <p>初态电子无质量，末态底夸克有质量。QCD 红外修正作用于有质量底夸克对；EW 的红外极点来自光子，带质量弱玻色子参与 Born 和有限部分。</p>
      <MathFormula tex={String.raw`\beta=\sqrt{1-\frac{4m_b^2}{s}},\quad r_\beta=\frac{1+\beta^2}{2\beta},\quad L_\beta=\log\frac{1-\beta}{1+\beta}+i\pi`}/>
      <MathFormula tex={String.raw`L_{tu}=\log\frac{m_b^2-t}{m_b^2-u},\qquad\ell=\log(4\pi)-\gamma_E+\log\frac{\mu^2}{s}`}/>
      <p>在本次归一化下，相对 Born 的圈因子分别为 gₛ²/(16π²) 和 e²/(16π²)。提出该因子后，minimal-poles 算子为：</p>
      <MathFormula tex={String.raw`I_{\mathrm{QCD}}^{(1)}=\frac{-2C_F(1+r_\beta L_\beta)}{\epsilon},\qquad C_F=\frac43`}/>
      <MathFormula tex={String.raw`\begin{aligned}I_{\mathrm{QED}}^{(1)}&=\frac{c_{-2}}{\epsilon^2}+\frac{c_{-1}+c_{-2}\ell}{\epsilon},\\c_{-2}&=-2Q_e^2,\\c_{-1}&=-Q_e^2(3+2i\pi)-2Q_b^2(1+r_\beta L_\beta)+4Q_eQ_bL_{tu},\\Q_e&=-1,\qquad Q_b=-\frac13.\end{aligned}`}/>
      <p className="formula-reference">因子化结构参照 <a href="https://arxiv.org/html/2511.20365v1#S2" target="_blank" rel="noreferrer">Armadillo 等，§2，式 (6)、(8)–(13)</a>；本次按电子与底夸克的电荷、质量和物理支特化，并展开尺度因子。这里没有照搬该文的有限减除项。</p>
      <h4>逐外态比较，而不是只检查自旋求和</h4>
      <MathFormula tex={String.raw`\Delta_{h,k}=\left[\mathcal M_{h,\mathrm{ren}}^{(1)}-\frac{g^2}{16\pi^2}I_{\mathrm{min}}^{(1)}\mathcal M_h^{(0)}\right]_{\epsilon^k},\qquad k=-2,-1`}/>
      <p>实际 EW 检查在已提出耦合的系数上完成，使用 |Δ| / max(1, |Born 系数|) 衡量残差。下列最大值直接取自本次 16 个外态的保存结果，显示时取三位有效数字。</p>
      <table className="dossier-table physics-residuals"><thead><tr><th>检查对象</th><th>最大缩放残差</th><th>比较门槛</th></tr></thead><tbody><tr><th>EW · ε⁻² · 16 个外态</th><td><ScientificNumber value={evidence.ir['-2'].max_scaled_error}/></td><td>10⁻²⁰</td></tr><tr><th>EW · ε⁻¹ · 16 个外态</th><td><ScientificNumber value={evidence.ir['-1'].max_scaled_error}/></td><td>10⁻²⁰</td></tr></tbody></table>
      <h4>有限余项的定义</h4>
      <MathFormula tex={String.raw`\mathcal M_{h,\mathrm{hard}}^{(1)}=\lim_{\epsilon\to0}\left[\mathcal M_{h,\mathrm{ren}}^{(1)}-\frac{g^2}{16\pi^2}I_{\mathrm{min}}^{(1)}\mathcal M_h^{(0)}\right]`}/>
      <p>minimal-poles 指红外算子只保留 Laurent 极点。若另一套定义额外减去有限项，得到的有限余项也会改变；比较数值之前必须统一这一约定。</p>
      <details className="note-details"><summary>推导笔记：尺度因子怎样改变有限项？</summary><MathFormula tex={String.raw`e^{\epsilon\ell}\left(\frac{c_{-2}}{\epsilon^2}+\frac{c_{-1}}{\epsilon}+Q_e^2\zeta_2\right)=I_{\mathrm{min}}^{(1)}+\frac{c_{-2}}{2}\ell^2+c_{-1}\ell+Q_e^2\zeta_2+O(\epsilon)`}/><p>右侧最后三项给出两种减除定义之间的有限差别。另在 d 维 Born 干涉路线中，Born 的正 ε 阶与算子极点相乘也会进入有限项：</p><MathFormula tex={String.raw`\left[\left(\frac{c_{-2}}{\epsilon^2}+\frac{\widetilde c_{-1}}{\epsilon}\right)(B_0+\epsilon B_1+\epsilon^2B_2)\right]_{\epsilon^0}=c_{-2}B_2+\widetilde c_{-1}B_1`}/><p>这里 Bₖ 表示 d 维 Born 干涉的展开系数，不是泡积分。该路线保留到 ε²；四维外态螺旋度路线逐态减除极点，再以一致定义与 d 维干涉比较。</p><details className="note-details full-code"><summary>查看红外算子的完整实现</summary><SourceCode {...data.snippets.find(s => s.id === 'ir-code')!}/></details></details>
      <Links items={[[ 'actual-ew-finite','逐外态极点与有限项'],['ir-qcd','QCD 红外检查']]} onEvidence={onEvidence}/>
    </article>}
  </div>;
}

export function FiniteComparison({ onEvidence }: { onEvidence: Evidence }) {
  return <div className="finite-comparison"><h3>有限项怎样交叉检查？</h3><p>将逐外态有限振幅与 Born 干涉并求和，和独立的原 d 维干涉路线比较：</p><MathFormula tex={String.raw`\mathcal V_{\mathrm{hard}}=\frac14\sum_h\mathcal M_{h,\mathrm{hard}}^{(1)}\mathcal M_h^{(0)*}`}/><p>1/4 只平均初态自旋；此处不额外乘 2 Re 或末态色数。EW 的常数项与强子真空极化系数分别比较，误差定义为 |本次值 − 参考值| / max(1, |参考值|)。</p><table className="dossier-table physics-residuals"><thead><tr><th>EW 有限干涉</th><th>保存的缩放误差</th><th>门槛</th></tr></thead><tbody>{evidence.finite.map((row, i) => <tr key={row.name}><th>{i === 0 ? '常数项' : '强子真空极化系数'}</th><td><ScientificNumber value={row.scaled_error}/></td><td>10⁻²⁰</td></tr>)}</tbody></table><p className="note-scope">这项比较检验 Born 投影。EW 中与 Born 正交的有限分量仍缺第二套独立圈系数计算；外态 Gram 检查验证的是结构基底的完整性。</p><Links items={[[ 'actual-ew-finite','有限干涉的逐项比较'],['ew-gram','外态基底完整性']]} onEvidence={onEvidence}/></div>;
}

export function RunRecordAppendix({ data, onEvidence }: Props) {
  return <details className="note-details engineering-appendix"><summary>计算记录、程序依赖与审阅记录</summary><p>以下是复现所需的软件记录，物理定义与计算方法见正文。</p><p><code>{data.run_id}</code> · 15 项任务 · 21 个阶段。最终人工科学审阅尚未登记。</p><p>本次软件集成测试中的审阅门由 test_harness 在 integration_test 模式下放行；这不是物理学家的批准。</p><details className="note-details"><summary>任务依赖与续算情况</summary><div className="dossier-table-scroll"><table className="dossier-table"><thead><tr><th>程序任务</th><th>依赖</th><th>保存状态</th></tr></thead><tbody>{data.tasks.map(t => <tr key={t.task_id}><td><code>{t.task_id}</code></td><td>{t.depends_on.join(' · ') || '独立起点'}</td><td>{t.validation_state}</td></tr>)}</tbody></table></div><p>首次取消后复用 4 个已验证 QCD 阶段，第二次完成 17 个后续阶段；其中包含读取已有主积分。</p></details><Links items={[[ 'run-plan','完整执行计划'],['v4-report','原始阶段与检查报告']]} onEvidence={onEvidence}/></details>;
}
