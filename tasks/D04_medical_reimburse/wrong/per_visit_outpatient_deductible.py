"""把门诊起付线按每次就诊单独扣，而不是按年度累计"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, per_visit_outpatient_deductible=True)
