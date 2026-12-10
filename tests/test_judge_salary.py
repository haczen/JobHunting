from jobhunt import db
from jobhunt.judge.salary import check_salary, monthly_salary
from jobhunt.models import JobRaw


def job(i='target', **kwargs):
    data = dict(platform='job51', job_id=i, company='A', city='上海', title='Python 后端工程师', salary_text='10K')
    data.update(kwargs)
    return JobRaw(**data)


def test_monthly_conversion():
    assert monthly_salary(job(salary_text='12K·13薪')) == (13000, 13000)
    assert monthly_salary(job(salary_text='12K·14薪')) == (14000, 14000)
    assert monthly_salary(job(salary_text='120元/天')) == (2640, 2640)
    assert monthly_salary(job(salary_text='30元/小时')) == (5280, 5280)
    assert monthly_salary(job(salary_text='面议')) == (None, None)


def test_salary_distribution_and_boundaries():
    conn = db.connect()
    for i in range(4):
        db.upsert_job(conn, job(str(i), salary_text='10K', title='Python 开发'))
    db.upsert_job(conn, job('other', salary_text='100K', title='销售经理'))
    db.upsert_job(conn, job('city', salary_text='100K', city='北京'))
    assert check_salary(conn, job(salary_text='5K'))['level'] == '偏低'
    assert check_salary(conn, job(salary_text='10K'))['level'] == '正常'
    high = check_salary(conn, job(salary_text='30K'))
    assert high['level'] == '偏高' and high['sample_size'] == 4
    assert check_salary(conn, job(salary_text='面议'))['level'] == '样本不足'
    assert check_salary(conn, job(city='深圳'))['sample_size'] == 0
    conn.close()
