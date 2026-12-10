import pytest
from jobhunt.judge.risk import score_risk, DEFAULT_WEIGHTS
from jobhunt.models import JobRaw


def job(text, **kw):
    data = dict(platform='job51', job_id='1', company='甲公司', title='职员', jd_text=text)
    data.update(kw)
    return JobRaw(**data)


CLEAN = '负责产品设计，具备相关经验，工作内容明确，正常工作时间，提供完善的劳动合同及福利保障。'


@pytest.mark.parametrize('code,text,extra', [
    ('R01', CLEAN + ' 需培训贷', {}),
    ('R02', CLEAN + ' 刷单兼职日结高薪', {}),
    ('R03', CLEAN + ' 无底薪纯提成', {}),
    ('R04', CLEAN + ' 缴纳押金和服装费', {}),
    ('R05', CLEAN + ' 招聘公司：乙公司', {}),
    ('R06', CLEAN, {'salary': {'level': '偏高', 'percentile': 98}}),
    ('R07', '负责开发', {}),
    ('R08', CLEAN + ' 请加微信沟通', {}),
    ('R09', CLEAN, {'changes': [{'kind': 'frequent_repost'}]}),
])
def test_rule_positive_and_negative(code, text, extra):
    assert code in {r['id'] for r in score_risk(job(text), **extra)['rules']}
    assert code not in {r['id'] for r in score_risk(job(CLEAN))['rules']}


def test_config_and_cap():
    assert score_risk(job(CLEAN), weights={'R07': 0})['score'] == 0
    assert score_risk(job('刷单先交费无底薪押金微信'), weights={'R01': 1000})['score'] == 100
    assert set(DEFAULT_WEIGHTS) == {f'R{i:02d}' for i in range(1, 10)}
    phone = score_risk(job(CLEAN + ' 详情联系 13800138000'))['rules']
    assert 'R08' in {r['id'] for r in phone}
    assert 'R08' not in {r['id'] for r in score_risk(job(CLEAN + ' 成立于 2013 年'))['rules']}
