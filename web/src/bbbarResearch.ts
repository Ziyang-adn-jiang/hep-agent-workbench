import type { DiagramKind } from './FeynmanDiagram';

// Authored explanation of the recorded fixed-point calculation. Values and
// check statuses are read separately from the server's experiment record.
export const bbbarResearchId = 'bbbar-bfm-one-loop-20261031';
export interface EvidenceRef { id: string; label: string }
export interface ContributionNote {
  id: DiagramKind; title: string; short: string; question: string;
  explanation: string; method: string; output: string; evidence: EvidenceRef[];
}
export const contributionNotes: ContributionNote[] = [
  { id: 'born', title: '树级基准', short: 'γ / Z 交换', question: '从什么振幅出发？',
    explanation: '初态电子对通过光子与 Z 交换产生底夸克对。树级振幅固定外态、耦合与相位约定，也为圈修正的干涉和 IR 因子提供基准。',
    method: '构造 γ/Z 两项及其干涉，用显式旋量求和与独立 Dirac 迹核对归一化。涉及极点减除的干涉路线保留完整 d 维 Born。',
    output: '得到 Born 螺旋度振幅 Bₕ，并统一后续计算中的自旋平均与颜色约定。',
    evidence: [{id:'born-check',label:'Born 独立对照'},{id:'qcd-helicity',label:'旋量与干涉检查'}] },
  { id: 'vertex', title: '顶点修正', short: '初态与末态', question: '圈修正怎样改变费米子流？',
    explanation: 'QCD 修正作用在底夸克端；电弱修正同时涉及电子端和底夸克端。各顶点先保留其 Dirac 结构，再与传播子及另一端的流收缩。',
    method: '张量约化并代入主积分后，分别加入相应的场与参数反项。用光子、Z/Goldstone 顶点与费米子自能之间的关系检查实现。',
    output: '得到各个流结构的圈系数；UV 残数与场反项独立核对，剩余 IR 极点在总振幅中检验。',
    evidence: [{id:'ward-bb',label:'底夸克光子 Ward'},{id:'ward-zbb',label:'Z / Goldstone Ward'},{id:'ward-lepton',label:'电子端 Ward'}] },
  { id: 'selfenergy', title: '自能与混合', short: '中性两点函数', question: '交换传播子如何被修正？',
    explanation: 'γγ、γZ 和 ZZ 两点函数修正树级交换。背景场恒等式还把纵向结构与 Goldstone、Higgs 一点函数联系起来，需要在同一约定下处理。',
    method: '重新生成中性自能并进行张量积分，与原有路线对照；参数反项通过 Born 参数变分装配，复质量按解析延拓处理。',
    output: '得到中性传播子对振幅的贡献，并在参考点独立检查其 UV 极点与参数反项的抵消。',
    evidence: [{id:'fresh-se',label:'自能积分与装配'},{id:'ward-neutral',label:'中性混合恒等式'},{id:'full-source-uv',label:'完整源 UV 检查'}] },
  { id: 'box', title: '盒图', short: '四点贡献', question: '哪些贡献不能归入单个顶点？',
    explanation: '盒图把初态与末态直接连接起来，带来额外的角度依赖与 Dirac 结构。它们与顶点、自能项共同组成完整的电弱一圈振幅。',
    method: '对实际四点图做张量分解与积分约化，保留完整外态结构。UV 检查施加 s + t + u = 2mᵦ²，并与全振幅的 IR 极点检验分开。',
    output: '本轮记录的九张原生盒图 UV 残数为零；有限项仍逐项进入螺旋度装配。',
    evidence: [{id:'full-source-uv',label:'盒图 UV 残数'},{id:'ew-helicity',label:'完整 EW 装配'}] },
  { id: 'counterterm', title: '反项与一点函数', short: 'OS / CMS · PRTS', question: '如何得到一致的重整化振幅？',
    explanation: '场与参数反项按既定在壳／复质量方案加入。PRTS 下显式处理 Higgs 一点函数及对应反项，避免在不同部分重复计入或遗漏。',
    method: '将 Born 参数变分与传播子反项比较；对各个 tadpole 插入检查因子化与抵消。补齐原生成选择中遗漏的闭合电子 Higgs 环。',
    output: '将反项与裸贡献相加形成重整化振幅。此时仍需处理软／共线 IR 极点，才能定义有限余项。',
    evidence: [{id:'prts',label:'PRTS 反项账本'},{id:'ew-uv',label:'EW 顶点 UV'},{id:'qcd-uv',label:'QCD 顶点 UV'}] },
];

