"""Authentication, password hashing, HS256 JWT, rate limiting, and single-admin bootstrap."""

import base64
from collections import defaultdict, deque
from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import json
import os
import secrets
import time
from typing import Any, Optional

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.exceptions import AppException
from app.core.logging import get_logger
from app.models.project import Project
from app.models.user import User
from app.schemas.auth import AdminUserRead, RegisterRequest

logger = get_logger(__name__)

_SCRYPT_N = 16384
_SCRYPT_R = 8
_SCRYPT_P = 1


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_decode(raw: str) -> bytes:
    pad = "=" * ((4 - len(raw) % 4) % 4)
    return base64.urlsafe_b64decode(raw + pad)


def hash_password(password: str) -> str:
    """Hash a password with per-user random salt using memory-hard scrypt."""
    salt = os.urandom(16)
    digest = hashlib.scrypt(
        password.encode("utf-8"), salt=salt, n=_SCRYPT_N, r=_SCRYPT_R, p=_SCRYPT_P
    )
    return f"scrypt${_b64url_encode(salt)}${_b64url_encode(digest)}"


def verify_password(password: str, stored_hash: str) -> bool:
    """Constant-time password verification against scrypt hash."""
    try:
        scheme, salt_b64, digest_b64 = stored_hash.split("$", 2)
        if scheme != "scrypt":
            return False
        salt = _b64url_decode(salt_b64)
        expected = _b64url_decode(digest_b64)
        actual = hashlib.scrypt(
            password.encode("utf-8"), salt=salt, n=_SCRYPT_N, r=_SCRYPT_R, p=_SCRYPT_P
        )
        return hmac.compare_digest(actual, expected)
    except Exception:
        return False


def create_access_token(
    user: User,
    settings: Settings,
    *,
    expires_delta: Optional[timedelta] = None,
) -> tuple[str, int]:
    """Create a signed HS256 JWT for the authenticated user."""
    now = datetime.now(timezone.utc)
    delta = expires_delta or timedelta(minutes=settings.jwt_access_token_expire_minutes)
    exp_dt = now + delta
    header = {"alg": "HS256", "typ": "JWT"}
    payload = {
        "sub": str(user.id),
        "role": user.role,
        "tv": user.token_version,
        "iat": int(now.timestamp()),
        "exp": int(exp_dt.timestamp()),
    }
    signing_input = (
        f"{_b64url_encode(json.dumps(header, separators=(',', ':')).encode('utf-8'))}."
        f"{_b64url_encode(json.dumps(payload, separators=(',', ':')).encode('utf-8'))}"
    )
    sig = hmac.new(
        settings.resolved_jwt_secret.encode("utf-8"),
        signing_input.encode("ascii"),
        hashlib.sha256,
    ).digest()
    return f"{signing_input}.{_b64url_encode(sig)}", max(1, int(delta.total_seconds()))


def decode_access_token(token: str, settings: Settings) -> dict[str, Any]:
    """Verify HS256 signature and expiration of a JWT access token."""
    try:
        parts = token.split(".")
        if len(parts) != 3:
            raise ValueError("Malformed JWT")
        header_b64, payload_b64, sig_b64 = parts
        header = json.loads(_b64url_decode(header_b64))
        if header.get("alg") != "HS256":
            raise ValueError("Unsupported JWT algorithm")
        signing_input = f"{header_b64}.{payload_b64}".encode("ascii")
        expected_sig = hmac.new(
            settings.resolved_jwt_secret.encode("utf-8"),
            signing_input,
            hashlib.sha256,
        ).digest()
        actual_sig = _b64url_decode(sig_b64)
        if not hmac.compare_digest(actual_sig, expected_sig):
            raise ValueError("Invalid signature")
        payload = json.loads(_b64url_decode(payload_b64))
        exp = int(payload.get("exp", 0))
        if int(datetime.now(timezone.utc).timestamp()) >= exp:
            raise AppException(
                message="Authentication session has expired.",
                code="TOKEN_EXPIRED",
                status_code=401,
            )
        return payload
    except AppException:
        raise
    except Exception as exc:
        raise AppException(
            message="Invalid authentication token.",
            code="INVALID_TOKEN",
            status_code=401,
        ) from exc


