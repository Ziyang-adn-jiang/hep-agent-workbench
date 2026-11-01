#!/usr/bin/env python3
"""Build a read-only notebook from the saved v4 run; never evaluate Wolfram input.

Input: JSON archives of exact server files and the read-only run API response.
The parser only extracts balanced generated expressions, then cross-checks every
GraphID against the original sector report and all 219 FeynAmp objects.
"""
import argparse
import json
import re
from pathlib import Path

RUN = 'bbbar-recipe-v4-20261031-a'
PREFIX = f'runs/{RUN}/'
SERVER = '/mnt/WG1/ziyanghuang/agent_build/'


def bracket_end(text, start):
    depth = 0
    quoted = False
    escaped = False
    for i in range(start, len(text)):
        c = text[i]
        if quoted:
            if c == '"' and not escaped:
                quoted = False
            escaped = c == '\\' and not escaped
        elif c == '"':
            quoted = True
        elif c in '[{(':
            depth += 1
        elif c in ']})':
            depth -= 1
            if depth == 0:
                return i + 1
    raise ValueError('Unbalanced saved expression')


def split_args(text):
    result, start, depth = [], 0, 0
    for i, c in enumerate(text):
        if c in '[{(':
            depth += 1
        elif c in ']})':
            depth -= 1
        elif c == ',' and depth == 0:
            result.append(text[start:i].strip())
            start = i + 1
    return result + [text[start:].strip()]


def extract_graphs(fields, amplitudes, sectors):
    starts = list(re.finditer(r'Topology\[\d+\]\[', fields))
    assignments = {}
    topology_edges = {}
    for topo, start in enumerate(starts, 1):
        end = bracket_end(fields, start.end() - 1)
        topology = fields[start.start():end]
        edges = []
        pattern = r'Propagator\[(Incoming|Outgoing|Internal|Loop\[1\])\]\[Vertex\[\d+\]\[(\d+)\],\s*Vertex\[\d+\]\[(\d+)\],\s*Field\[(\d+)\]\]'
        for m in re.finditer(pattern, topology):
            edges.append({'kind': m[1], 'a': int(m[2]), 'b': int(m[3]), 'field': int(m[4])})
        assert len(edges) in (7, 8), topology
        topology_edges[topo] = edges
        part = fields[end:starts[topo].start() if topo < len(starts) else len(fields)]
        generic = None
        for m in re.finditer(r'FeynmanGraph\[\d+, (Generic|Particles) == (\d+)\]\[', part):
            if m[1] == 'Generic':
                generic = int(m[2])
                continue
            stop = bracket_end(part, m.end() - 1)
            pairs = split_args(part[m.end():stop - 1])
            values = {int(re.match(r'Field\[(\d+)\]', pair)[1]): pair.split('->', 1)[1].strip() for pair in pairs}
            assert set(values) == {edge['field'] for edge in edges}
            assignments[(topo, generic, int(m[2]))] = values
    sector_by_id = {}
    for sector in sectors:
        for graph_id in sector['graph_ids']:
            number = int(re.search(r'Number == (\d+)', graph_id)[1])
            assert number not in sector_by_id
            sector_by_id[number] = sector['sector']
    graphs = []
    for m in re.finditer(r'FeynAmp\[GraphID\[Topology == (\d+),\s*Generic == (\d+),\s*Particles == (\d+),\s*Number == (\d+)\]', amplitudes):
        topo, generic, particle, number = map(int, m.groups())
        end = bracket_end(amplitudes, m.start() + len('FeynAmp'))
        expr = amplitudes[m.start():end]
        mapping = assignments[(topo, generic, particle)]
        denominators = []
        for dm in re.finditer(r'PropagatorDenominator\[', expr):
            den_end = bracket_end(expr, dm.end() - 1)
            momentum, mass = split_args(expr[dm.end():den_end - 1])
            denominators.append({'momentum': re.sub(r'\s+', ' ', momentum), 'mass': mass})
        graphs.append({'number': number, 'topology': topo, 'generic': generic, 'particle': particle,
                       'graph_id': m[0][len('FeynAmp['):],
                       'sector': sector_by_id.get(number, 'tadpole'),
                       'edges': [{**e, 'particle': mapping[e['field']]} for e in topology_edges[topo]],
                       'denominators': denominators, 'expression': expr,
                       'source_line': amplitudes.count('\n', 0, m.start()) + 1})
    assert len(graphs) == len(assignments) == 219
    assert sorted(g['number'] for g in graphs) == list(range(1, 220))
    assert sum(g['sector'] == 'tadpole' for g in graphs) == 56
    assert all(g['topology'] == 6 for g in graphs if g['sector'] == 'tadpole')
    return graphs