export const calculationNotes = [
  { title:'生成图，并按物理贡献分解', text:'用 ABISS / FeynArts 的模型与过程材料建立树级、顶点、自能、盒图和一点函数贡献。按来源保留各部分，便于定位漏图及相位问题。', output:'输入：过程、模型、物理约定 → 输出：分部门裸振幅', evidence:[{id:'coverage-c',label:'实际贡献覆盖'}] },
  { title:'把圈振幅约化到可计算的结构', text:'分离 Dirac 结构与标量积分，使用 FORM / FormCalc 处理代数，并以 Kira 完成所需的积分约化。主积分数值沿用已保存的同点 AMFlow 材料。', output:'输入：裸振幅 → 输出：结构系数与 ε 展开', evidence:[{id:'ew-helicity',label:'EW 结构与数值来源'}] },
  { title:'加入反项，检验并减去 IR 极点', text:'先按既定方案完成 UV 重整化，再将剩余双极点、单极点与独立 IR 算子比较。有限余项采用 minimal Laurent poles 约定。', output:'输入：裸振幅、反项、Born → 输出：有限一圈振幅', evidence:[{id:'ew-helicity',label:'极点匹配与有限项'}] },
  { title:'逐外态装配，再做独立投影对照', text:'计算 16 个外态组合，并将旋量求和得到的有序 Born 干涉与原 ABISS 路线比较。另以 Gram 检查验证外态基底的完整性。', output:'输入：有限结构系数 → 输出：螺旋度振幅与比较结果', evidence:[{id:'ew-gram',label:'外态基底检查'},{id:'recipe-v4',label:'完整链路复现'}] },
];

export const validationNotes = [
  { id:'ward', title:'Ward 恒等式', question:'相关顶点、自能与 Goldstone 对象是否一致？',
    text:'核对中性两点函数，以及底夸克和无质量电子端的适用背景场恒等式。删图、改变相位或使用错误反项的负对照应当破坏这些关系。',
    limit:'覆盖本轮声明的恒等式和量子规范参数 ξQ = 1；尚未进行完整振幅的规范参数扫描。',
    evidence:[{id:'ward-aa',label:'光子两点函数'},{id:'ward-neutral',label:'中性混合'},{id:'ward-zbb',label:'底夸克流'},{id:'ward-lepton',label:'电子流'}] },
  { id:'uv', title:'UV 重整化', question:'裸贡献的紫外极点是否被相应反项消去？',
    text:'分别提取实际顶点、盒图和中性自能的 UV 残数，检查场与参数反项的抵消；一点函数按 PRTS 账本处理。该检查独立于数值 IR 算子。',
    limit:'中性自能与参数反项的部分比较在当前参考点完成；有限重整化常数沿用既有数值库。',
    evidence:[{id:'full-source-uv',label:'实际源完整 UV 检查'},{id:'prts',label:'一点函数抵消'}] },
  { id:'ir', title:'IR 因子化', question:'重整化后的软／共线极点是否符合预测？',
    text:'将各螺旋度的 1/ε² 与 1/ε 系数同独立 IR 算子比较，再按指定方案减除。保留遗漏反项、反转 IR 符号的失败对照。',
    limit:'这里定义有限虚余项；实辐射与初态辐射卷积属于后续可观测量计算。',
    evidence:[{id:'ir-qcd',label:'QCD 极点'},{id:'ew-helicity',label:'逐外态 EW 极点'}] },
  { id:'finite', title:'有限项与数值精度', question:'结果能否通过不同计算路线的比较？',
    text:'逐螺旋度装配后，与原 ABISS 的有限有序干涉比较；另有 QCD Pauli 检查及精确外态 Gram 检查。固定比较门槛为 10⁻²⁰，目标为 10–15 位。',
    limit:'EW 中与 Born 正交的有限分量尚缺第二套独立圈系数计算；Gram 检查验证的是外态结构。',
    evidence:[{id:'ew-helicity',label:'独立有限干涉比较'},{id:'ew-gram',label:'Gram 完整性'},{id:'finite-amplitudes',label:'完整振幅数据'}] },
];
