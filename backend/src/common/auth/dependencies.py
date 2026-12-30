"""Auth dependencies for route protection."""

from fastapi import Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
from jose import jwt, JWTError
from sqlalchemy import Select, and_, event, or_, select
from sqlalchemy.orm import ORMExecuteState, Session, with_loader_criteria

from src.common.config import get_settings
from src.common.database.connection import get_db
from src.common.database.repositories.user_repo import UserRepository
from src.common.database.models import (
    Annotation,
    Answer,
    AnswerClaim,
    AnswerClaimScore,
    AnswerLabelOverride,
    AnswerScore,
    Job,
    Judge,
    KnowledgeBaseDocument,
    Persona,
    QAJob,
    Question,
    Snapshot,
    Target,
    TargetHttpAuthSecret,
    TargetRubric,
    User,
    WebDocument,
)

# Models with a direct target_id column. The session filter limits them to
# targets that the current user owns.
TARGET_OWNED_MODELS = (
    Job,
    Persona,
    Question,
    KnowledgeBaseDocument,
    WebDocument,
    Snapshot,
    TargetRubric,
    TargetHttpAuthSecret,
)

settings = get_settings()
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/v1/auth/login")


def get_current_user(
    token: str = Depends(oauth2_scheme),
    db: Session = Depends(get_db)
) -> User:
    """Get the current authenticated user from the JWT token."""
    credentials_exception = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Invalid or expired token",
        headers={"WWW-Authenticate": "Bearer"},
    )

    try:
        payload = jwt.decode(
            token,
            settings.jwt_secret_key,
            algorithms=[settings.jwt_algorithm]
        )
        user_id: str = payload.get("sub")
        if user_id is None:
            raise credentials_exception
    except JWTError:
        raise credentials_exception

    user = UserRepository.get_by_id(db, int(user_id))
    if user is None or not user.is_active:
        raise credentials_exception

    return user


def get_current_user_id(user: User = Depends(get_current_user)) -> int:
    """Get just the current user's ID."""
    return user.id


def require_admin(user: User = Depends(get_current_user)) -> User:
    """Require the current user to be an admin."""
    if not user.is_admin:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Admin access required"
        )
    return user


def get_scoped_db(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
) -> Session:
    """
    Get a database session with automatic user-scoping.

    For non-admin users, every query on a target or on data that belongs
    to a target returns only records owned by the current user.

    Admin users see all records.
    """
    # Store user info on session for the event listener to access
    db.info["current_user_id"] = user.id
    db.info["current_user_is_admin"] = user.is_admin
    return db


def _owned_target_ids(user_id: int) -> Select:
    """Build a subquery of target IDs owned by a user.

    Core tables are used so the ORM filter does not apply to its own subquery.

    Args:
        user_id: ID of the current user.

    Returns:
        A SELECT of owned target IDs.
    """
    targets = Target.__table__
    return select(targets.c.id).where(targets.c.user_id == user_id)


def _owned_ids(model: type, parent_column: str, parent_ids: Select) -> Select:
    """Build a subquery of a model's IDs whose parent is in ``parent_ids``.

    Args:
        model: ORM model whose IDs to select.
        parent_column: Name of the foreign key column on the model.
        parent_ids: SELECT of allowed parent IDs.

    Returns:
        A SELECT of allowed IDs of the model.
    """
    table = model.__table__
    return select(table.c.id).where(table.c[parent_column].in_(parent_ids))


def build_ownership_criteria(user_id: int) -> list:
    """Build loader criteria that limit every target-owned model to one user.

    Models with a ``target_id`` column are limited to owned targets. Models
    without one are limited through their parent row: answers and QA jobs
    through the snapshot, claims, scores, overrides and annotations through
    the answer, and claim scores through the claim.

    Args:
        user_id: ID of the current user.

    Returns:
        A list of ``with_loader_criteria`` options.
    """
    target_ids = _owned_target_ids(user_id)
    snapshot_ids = _owned_ids(Snapshot, "target_id", target_ids)
    rubric_ids = _owned_ids(TargetRubric, "target_id", target_ids)
    answer_ids = _owned_ids(Answer, "snapshot_id", snapshot_ids)
    claim_ids = _owned_ids(AnswerClaim, "answer_id", answer_ids)

    def criteria(model: type, condition) -> object:
        return with_loader_criteria(model, condition, include_aliases=True)

    options = [
        criteria(Target, Target.user_id == user_id),
        criteria(
            Judge,
            or_(
                Judge.user_id == user_id,
                and_(
                    Judge.user_id.is_(None),
                    or_(Judge.target_id.is_(None), Judge.target_id.in_(target_ids)),
                    or_(Judge.rubric_id.is_(None), Judge.rubric_id.in_(rubric_ids)),
                ),
            ),
        ),
    ]
    for model in TARGET_OWNED_MODELS:
        options.append(criteria(model, model.target_id.in_(target_ids)))
    options.extend([
        criteria(Answer, Answer.snapshot_id.in_(snapshot_ids)),
        criteria(QAJob, QAJob.snapshot_id.in_(snapshot_ids)),
        criteria(AnswerClaim, AnswerClaim.answer_id.in_(answer_ids)),
        criteria(AnswerScore, AnswerScore.answer_id.in_(answer_ids)),
        criteria(AnswerLabelOverride, AnswerLabelOverride.answer_id.in_(answer_ids)),
        criteria(Annotation, Annotation.answer_id.in_(answer_ids)),
        criteria(AnswerClaimScore, AnswerClaimScore.claim_id.in_(claim_ids)),
    ])
    return options


def _apply_user_filter(execute_state: ORMExecuteState) -> None:
    """Limit ORM statements in a scoped session to the current user's data.

    The filter applies to SELECT, UPDATE and DELETE statements. Targets must
    belong to the current user, and every model that belongs to a target is
    limited to owned targets, also when the model reaches its target through
    a parent row. Judges show the user's own judges and system judges that are
    not tied to another user's target or rubric. A row of another user is
    therefore not found, the same as a missing row.

    Admin sessions and sessions without a user, such as background jobs that
    open their own session, are not filtered.

    Args:
        execute_state: The SQLAlchemy ORM execute state.
    """
    session = execute_state.session

    user_id = session.info.get("current_user_id")
    is_admin = session.info.get("current_user_is_admin", False)

    if user_id is None or is_admin:
        return

    if not (execute_state.is_select or execute_state.is_update or execute_state.is_delete):
        return

    execute_state.statement = execute_state.statement.options(
        *build_ownership_criteria(user_id)
    )

event.listen(Session, "do_orm_execute", _apply_user_filter)
