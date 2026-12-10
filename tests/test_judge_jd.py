from jobhunt.judge.jd import interpret_jd
from jobhunt.models import JobRaw


def job(**kw):
    data = dict(platform='job51', job_id='1', company='示例', title='工程师')
    data.update(kw)
    return JobRaw(**data)


def test_extract_and_llm():
    item = job(jd_text='本科及以上，3年以上经验，熟悉 Python 和 MySQL。\n熟悉 Docker 者优先。\n能适应高强度，抗压。', salary_text='面议')
    result = interpret_jd(item, lambda messages: '简洁摘要')
    assert result['hard_requirements']['degree'] == '本科'
    assert result['hard_requirements']['years'] == 3
    assert {'python', 'mysql'} <= set(result['hard_requirements']['skills'])
    assert 'docker' not in result['hard_requirements']['skills']
    assert result['bonus']
    assert {'能适应高强度', '抗压', '面议'} <= {s['term'] for s in result['hidden_signals']}
    assert result['llm_summary'] == '简洁摘要'


def test_empty_fallback():
    def fail(_):
        raise RuntimeError('offline')
    result = interpret_jd(job(), fail)
    assert result['hard_requirements']['skills'] == []
    assert result['bonus'] == [] and 'llm_summary' not in result
    assert 'llm_summary' not in interpret_jd(job())
