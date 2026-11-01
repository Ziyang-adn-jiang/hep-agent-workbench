from copy import deepcopy
import json
from pathlib import Path

import pytest

from hep_agent.scientific_artifacts import (
    ContractError, NumericIdentity, assert_numerical_identity,
    bind_coefficient_artifact, merge_numeric_entries, ordered_permutation,
    publish_native_part, reorder_coefficients, validate_rule_coverage,
    zero_coefficient_vector,
)


def identity(**updates):
    result = {'family':'bubble', 'point':{'s':'6561','t':'-956'}, 'D0':6,
              'mass_order':['0','me','me','0'],
              'propagators':['q1','p1 + q1','-p2 + q1','p1 - p3 + q1'],
              'mass_values':{'me':'255499/500000000'},
              'normalization':{'prefactor_per_loop':'(-I)/Pi^(dim/2)','loops':1},
              'scaling':{'I[1]':'1','I[2]':'1'},'epsilon_range':[-2,2],
              'branch':{'variables':['s + I*delta','t + I*delta']}}
    result.update(updates)
    return result


def entry(key='I[1]', **updates):
    result={'key':key,'identity':identity(),'coefficients':{str(p):str(p+3) for p in range(-2,3)},'source':'native.m'}
    result.update(updates)
    return result


def test_real_wwg_177_order_requires_explicit_permutation():
    evidence = Path(__file__).parents[1]/'fixtures/native_contracts/wwg_177_orders.json'
    orders=json.loads(evidence.read_text())['orders']
    # Audit values contain both the path and the actual Wolfram keys.
    a=orders['/mnt/WG1/jiangzhu/WWg_dim8_kira_together/dim8/Masters.m']
    b=orders['/mnt/WG1/jiangzhu/WWg_together/coefficients/dim8/Masters.m']
    if isinstance(a,dict):
        a=a.get('keys',a.get('ordered_keys',a.get('entries')))
        b=b.get('keys',b.get('ordered_keys',b.get('entries')))
    permutation=ordered_permutation(a,b)
    assert len(permutation)==177
    assert sum(i!=v for i,v in enumerate(permutation))==28
    values=list(range(177))
    assert dict(zip(a,values))==dict(zip(b,reorder_coefficients(values,a,b)))


def test_basis_and_zero_vector_do_not_depend_on_nonzero_coefficients():
    basis=['I[2]','I[1]']
    assert zero_coefficient_vector(basis)==[0,0]
    result=bind_coefficient_artifact('coefficient.m',basis,6,{'native':'ABISS'},
        {'finite':True,'resolved':True,'is_vector':True,'length':2},['I[1]','I[2]'])
    assert result['permutation_zero_based']==[1,0]
    assert result['source_order']==basis
    assert result['requires_permutation']
    with pytest.raises(ContractError,match='resolved'):
        bind_coefficient_artifact('bad.m',basis,6,{'native':'ABISS'},
            {'finite':True,'resolved':False,'is_vector':False,'length':-1})


@pytest.mark.parametrize('left,right',[(['a','a'],['a','b']),(['a'],['b'])])
def test_cannot_permute_duplicate_or_different_basis(left,right):
    with pytest.raises(ContractError):
        ordered_permutation(left,right)


def test_zero_rules_have_explicit_lhs_coverage():
    assert validate_rule_coverage(['a','b'],['a','b'],['a'])['zero_rules']==1
    with pytest.raises(ContractError,match='explicit LHS'):
        validate_rule_coverage(['a','b'],['b'],['a'])
    with pytest.raises(ContractError,match='coverage'):
        validate_rule_coverage(['a','b'],['a'])


@pytest.mark.parametrize('update',[
    {'point':{'s':'87362/5','t':'-956'}}, {'D0':4},
    {'mass_order':['me','0','me','0']},
    {'propagators':['p1 + q1','q1','-p2 + q1','p1 - p3 + q1']},
    {'mass_values':{'me':'0'}}, {'scaling':{'I[1]':'2','I[2]':'1'}},
    {'normalization':{'prefactor_per_loop':'1','loops':1}},
    {'branch':{'variables':['s - I*delta','t - I*delta']}}])
def test_numerical_identity_rejects_each_physics_mismatch(update):
    with pytest.raises(ContractError,match='identity mismatch'):
        assert_numerical_identity(identity(**update),identity())


def test_epsilon_coverage_accepts_deeper_source_and_rejects_missing_orders():
    assert_numerical_identity(identity(),identity(epsilon_range=[-2,0]))
    with pytest.raises(ContractError,match='epsilon coverage'):
        assert_numerical_identity(identity(epsilon_range=[-2,0]),identity())
    with pytest.raises(ContractError,match='Incomplete'):
        NumericIdentity.from_dict({'family':'bubble'})


def test_legitimate_duplicate_subsets_merge_without_forbidding_catalogue_overlap():
    a=entry()
    b=deepcopy(a)
    b['source']='other.m'
    b['identity']['scaling']={'I[1]':'1'}
    b['identity']['epsilon_range']=[-2,0]
    b['coefficients']={k:v for k,v in b['coefficients'].items() if int(k)<=0}
    result=merge_numeric_entries([a,b,entry('I[2]')],(-2,2))
    assert len(result)==2
    assert result['I[1]']['sources']==['native.m','other.m']


@pytest.mark.parametrize('changed',['point','D0','coefficient','missing_coefficient'])
def test_duplicate_collisions_do_not_use_first_matching_rule(changed):
    a,b=entry(),entry()
    if changed=='point': b['identity']['point']['s']='87362/5'
    elif changed=='D0': b['identity']['D0']=4
    elif changed=='coefficient': b['coefficients']['0']='999'
    else: del b['coefficients']['0']
    with pytest.raises(ContractError):
        merge_numeric_entries([a,b])


@pytest.mark.parametrize('inspection',[
    {'finite':True,'resolved':False,'keys':['a']},
    {'finite':False,'resolved':True,'keys':['a']},
    {'finite':True,'resolved':True,'keys':[]},
])
def test_bad_part_never_publishes_or_clears_pending_cache(tmp_path,inspection):
    source=tmp_path/'part.m';source.write_text('{0}[[2]]')
    pending=tmp_path/'pendingcache';pending.mkdir()
    marker=pending/'resume';marker.write_text('keep')
    destination=tmp_path/'published.m'
    with pytest.raises(ContractError):
        publish_native_part(tmp_path,source,destination,inspection,['a'],pending_cache=pending)
    assert source.exists() and marker.read_text()=='keep'
    assert not destination.exists()


def test_valid_native_zero_part_publishes_with_manifest(tmp_path):
    source=tmp_path/'part.m';source.write_text('{a -> 0}')
    target=tmp_path/'published'/'part.m'
    result=publish_native_part(tmp_path,source,target,
        {'source':str(source),'finite':True,'resolved':True,'keys':['a'],'zero_keys':['a']},['a'])
    assert target.read_text()==source.read_text()
    assert Path(result['path']).exists()
    assert target.with_name('part.m.manifest.json').exists()
