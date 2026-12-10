from jobhunt import db
from jobhunt.judge.analyze import analyze_job
from jobhunt.models import Intent, JobRaw, Profile, ProfileSkill


def job(**kw):
    data = dict(platform='job51', job_id='j', company='甲', title='Python 工程师', city='上海',
                salary_text='10K', jd_text='熟悉 Python 开发，有独立完成项目能力，正常工作时间，学历本科。')
    data.update(kw)
    return JobRaw(**data)


def test_analyze_default_and_bad():
    c = db.connect()
    profile = Profile(skills=[ProfileSkill(skill='Python')])
    result = analyze_job(c, job(), profile, Intent(city='上海'))
    assert result['verdict'] == '推荐'
    assert result['match']['hit_skills'] == ['python']
    assert set(result) == {'salary', 'risk', 'jd', 'changes', 'match', 'verdict', 'reasons', 'conclusion'}
    bad = analyze_job(c, job(jd_text='先交费培训贷，押金，无底薪纯提成，请加微信联系'))
    assert bad['verdict'] == '避开' and bad['risk']['score'] >= 60
    assert analyze_job(c, job(salary_text='面议', jd_text=''))['salary']['level'] == '样本不足'
    c.close()
