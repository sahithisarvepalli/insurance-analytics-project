"""Seven claims, loaded into PostgreSQL and transformed, give the totals worked out by hand below."""

from __future__ import annotations

from io import StringIO

import pandas as pd
import pytest
import yaml

from src.load import load_from_client_csv
from src.transform import run_transform

_RUN_DATE = "2026-01-01"

# M1 is 30 and M2 is 61 on the run date. M3 has no birth date and no region.
_FILES = {
    "members": """member_id,dob,region
M1,1995-06-01,East
M2,1964-06-01,West
M3,,
""",
    "providers": """provider_id,in_network
P1,yes
P2,no
""",
    # Claim 4 is over $1,000, claim 5 was billed at 0 and claim 6 is a reversal.
    "claims": """claim_id,member_id,provider_id,service_date,diagnosis_code,procedure_code,billed_amount,allowed_amount,paid_amount
1,M1,P1,2025-01-15,I10,99213,200,150,100
2,M1,P1,2025-01-31,I10,99213,300,240,200
3,M1,P2,2025-02-01,E11,99213,1000,800,500
4,M2,P2,2025-02-28,I10,99213,4000,3000,1500
5,M3,P1,2025-03-01,M54,99213,0,0,50
6,M2,P2,2025-03-31,E11,99213,1000,900,-100
7,M1,P1,2025-01-10,I10,99213,100,80,30
""",
}

_EXPECTED = {
    "kpis": """age_band,member_region,in_network,claims,paid_total,paid_avg
19-30,East,False,1,500,500
19-30,East,True,3,330,110
60+,West,False,2,1400,700
,Unknown,True,1,50,50
""",
    "monthly": """month,member_region,in_network,claims,paid_total
2025-01-01,East,True,3,330
2025-02-01,East,False,1,500
2025-02-01,West,False,1,1500
2025-03-01,Unknown,True,1,50
2025-03-01,West,False,1,-100
""",
    "paid_to_billed": """member_region,in_network,claims,billed_total,allowed_total,paid_total,paid_to_billed_pct,allowed_ratio_pct
East,False,1,1000,800,500,50,80
East,True,3,600,470,330,55,78.33
Unknown,True,1,0,0,50,,
West,False,2,5000,3900,1400,28,78
""",
    "network_summary": """in_network,claims,paid_total,paid_avg,utilization_pct
False,3,1900,633.333333,42.86
True,4,380,95,57.14
""",
    "diagnosis_summary": """diagnosis_code,claims,paid_total,paid_avg,billed_total
I10,4,1830,457.5,4600
E11,2,400,200,2000
M54,1,50,50,0
""",
}


@pytest.mark.integration
def test_kpis_match_hand_worked_totals(empty_database, tmp_path):
    files = {role: str(tmp_path / f"{role}.csv") for role in _FILES}
    for role, content in _FILES.items():
        (tmp_path / f"{role}.csv").write_text(content)
    config = tmp_path / "acme.yaml"
    config.write_text(yaml.safe_dump({"client_id": "acme", "files": files}))

    load_from_client_csv(str(config), _RUN_DATE)
    out = tmp_path / "client" / "out"
    run_transform(str(out), _RUN_DATE)

    for name, expected in _EXPECTED.items():
        pd.testing.assert_frame_equal(
            pd.read_csv(out / f"{name}.csv"),
            pd.read_csv(StringIO(expected)),
            check_dtype=False,
            obj=name,
        )