class AuthRateLimiter:
    """In-memory sliding-window rate limiter for auth endpoints."""

    def __init__(self) -> None:
        self._hits: dict[str, deque[float]] = defaultdict(deque)

    def check(self, key: str, *, max_attempts: int, window_seconds: int) -> None:
        now = time.monotonic()
        bucket = self._hits[key]
        cutoff = now - window_seconds
        while bucket and bucket[0] < cutoff:
            bucket.popleft()
        if len(bucket) >= max_attempts:
            raise AppException(
                message="Too many authentication attempts. Please wait and try again.",
                code="RATE_LIMIT_EXCEEDED",
                status_code=429,
            )
        bucket.append(now)

    def reset(self) -> None:
        self._hits.clear()


auth_rate_limiter = AuthRateLimiter()


class AuthService:
    """Handles single-admin bootstrap, registration, login, logout, and admin user management."""

    @staticmethod
    def ensure_bootstrap_admin(db: Session, settings: Settings) -> User:
        """Create the single administrator if absent and assign legacy unowned projects to it."""
        admin = db.scalar(select(User).where(User.role == "admin"))
        if admin is None:
            admin_email = (settings.admin_email or "admin@fixmate.local").strip().lower()
            raw_pw = (settings.admin_password or "").strip()
            if not raw_pw:
                if settings.app_env.lower() == "production":
                    raise RuntimeError(
                        "ADMIN_PASSWORD must be configured in production for initial administrator bootstrap."
                    )
                raw_pw = secrets.token_urlsafe(24)
            admin = User(
                full_name=settings.admin_full_name or "System Administrator",
                email=admin_email,
                password_hash=hash_password(raw_pw),
                role="admin",
                is_active=True,
                token_version=1,
            )
            db.add(admin)
            try:
                db.commit()
                db.refresh(admin)
                logger.info("Initialized single administrator account (email=%s)", admin.email)
            except IntegrityError:
                db.rollback()
                admin = db.scalar(select(User).where(User.role == "admin"))
                if admin is None:
                    raise

        # Assign any legacy pre-auth projects (owner_id IS NULL) to the single administrator
        legacy_projects = list(
            db.scalars(select(Project).where(Project.owner_id.is_(None))).all()  # type: ignore[arg-type]
        )
        if legacy_projects and admin is not None:
            for proj in legacy_projects:
                proj.owner_id = admin.id
            db.commit()
            logger.info(
                "Assigned %d existing project(s) to administrator id=%s",
                len(legacy_projects),
                admin.id,
            )
        assert admin is not None
        return admin

    @staticmethod
    def validate_password_strength(password: str, confirm_password: str) -> None:
        """Enforce password confirmation match and minimum complexity."""
        if password != confirm_password:
            raise AppException(
                message="Password and confirmation password do not match.",
                code="PASSWORD_MISMATCH",
                status_code=400,
            )
        if len(password) < 8 or not any(ch.isalpha() for ch in password) or not any(
            ch.isdigit() for ch in password
        ):
            raise AppException(
                message="Password must be at least 8 characters and include letters and numbers.",
                code="WEAK_PASSWORD",
                status_code=400,
            )

    @staticmethod
    def reset_admin_password(
        db: Session, new_password: str, confirm_password: str
    ) -> User:
        """Securely reset the single existing administrator's password and invalidate prior sessions."""
        AuthService.validate_password_strength(new_password, confirm_password)
        admin = db.scalar(select(User).where(User.role == "admin"))
        if admin is None:
            raise AppException(
                message="Administrator account does not exist in this database.",
                code="ADMIN_NOT_FOUND",
                status_code=404,
            )
        admin.password_hash = hash_password(new_password)
        admin.token_version += 1
        db.commit()
        db.refresh(admin)
        logger.info("Administrator password reset completed for id=%s (email=%s)", admin.id, admin.email)
        return admin

    @staticmethod
    def register_user(db: Session, payload: RegisterRequest) -> User:
        """Register a regular user account; forbids role escalation or admin creation."""
        if payload.role is not None and payload.role.strip().lower() != "user":
            raise AppException(
                message="Role escalation is not permitted during public registration.",
                code="ROLE_ESCALATION_FORBIDDEN",
                status_code=403,
            )
        AuthService.validate_password_strength(payload.password, payload.confirm_password)

        existing = db.scalar(select(User).where(User.email == payload.email))
        if existing is not None:
            raise AppException(
                message="An account with this email already exists.",
                code="DUPLICATE_EMAIL",
                status_code=409,
            )

        user = User(
            full_name=payload.full_name,
            email=payload.email,
            password_hash=hash_password(payload.password),
            role="user",
            is_active=True,
            token_version=1,
        )
        db.add(user)
        try:
            db.commit()
        except IntegrityError as exc:
            db.rollback()
            raise AppException(
                message="An account with this email already exists.",
                code="DUPLICATE_EMAIL",
                status_code=409,
            ) from exc
        db.refresh(user)
        return user

    @staticmethod
    def authenticate_user(db: Session, email: str, password: str) -> User:
        user = db.scalar(select(User).where(User.email == email.strip().lower()))
        if user is None or not verify_password(password, user.password_hash):
            raise AppException(
                message="Invalid email or password.",
                code="INVALID_CREDENTIALS",
                status_code=401,
            )
        if not user.is_active:
            raise AppException(
                message="This account has been deactivated by an administrator.",
                code="ACCOUNT_DISABLED",
                status_code=403,
            )
        return user

    @staticmethod
    def invalidate_user_sessions(db: Session, user: User) -> None:
        user.token_version += 1
        db.commit()

    @staticmethod
    def list_users_for_admin(db: Session, *, q: Optional[str] = None) -> list[AdminUserRead]:
        stmt = select(User).order_by(User.created_at.desc(), User.id.desc())
        users = list(db.scalars(stmt).all())
        if q and q.strip():
            needle = q.strip().lower()
            users = [
                u for u in users if needle in u.full_name.lower() or needle in u.email.lower()
            ]
        counts = dict(
            db.execute(
                select(Project.owner_id, func.count(Project.id)).group_by(Project.owner_id)
            ).all()
        )
        return [
            AdminUserRead(
                id=u.id,
                full_name=u.full_name,
                email=u.email,
                role=u.role,  # type: ignore[arg-type]
                is_active=u.is_active,
                created_at=u.created_at,
                project_count=int(counts.get(u.id, 0)),
            )
            for u in users
        ]

    @staticmethod
    def update_user_status_for_admin(
        db: Session, *, target_user_id: int, is_active: bool, acting_admin: User
    ) -> AdminUserRead:
        target = db.get(User, target_user_id)
        if target is None:
            raise AppException(
                message=f"User {target_user_id} was not found.",
                code="USER_NOT_FOUND",
                status_code=404,
            )
        if target.role == "admin" or target.id == acting_admin.id:
            raise AppException(
                message="The administrator account cannot be deactivated or modified.",
                code="ADMIN_PROTECTED",
                status_code=403,
            )
        target.is_active = is_active
        if not is_active:
            target.token_version += 1
        db.commit()
        db.refresh(target)
        proj_count = int(
            db.scalar(select(func.count(Project.id)).where(Project.owner_id == target.id)) or 0
        )
        return AdminUserRead(
            id=target.id,
            full_name=target.full_name,
            email=target.email,
            role=target.role,  # type: ignore[arg-type]
            is_active=target.is_active,
            created_at=target.created_at,
            project_count=proj_count,
        )
