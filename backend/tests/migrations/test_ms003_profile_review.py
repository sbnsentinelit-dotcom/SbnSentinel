"""Profile rollout preflight on disposable organization records."""
import importlib.util
from pathlib import Path

import pytest
import sqlalchemy as sa
from pydantic import ValidationError

from app.schemas.organization import OrganizationProfile
from app.models.settings import SettingsModel


def profile(**changes):
    return dict({"name": "North Harbor", "legal_name": "North Harbor Limited", "display_name": "North Harbor",
                 "organization_code": "NORTH-01", "contact_person": "QA Contact", "contact_email": "qa@example.org",
                 "contact_phone": "+12025550123", "status": "Active", "country": "US",
                 "time_zone": "America/New_York"}, **changes)


@pytest.mark.parametrize("country,zone", [("AE", "Asia/Dubai"), ("GB", "Europe/London"),
                                          ("US", "America/New_York"), ("US", "America/Indiana/Knox"),
                                          ("US", "America/Phoenix"), ("US", "America/Adak"), ("US", "Pacific/Honolulu")])
def test_launch_country_zone_pairs(country, zone):
    assert OrganizationProfile(**profile(country=country, time_zone=zone)).time_zone == zone


@pytest.mark.parametrize("changes", [{"country": "US", "time_zone": "Europe/London"}, {"country": "UK"},
                                     {"country": "AE", "time_zone": "UTC"}, {"organization_code": "bad code"},
                                     {"contact_phone": "5550190"}, {"contact_email": "not-an-address"}])
def test_invalid_profile_rejected(changes):
    with pytest.raises(ValidationError):
        OrganizationProfile(**profile(**changes))


def test_phone_formatting_preserves_international_validation():
    for formatted in ("+971 50 123 4567", " +971\u00a050-123-4567 ", "+971501234567"):
        assert OrganizationProfile(**profile(contact_phone=formatted)).contact_phone == "+971501234567"
    for invalid in ("0501234567", "+0123456789", "+971ABC123", "+1234567890123456", "+971+50123"):
        with pytest.raises(ValidationError, match="country code and number"):
            OrganizationProfile(**profile(contact_phone=invalid))


def test_profile_review_identifies_missing_values_and_conflicts_without_writes(tmp_path, monkeypatch, capsys):
    script = Path(__file__).resolve().parents[2] / "scripts" / "ms003_profile_review.py"
    spec = importlib.util.spec_from_file_location("ms003_profile_review", script)
    review = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(review)
    url = "sqlite:///" + (tmp_path / "legacy.sqlite").as_posix()
    monkeypatch.setenv("DATABASE_URL", url)
    assert review.main() == 1 and not (tmp_path / "legacy.sqlite").exists()
    engine = sa.create_engine(url)
    table = sa.Table("organizations", sa.MetaData(), sa.Column("id", sa.String, primary_key=True),
                     *(sa.Column(key, sa.String) for key in OrganizationProfile.model_fields))
    with engine.begin() as conn:
        assert list(review.review(conn)) == ["Missing table: organizations"]
        conn.exec_driver_sql("CREATE TABLE organizations (id TEXT PRIMARY KEY, name TEXT)")
        conn.exec_driver_sql("INSERT INTO organizations VALUES ('legacy-a', 'Existing Name')")
        issues = list(review.review(conn))
        assert any("legacy-a" in item and "legal_name" in item for item in issues)
        assert conn.exec_driver_sql("SELECT name FROM organizations").scalar_one() == "Existing Name"
        conn.exec_driver_sql("DROP TABLE organizations")
        table.create(conn)
        conn.execute(table.insert(), [dict(id="a", **profile()), dict(id="b", **profile(name="NORTH   HARBOR"))])
    assert review.main() == 1
    output = capsys.readouterr().out
    assert "Organizations a and b: duplicate name" in output and "duplicate code" in output
    assert "qa@example.org" not in output
    with engine.begin() as conn:
        conn.execute(table.update().where(table.c.id == "b").values(name="Other clinic", organization_code="OTHER-01"))
    assert review.main() == 1
    with engine.begin() as conn:
        SettingsModel.__table__.create(conn)
        conn.execute(SettingsModel.__table__.insert(), [
            {"org_id": key, "practice_phone": profile()["contact_phone"], "language": "en"} for key in ("a", "b")
        ])
        assert list(review.review(conn)) == []
        conn.execute(SettingsModel.__table__.update().where(SettingsModel.org_id == "b").values(
            language="ar", practice_phone="+1 202 555 0123"))
        issues = list(review.review(conn))
        assert issues == ["Organization b: check preferences language", "Organization b: review organization settings phone"]
        assert conn.execute(sa.select(SettingsModel.language).where(SettingsModel.org_id == "b")).scalar_one() == "ar"
    assert review.main() == 1
    engine.dispose()
