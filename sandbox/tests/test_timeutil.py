from collectpro.timeutil import business_date, utc_range_for_business_date


def test_business_date_daytime():
    assert business_date("2026-12-10T06:00:00Z") == "2026-12-10"


def test_business_date_after_ist_midnight():
    # 20:00 UTC is 01:30 IST the next day
    assert business_date("2026-12-10T20:00:00Z") == "2026-12-11"


def test_utc_range_for_business_date():
    assert utc_range_for_business_date("2026-12-11") == ("2026-12-10T18:30:00Z", "2026-12-11T18:30:00Z")