def build(materials, extra):
    base = PREFIX + 'attempts/fresh_helicity/0002/'
    read = lambda path: json.loads(materials[path])
    report = read(base + 'report.json')
    sectors = read(base + 'phases/ew_sectors/report.json')['evidence']['sectors']
    fields_path = base + 'phases/ew_generated/work/ew_fields.m'
    amplitude_path = base + 'phases/ew_generated/work/ew_feynarts.m'
    graphs = extract_graphs(materials[fields_path], materials[amplitude_path], sectors)
    snippets = []
    def snippet(id, relative, first, last, title, explanation, inputs, outputs):
        path = PREFIX + 'code/' + relative
        code = '\n'.join(materials[path].splitlines()[first - 1:last])
        snippets.append(dict(id=id, path=path, first=first, last=last, title=title,
            code=code, language='python' if relative.endswith('.py') else 'mathematica',
            explanation=explanation, inputs=inputs, outputs=outputs))
    snippet('generation', 'fixtures/bbbar_ew_scalar/probe.wls', 17, 38, '01 · 生成本轮的 EW 图与 d 维振幅',
        '这段代码实际排除了外腿自能 WFCorrections 和强作用粒子。外部电子无质量，但有闭合迹的图保留内部电子质量。全局电子–标量顶点选择漏掉的闭合电子 Higgs 一点函数，在后续 PRTS 账本中显式补齐。',
        'SMbgfQCD_Anglerfish_Modified / Lorentzbgf；e⁻e⁺ → bb̄；ξQ=1',
        'ew_fields.m；ew_feynarts.m（219 图）；ew_scalar_formfactors.m；all_abbreviations.m')
    snippet('reduction', 'fixtures/bbbar_ew_scalar/numeric.wls', 40, 64, '02 · 将 55 个标量积分接到实际主积分',
        '46 个对象按质量与运动学精确匹配已有同点 AMFlow 数据；其余 9 个采用显式解析关系或本轮 Kira 约化。没有为本轮重新运行全套 AMFlow，也没有使用 SeaSyde 扫描。',
        'scalar_report.json；同点 MIs_rep.m；Kira 的 kira_myintegrals.m',
        '55 条标量积分规则，随后展开至 ε²并保存 scalar_numeric_rules.wxf')
    snippet('counterterms', 'fixtures/bbbar_ew_scalar/counterterms.wls', 54, 70, '03 · 从 Born 参数变分构造参数反项',
        '先展开传播子 Den，再把 MZ2 换为独立变量 ecZ2，保证质量导数真正作用于 Z 传播子。场反项另行保留；此处的数值重整化常数来自已有 OS/CMS 库。',
        'born_expanded.m；dZe1、dSWsq1、dMZsq1；原有反项数值库',
        'parameter_CT_from_Born_variation.m；场与参数反项的独立系数')
    snippet('finite', 'scripts/bbbar_ew_finite.py', 47, 85, '04 · 装配各外态并与独立有限干涉比较',
        '按外态组合叠加裸贡献与反项，逐螺旋度比较 IR 双极点/单极点，最后与原 ABISS 的完整 d 维 Born 干涉比较。下列是已执行快照中的 Python，不是示例代码。',
        'EW 螺旋度 Laurent 系数；反项；独立 IR 系数；combined/report.json',
        '16 组有限螺旋度系数、极点残差、有限干涉残差；ew_finite/report.json')
    snippet('ward-code', 'fixtures/bbbar_zward/reduce.wls', 89, 105, 'Z / χ Ward 残差的实际检查',
        '标量积分保持为独立符号；树级固定 χ 相位，再检查完整残差和删 χ、翻相位的负对照。',
        'Z、χ 顶点与两侧底夸克自能的独立投影', '标量和赝标量残差精确为零；错误对照非零')
    snippet('ir-code', 'fixtures/bbbar_one_loop/ir_operator.wl', 11, 28, '独立 IR 算子的实际实现',
        '输入物理点和干涉方向；不读取待检振幅的极点，也不通过拟合残差确定算子。',
        's、t、mb、μ；direction=+1；Qe=−1，Qb=−1/3，CF=4/3', 'QCD 单极点与 QED 双极点、单极点')
    snippet('parameters-code', 'fixtures/bbbar_ew_scalar/counterterms.wls', 76, 87, '精确质量和参数替换',
        '复质量使用原参考资料的有理数，不把界面四舍五入后的值传回计算。', '原有固定点约定', '本轮真实 ecMasses、ecAngles、ecPoint、ecDerived')
    snippet('ward-reduction', 'fixtures/bbbar_selfenergy/ward_aa_check.wls', 48, 68, '本轮张量约化笔记对应的代码',
        '利用分母恒等式和维数正规化的平移不变性，保持 A0/B0 独立，避免将待验 Ward 关系作为替换规则。', '纵向收缩后的实际分子', '独立 A0/B0 的符号系数')
    tasks = []
    state = extra['run_state']
    for task in read(PREFIX + 'plan.json'):
        status = next(t for t in state['tasks'] if t['task_id'] == task['task_id'])
        tasks.append({**task, **{k: status.get(k) for k in ['attempt','process_state','validation_state','elapsed_seconds','task_review']},
                      'check_count': status.get('report', {}).get('check_count')})
    return {'run_id': RUN, 'server_root': SERVER.rstrip('/'), 'status': state['status'],
        'input': read(PREFIX + 'input.json'), 'spec': read(PREFIX + 'spec.json'),
        'scope_clarification': read(PREFIX + 'scientific_scope_clarification.json'),
        'tasks': tasks, 'phases': report['phases'], 'reviews': state['snapshot']['reviews'],
        'source_manifest': report['source_manifest'], 'scientific_acceptance': report['scientific_acceptance'],
        'graph_source': amplitude_path, 'field_source': fields_path, 'graphs': graphs,
        'snippets': snippets, 'sectors': [{k:v for k,v in s.items() if k!='graph_ids'} for s in sectors],
        'source_note': '从 v4 已保存的执行快照提取；本次只重建展示材料，不重新计算振幅。'}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--materials', type=Path, default=Path('tmp/notebook/run_materials.json'))
    p.add_argument('--extra', type=Path, default=Path('tmp/notebook/extra_materials.json'))
    p.add_argument('--output', type=Path, default=Path('web/public/notebooks/bbbar-v4.json'))
    args = p.parse_args()
    data = build(json.loads(args.materials.read_text()), json.loads(args.extra.read_text()))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(data, ensure_ascii=False, indent=2) + '\n')
    print(json.dumps({'output':str(args.output), 'graphs':len(data['graphs']), 'tasks':len(data['tasks']), 'bytes':args.output.stat().st_size}))


if __name__ == '__main__':
    main()
