from app.api.permissions import PermissionRouter
from fastapi import Depends, HTTPException, Query, Request, Response
from typing import Optional
from datetime import datetime, timezone
from sqlalchemy.orm import Session

from app.db.database import get_db
from app.api.finance_access import report_reader, report_writer, report_clinic, report_clinics, refuse
from app.models.financial_reporting import ReportSnapshotModel
from app.models.user import User
from app.services.financial_reporting_service import financial_reporting_service

router = PermissionRouter()


def _default_dates():
    start = datetime(2025, 1, 1, tzinfo=timezone.utc)
    end = datetime(2027, 12, 31, tzinfo=timezone.utc)
    return start, end


@router.get("/daily-receipts")
def get_daily_receipts(
    request: Request,
    clinic_id: Optional[str] = None,
    org_id: Optional[str] = None,
    days: int = Query(7, ge=1, le=31),
    currency: Optional[str] = Query(None),
    current_user: User = Depends(report_reader),
    db: Session = Depends(get_db),
):
    """Dashboard receipts for the selected clinic or authorized organization."""
    from datetime import timedelta
    from sqlalchemy import func
    from app.models.financial_reporting import FinancialPaymentReceiptModel
    from app.core.config import get_deployment_currency

    eff_currency = currency or get_deployment_currency()

    ids = report_clinics(request, db, current_user, org_id, clinic_id)
    if len(ids) == 1:
        clinic_id = ids[0]

    today = datetime.now(timezone.utc).date()
    first_day = today - timedelta(days=days - 1)
    day_col = func.date(FinancialPaymentReceiptModel.received_date)
    q = db.query(day_col, func.sum(FinancialPaymentReceiptModel.amount)).filter(
        FinancialPaymentReceiptModel.currency == eff_currency,
        FinancialPaymentReceiptModel.received_date >= datetime.combine(first_day, datetime.min.time()),
        FinancialPaymentReceiptModel.received_date < datetime.combine(today + timedelta(days=1), datetime.min.time()),
    )
    q = q.filter(FinancialPaymentReceiptModel.clinic_id.in_(ids))
    totals = {str(day): float(amount or 0.0) for day, amount in q.group_by(day_col).all()}
    series = []
    for offset in range(days):
        day = first_day + timedelta(days=offset)
        series.append({"date": day.isoformat(), "amount": round(totals.get(day.isoformat(), 0.0), 2)})
    return {"currency": eff_currency, "clinic_id": clinic_id, "days": series}


@router.get("/summary")
def get_owner_summary(
    target_clinic: str = Depends(report_clinic),
    start_date: Optional[datetime] = Query(None),
    end_date: Optional[datetime] = Query(None),
    currency: Optional[str] = Query(None),
    db: Session = Depends(get_db),
):
    s_date, e_date = start_date, end_date
    if not s_date or not e_date:
        def_s, def_e = _default_dates()
        s_date = s_date or def_s
        e_date = e_date or def_e

    from app.core.config import get_deployment_currency
    curr = currency or get_deployment_currency()

    return financial_reporting_service.generate_owner_summary(
        clinic_id=target_clinic,
        period_start=s_date,
        period_end=e_date,
        currency=curr,
        db=db,
    )


@router.get("/payer-summary")
def get_payer_summary(
    target_clinic: str = Depends(report_clinic),
    start_date: Optional[datetime] = Query(None),
    end_date: Optional[datetime] = Query(None),
    currency: Optional[str] = Query(None),
    db: Session = Depends(get_db),
):
    s_date, e_date = start_date, end_date
    if not s_date or not e_date:
        def_s, def_e = _default_dates()
        s_date = s_date or def_s
        e_date = e_date or def_e

    return financial_reporting_service.generate_payer_plan_summary(
        clinic_id=target_clinic,
        period_start=s_date,
        period_end=e_date,
        currency=currency,
        db=db,
    )


@router.get("/claim-register")
def get_claim_register(
    target_clinic: str = Depends(report_clinic),
    start_date: Optional[datetime] = Query(None),
    end_date: Optional[datetime] = Query(None),
    currency: Optional[str] = Query(None),
    db: Session = Depends(get_db),
):
    s_date, e_date = start_date, end_date
    if not s_date or not e_date:
        def_s, def_e = _default_dates()
        s_date = s_date or def_s
        e_date = e_date or def_e

    return financial_reporting_service.generate_claim_register(
        clinic_id=target_clinic,
        period_start=s_date,
        period_end=e_date,
        currency=currency,
        db=db,
    )


