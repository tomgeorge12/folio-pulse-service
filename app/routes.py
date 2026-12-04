from datetime import datetime, timezone
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .auth import get_api_user
from .calculations import calculate_account_metrics, calculate_account_snapshots
from .database import get_db
from .models import Account, AssetClass, Transaction, User, Valuation
from .schemas import (
    AccountCreate,
    AccountHistoryRead,
    AccountMetricsRead,
    AccountRead,
    AccountSnapshotRead,
    AccountUpdate,
    AssetClassCreate,
    AssetClassRead,
    AssetClassUpdate,
    TransactionCreate,
    TransactionRead,
    TransactionUpdate,
    ValuationCreate,
    ValuationRead,
    ValuationUpdate,
)


router = APIRouter(prefix="/api/v1", dependencies=[Depends(get_api_user)])


def _not_found(label: str) -> HTTPException:
    # The same response is used for missing and non-owned resources.
    return HTTPException(status_code=404, detail=f"{label} not found")


def _commit(db: Session) -> None:
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=409,
            detail="The record conflicts with existing data (for example, a duplicate valuation date).",
        ) from exc


def _asset_class_or_404(db: Session, asset_class_id: UUID, user_id: UUID) -> AssetClass:
    asset_class = db.scalar(
        select(AssetClass).where(
            AssetClass.id == asset_class_id,
            AssetClass.user_id == user_id,
        )
    )
    if asset_class is None:
        raise _not_found("Asset class")
    return asset_class


def _account_or_404(db: Session, account_id: UUID, user_id: UUID) -> Account:
    account = db.scalar(
        select(Account).where(Account.id == account_id, Account.user_id == user_id)
    )
    if account is None:
        raise _not_found("Account")
    return account


def _transaction_or_404(db: Session, transaction_id: UUID, user_id: UUID) -> Transaction:
    transaction = db.scalar(
        select(Transaction)
        .join(Account, Transaction.account_id == Account.id)
        .where(Transaction.id == transaction_id, Account.user_id == user_id)
    )
    if transaction is None:
        raise _not_found("Transaction")
    return transaction


def _valuation_or_404(db: Session, valuation_id: UUID, user_id: UUID) -> Valuation:
    valuation = db.scalar(
        select(Valuation)
        .join(Account, Valuation.account_id == Account.id)
        .where(Valuation.id == valuation_id, Account.user_id == user_id)
    )
    if valuation is None:
        raise _not_found("Valuation")
    return valuation


@router.get("/asset-classes", response_model=list[AssetClassRead], tags=["asset classes"])
def list_asset_classes(
    include_archived: bool = Query(default=False),
    user: User = Depends(get_api_user),
    db: Session = Depends(get_db),
):
    statement = select(AssetClass).where(AssetClass.user_id == user.id).order_by(AssetClass.name)
    if not include_archived:
        statement = statement.where(AssetClass.archived_at.is_(None))
    return db.scalars(statement).all()


@router.post(
    "/asset-classes",
    response_model=AssetClassRead,
    status_code=status.HTTP_201_CREATED,
    tags=["asset classes"],
)
def create_asset_class(
    payload: AssetClassCreate,
    user: User = Depends(get_api_user),
    db: Session = Depends(get_db),
):
    asset_class = AssetClass(user_id=user.id, **payload.model_dump())
    db.add(asset_class)
    _commit(db)
    db.refresh(asset_class)
    return asset_class


@router.patch("/asset-classes/{asset_class_id}", response_model=AssetClassRead, tags=["asset classes"])
def update_asset_class(
    asset_class_id: UUID,
    payload: AssetClassUpdate,
    user: User = Depends(get_api_user),
    db: Session = Depends(get_db),
):
    asset_class = _asset_class_or_404(db, asset_class_id, user.id)
    for key, value in payload.model_dump(exclude_unset=True).items():
        setattr(asset_class, key, value)
    _commit(db)
    db.refresh(asset_class)
    return asset_class


@router.post("/asset-classes/{asset_class_id}/archive", response_model=AssetClassRead, tags=["asset classes"])
def archive_asset_class(
    asset_class_id: UUID,
    user: User = Depends(get_api_user),
    db: Session = Depends(get_db),
):
    asset_class = _asset_class_or_404(db, asset_class_id, user.id)
    asset_class.archived_at = datetime.now(timezone.utc)
    _commit(db)
    db.refresh(asset_class)
    return asset_class