@router.get("/unpaid-lines")
def get_unpaid_lines(
    target_clinic: str = Depends(report_clinic),
    start_date: Optional[datetime] = Query(None),
    end_date: Optional[datetime] = Query(None),
    currency: Optional[str] = Query(None),
    db: Session = Depends(get_db),
):
    s_date, e_date = start_date, end_date
    if not s_date or not e_date:
        def_s, def_e = _default_dates()
        s_date = s_date or def_s
        e_date = e_date or def_e

    return financial_reporting_service.generate_unpaid_procedure_lines(
        clinic_id=target_clinic,
        period_start=s_date,
        period_end=e_date,
        currency=currency,
        db=db,
    )


@router.get("/denials")
def get_denials(
    target_clinic: str = Depends(report_clinic),
    start_date: Optional[datetime] = Query(None),
    end_date: Optional[datetime] = Query(None),
    currency: Optional[str] = Query(None),
    db: Session = Depends(get_db),
):
    s_date, e_date = start_date, end_date
    if not s_date or not e_date:
        def_s, def_e = _default_dates()
        s_date = s_date or def_s
        e_date = e_date or def_e

    return financial_reporting_service.generate_denials_and_rejections(
        clinic_id=target_clinic,
        period_start=s_date,
        period_end=e_date,
        currency=currency,
        db=db,
    )


@router.get("/reconciliation")
def get_reconciliation(
    target_clinic: str = Depends(report_clinic),
    start_date: Optional[datetime] = Query(None),
    end_date: Optional[datetime] = Query(None),
    currency: Optional[str] = Query(None),
    db: Session = Depends(get_db),
):
    s_date, e_date = start_date, end_date
    if not s_date or not e_date:
        def_s, def_e = _default_dates()
        s_date = s_date or def_s
        e_date = e_date or def_e

    return financial_reporting_service.generate_reconciliation_report(
        clinic_id=target_clinic,
        period_start=s_date,
        period_end=e_date,
        currency=currency,
        db=db,
    )


@router.get("/ageing")
def get_ageing(
    target_clinic: str = Depends(report_clinic),
    db: Session = Depends(get_db),
):
    return financial_reporting_service.generate_ageing_report(
        clinic_id=target_clinic,
        db=db,
    )


@router.get("/completeness")
def get_completeness(
    target_clinic: str = Depends(report_clinic),
    db: Session = Depends(get_db),
):
    return financial_reporting_service.generate_completeness_exceptions(
        clinic_id=target_clinic,
        db=db,
    )


@router.post("/snapshot", dependencies=[Depends(report_writer)])
def create_report_snapshot(
    report_code: str = Query(..., pattern="^FR0[1-8]$"),
    target_clinic: str = Depends(report_clinic),
    start_date: Optional[datetime] = Query(None),
    end_date: Optional[datetime] = Query(None),
    db: Session = Depends(get_db),
):
    s_date, e_date = start_date, end_date
    if not s_date or not e_date:
        def_s, def_e = _default_dates()
        s_date = s_date or def_s
        e_date = e_date or def_e

    snapshot = financial_reporting_service.create_snapshot(
        clinic_id=target_clinic,
        report_code=report_code,
        period_start=s_date,
        period_end=e_date,
        db=db,
    )
    return {
        "status": "Success",
        "snapshot_id": snapshot.snapshot_id,
        "run_key": snapshot.run_key,
        "revision": snapshot.revision,
        "completeness_status": snapshot.completeness_status,
    }


@router.get("/export/{snapshot_id}/csv")
def download_snapshot_csv(
    snapshot_id: str,
    request: Request,
    current_user: User = Depends(report_writer),
    db: Session = Depends(get_db),
):
    ids = report_clinics(request, db, current_user)
    snapshot = db.query(ReportSnapshotModel).filter(ReportSnapshotModel.snapshot_id == snapshot_id,
                                                    ReportSnapshotModel.clinic_id.in_(ids)).first()
    if snapshot is None:
        if not db.query(ReportSnapshotModel.snapshot_id).filter(ReportSnapshotModel.snapshot_id == snapshot_id).first():
            raise HTTPException(404, "Not found")
        refuse(request, db, current_user, 404, "report_snapshot", snapshot_id)
    csv_data = financial_reporting_service.export_csv(snapshot)
    return Response(
        content=csv_data,
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="report_{snapshot_id}.csv"'}
    )