@router.delete("/asset-classes/{asset_class_id}", status_code=status.HTTP_204_NO_CONTENT, tags=["asset classes"])
def delete_asset_class(
    asset_class_id: UUID,
    user: User = Depends(get_api_user),
    db: Session = Depends(get_db),
) -> Response:
    asset_class = _asset_class_or_404(db, asset_class_id, user.id)
    db.delete(asset_class)
    _commit(db)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/accounts", response_model=list[AccountRead], tags=["accounts"])
def list_accounts(
    include_archived: bool = Query(default=False),
    asset_class_id: UUID | None = Query(default=None),
    user: User = Depends(get_api_user),
    db: Session = Depends(get_db),
):
    statement = select(Account).where(Account.user_id == user.id).order_by(Account.name)
    if not include_archived:
        statement = statement.where(Account.archived_at.is_(None))
    if asset_class_id:
        statement = statement.where(Account.asset_class_id == asset_class_id)
    return db.scalars(statement).all()


@router.post("/accounts", response_model=AccountRead, status_code=201, tags=["accounts"])
def create_account(
    payload: AccountCreate,
    user: User = Depends(get_api_user),
    db: Session = Depends(get_db),
):
    asset_class = _asset_class_or_404(db, payload.asset_class_id, user.id)
    if asset_class.archived_at is not None:
        raise HTTPException(status_code=409, detail="Cannot add an account to an archived asset class")
    account = Account(user_id=user.id, **payload.model_dump())
    db.add(account)
    _commit(db)
    db.refresh(account)
    return account


@router.patch("/accounts/{account_id}", response_model=AccountRead, tags=["accounts"])
def update_account(
    account_id: UUID,
    payload: AccountUpdate,
    user: User = Depends(get_api_user),
    db: Session = Depends(get_db),
):
    account = _account_or_404(db, account_id, user.id)
    changes = payload.model_dump(exclude_unset=True)
    if changes.get("asset_class_id"):
        asset_class = _asset_class_or_404(db, changes["asset_class_id"], user.id)
        if asset_class.archived_at is not None:
            raise HTTPException(status_code=409, detail="Cannot move an account to an archived asset class")
    for key, value in changes.items():
        setattr(account, key, value)
    _commit(db)
    db.refresh(account)
    return account


@router.post("/accounts/{account_id}/archive", response_model=AccountRead, tags=["accounts"])
def archive_account(
    account_id: UUID,
    user: User = Depends(get_api_user),
    db: Session = Depends(get_db),
):
    account = _account_or_404(db, account_id, user.id)
    account.archived_at = datetime.now(timezone.utc)
    _commit(db)
    db.refresh(account)
    return account


@router.delete("/accounts/{account_id}", status_code=status.HTTP_204_NO_CONTENT, tags=["accounts"])
def delete_account(
    account_id: UUID,
    user: User = Depends(get_api_user),
    db: Session = Depends(get_db),
) -> Response:
    account = _account_or_404(db, account_id, user.id)
    db.delete(account)
    _commit(db)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/accounts/{account_id}/transactions", response_model=list[TransactionRead], tags=["transactions"])
def list_transactions(
    account_id: UUID,
    user: User = Depends(get_api_user),
    db: Session = Depends(get_db),
):
    _account_or_404(db, account_id, user.id)
    return db.scalars(
        select(Transaction)
        .where(Transaction.account_id == account_id)
        .order_by(Transaction.date, Transaction.created_at)
    ).all()


@router.post("/accounts/{account_id}/transactions", response_model=TransactionRead, status_code=201, tags=["transactions"])
def create_transaction(
    account_id: UUID,
    payload: TransactionCreate,
    user: User = Depends(get_api_user),
    db: Session = Depends(get_db),
):
    _account_or_404(db, account_id, user.id)
    transaction = Transaction(account_id=account_id, **payload.model_dump())
    db.add(transaction)
    _commit(db)
    db.refresh(transaction)
    return transaction


@router.patch("/transactions/{transaction_id}", response_model=TransactionRead, tags=["transactions"])
def update_transaction(
    transaction_id: UUID,
    payload: TransactionUpdate,
    user: User = Depends(get_api_user),
    db: Session = Depends(get_db),
):
    transaction = _transaction_or_404(db, transaction_id, user.id)
    for key, value in payload.model_dump(exclude_unset=True).items():
        setattr(transaction, key, value)
    _commit(db)
    db.refresh(transaction)
    return transaction


@router.delete("/transactions/{transaction_id}", status_code=status.HTTP_204_NO_CONTENT, tags=["transactions"])
def delete_transaction(
    transaction_id: UUID,
    user: User = Depends(get_api_user),
    db: Session = Depends(get_db),
) -> Response:
    transaction = _transaction_or_404(db, transaction_id, user.id)
    db.delete(transaction)
    _commit(db)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/accounts/{account_id}/valuations", response_model=list[ValuationRead], tags=["valuations"])
def list_valuations(
    account_id: UUID,
    user: User = Depends(get_api_user),
    db: Session = Depends(get_db),
):
    _account_or_404(db, account_id, user.id)
    return db.scalars(
        select(Valuation).where(Valuation.account_id == account_id).order_by(Valuation.date)
    ).all()


@router.post("/accounts/{account_id}/valuations", response_model=ValuationRead, status_code=201, tags=["valuations"])
def create_valuation(
    account_id: UUID,
    payload: ValuationCreate,
    user: User = Depends(get_api_user),
    db: Session = Depends(get_db),
):
    _account_or_404(db, account_id, user.id)
    valuation = Valuation(account_id=account_id, **payload.model_dump())
    db.add(valuation)
    _commit(db)
    db.refresh(valuation)
    return valuation


@router.patch("/valuations/{valuation_id}", response_model=ValuationRead, tags=["valuations"])
def update_valuation(
    valuation_id: UUID,
    payload: ValuationUpdate,
    user: User = Depends(get_api_user),
    db: Session = Depends(get_db),
):
    valuation = _valuation_or_404(db, valuation_id, user.id)
    for key, value in payload.model_dump(exclude_unset=True).items():
        setattr(valuation, key, value)
    _commit(db)
    db.refresh(valuation)
    return valuation


@router.delete("/valuations/{valuation_id}", status_code=status.HTTP_204_NO_CONTENT, tags=["valuations"])
def delete_valuation(
    valuation_id: UUID,
    user: User = Depends(get_api_user),
    db: Session = Depends(get_db),
) -> Response:
    valuation = _valuation_or_404(db, valuation_id, user.id)
    db.delete(valuation)
    _commit(db)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


def _history_data(db: Session, account_id: UUID, user_id: UUID):
    _account_or_404(db, account_id, user_id)
    transactions = db.scalars(
        select(Transaction)
        .where(Transaction.account_id == account_id)
        .order_by(Transaction.date, Transaction.created_at)
    ).all()
    valuations = db.scalars(
        select(Valuation).where(Valuation.account_id == account_id).order_by(Valuation.date)
    ).all()
    return transactions, valuations


@router.get("/accounts/{account_id}/metrics", response_model=AccountMetricsRead, tags=["accounts"])
def account_metrics(
    account_id: UUID,
    user: User = Depends(get_api_user),
    db: Session = Depends(get_db),
):
    transactions, valuations = _history_data(db, account_id, user.id)
    return calculate_account_metrics(transactions, valuations)


@router.get("/accounts/{account_id}/snapshots", response_model=list[AccountSnapshotRead], tags=["accounts"])
def account_snapshots(
    account_id: UUID,
    user: User = Depends(get_api_user),
    db: Session = Depends(get_db),
):
    transactions, valuations = _history_data(db, account_id, user.id)
    return calculate_account_snapshots(transactions, valuations)


@router.get("/accounts/{account_id}/history", response_model=AccountHistoryRead, tags=["accounts"])
def account_history(
    account_id: UUID,
    user: User = Depends(get_api_user),
    db: Session = Depends(get_db),
):
    account = _account_or_404(db, account_id, user.id)
    transactions, valuations = _history_data(db, account_id, user.id)
    return {
        "account": account,
        "transactions": transactions,
        "valuations": valuations,
        "metrics": calculate_account_metrics(transactions, valuations),
        "snapshots": calculate_account_snapshots(transactions, valuations),
    }
