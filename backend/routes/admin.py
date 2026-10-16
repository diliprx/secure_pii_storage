"""
Admin routes - User management, audit logs, statistics
"""
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session
from sqlalchemy import func
from typing import List
from pydantic import BaseModel

from db.session import get_pii_db, get_keys_db
from db.pii_db import (
    User, UserRole, LoginAttempt, PIIRecord, PIIFile, AuditLog,
    PasswordResetOTP, DeletionRequest, DeletionRequestStatus
)
from routes.auth import get_current_user
from routes.vault import shred_field_keys
from utils.logger import setup_logger

router = APIRouter()
logger = setup_logger()


def require_admin(current_user: User = Depends(get_current_user)) -> User:
    """Dependency to require admin role"""
    if current_user.role != UserRole.ADMIN:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Admin access required"
        )
    return current_user


def require_auditor_or_admin(current_user: User = Depends(get_current_user)) -> User:
    """Dependency to require auditor or admin role"""
    if current_user.role not in [UserRole.ADMIN, UserRole.AUDITOR]:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Auditor or Admin access required"
        )
    return current_user


@router.get("/users")
async def list_users(
    admin_user: User = Depends(require_admin),
    db: Session = Depends(get_pii_db)
):
    """List all users with their PII record counts (admin only)"""
    # specific fields and pii count
    users = db.query(
        User,
        func.count(PIIRecord.id).label("pii_count")
    ).outerjoin(PIIRecord).group_by(User.id).all()
    
    return {
        "users": [
            {
                "id": user.User.id,
                "email": user.User.email,
                "username": user.User.username,
                "role": user.User.role.value,
                "is_active": user.User.is_active,
                "is_locked": user.User.is_locked,
                "last_login": user.User.last_login.isoformat() + "Z" if user.User.last_login else None,
                "created_at": user.User.created_at.isoformat() + "Z",
                "pii_count": user.pii_count
            }
            for user in users
        ]
    }


@router.get("/users/{user_id}/graph")
async def get_user_graph(
    user_id: int,
    admin_user: User = Depends(require_admin),
    db: Session = Depends(get_pii_db)
):
    """Fetch user's PII record metadata for graph visualization (admin only)"""
    records = db.query(PIIRecord).filter(PIIRecord.user_id == user_id).all()
    
    return {
        "records": [
            {
                "id": r.id,
                "pii_type": r.pii_type,
                "type_label": r.type_label,
                "category": r.category,
                "label": r.label,
                "access_count": r.access_count,
                "last_accessed": r.last_accessed.isoformat() + "Z" if r.last_accessed else None,
                "created_at": r.created_at.isoformat() + "Z"
            }
            for r in records
        ]
    }


@router.delete("/users/{user_id}")
async def delete_user(
    user_id: int,
    admin_user: User = Depends(require_admin),
    db: Session = Depends(get_pii_db),
    keys_db: Session = Depends(get_keys_db)
):
    """Delete a user and all their associated data (admin only)"""
    try:
        # Prevent self-deletion
        if user_id == admin_user.id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Cannot delete your own admin account"
            )

        user = db.query(User).filter(User.id == user_id).first()
        if not user:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="User not found"
            )
        
        email = user.email

        # Crypto-shred every DEK the user owns before touching pii_db
        key_ids = [k for (k,) in db.query(PIIRecord.key_id).filter(PIIRecord.user_id == user_id).all()]
        key_ids += [k for (k,) in db.query(PIIFile.key_id).filter(PIIFile.user_id == user_id).all()]
        shredded = shred_field_keys(keys_db, key_ids)
        keys_db.commit()

        # Remove every child row that references users.id (no DB-level cascades exist)
        db.query(PIIRecord).filter(PIIRecord.user_id == user_id).delete(synchronize_session=False)
        db.query(PIIFile).filter(PIIFile.user_id == user_id).delete(synchronize_session=False)
        db.query(PasswordResetOTP).filter(PasswordResetOTP.user_id == user_id).delete(synchronize_session=False)
        db.query(DeletionRequest).filter(DeletionRequest.user_id == user_id).delete(synchronize_session=False)
        db.query(LoginAttempt).filter(LoginAttempt.email == email).delete(synchronize_session=False)
        # Keep the audit trail but detach it; AuditLog.email still records who it was
        db.query(AuditLog).filter(AuditLog.user_id == user_id).update(
            {AuditLog.user_id: None}, synchronize_session=False
        )

        # Expire cached backref collections so the ORM doesn't try to re-parent deleted rows
        db.expire(user)
        db.delete(user)
        db.commit()

        logger.info(f"Admin {admin_user.id} deleted user {user_id} ({shredded} keys shredded)")
        
        return {"success": True, "message": f"User {email} and all associated data deleted"}
    
    except HTTPException:
        raise
    except Exception as e:
        db.rollback()
        keys_db.rollback()
        logger.error(f"Delete user error: {str(e)}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to delete user"
        )


@router.put("/users/{user_id}/role")
async def update_user_role(
    user_id: int,
    role: str,
    admin_user: User = Depends(require_admin),
    db: Session = Depends(get_pii_db)
):
    """Update user role (admin only)"""
    try:
        user = db.query(User).filter(User.id == user_id).first()
        if not user:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="User not found"
            )
        
        # Validate role
        try:
            new_role = UserRole(role)
        except ValueError:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Invalid role"
            )
        
        # Privileged roles are provisioned only by the developer (backend/manage_accounts.py),
        # never through the API - so a compromised admin session can't mint new admins/auditors
        if new_role != UserRole.USER:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Admin and auditor roles can only be assigned by the developer"
            )

        # Prevent the last active admin from demoting themselves and locking everyone out
        if user_id == admin_user.id and new_role != UserRole.ADMIN:
            other_admins = db.query(func.count(User.id)).filter(
                User.role == UserRole.ADMIN,
                User.is_active == True,
                User.id != admin_user.id
            ).scalar()
            if not other_admins:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Cannot demote the last active administrator"
                )
        
        user.role = new_role
        db.commit()
        
        return {"success": True, "message": f"User role updated to {role}"}
    
    except HTTPException:
        raise
    except Exception as e:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to update user role"
        )


@router.get("/audit")
async def get_audit_logs(
    limit: int = 100,
    current_user: User = Depends(require_auditor_or_admin),
    db: Session = Depends(get_pii_db)
):
    """Get security audit logs (admin and auditor)"""
    # Get login attempts
    attempts = db.query(LoginAttempt).order_by(
        LoginAttempt.timestamp.desc()
    ).limit(limit).all()
    
    # Get general audit logs
    audit_entries = db.query(AuditLog).order_by(
        AuditLog.timestamp.desc()
    ).limit(limit).all()
    
    # Combine and convert
    logs = []
    
    # Add login attempts to logs
    for attempt in attempts:
        logs.append({
            "id": f"login-{attempt.id}",
            "email": attempt.email,
            "ip_address": attempt.ip_address,
            "user_agent": attempt.user_agent,
            "success": attempt.success,
            "event_type": "LOGIN_SUCCESS" if attempt.success else "LOGIN_FAILED",
            "description": "Successful authentication" if attempt.success else "Failed login attempt",
            "timestamp": attempt.timestamp.isoformat() + "Z"
        })
        
    # Add general audit entries to logs
    for entry in audit_entries:
        logs.append({
            "id": f"audit-{entry.id}",
            "email": entry.email or (entry.user.email if entry.user else "System"),
            "ip_address": entry.ip_address,
            "user_agent": entry.user_agent,
            "success": True,
            "event_type": entry.event_type,
            "description": entry.description,
            "timestamp": entry.timestamp.isoformat() + "Z"
        })
        
    # Sort combined logs by timestamp desc
    logs.sort(key=lambda x: x['timestamp'], reverse=True)
    
    return {
        "audit_logs": logs[:limit]
    }


@router.get("/statistics")
async def get_statistics(
    current_user: User = Depends(require_auditor_or_admin),
    db: Session = Depends(get_pii_db)
):
    """Get system statistics (admin only)"""
    total_users = db.query(func.count(User.id)).scalar()
    active_users = db.query(func.count(User.id)).filter(User.is_active == True).scalar()
    total_pii_records = db.query(func.count(PIIRecord.id)).scalar()
    total_login_attempts = db.query(func.count(LoginAttempt.id)).scalar()
    successful_logins = db.query(func.count(LoginAttempt.id)).filter(
        LoginAttempt.success == True
    ).scalar()
    
    # Get record distribution by category
    categories = db.query(
        PIIRecord.category,
        func.count(PIIRecord.id)
    ).group_by(PIIRecord.category).all()
    
    category_stats = {cat: count for cat, count in categories}
    
    return {
        "users": {
            "total": total_users,
            "active": active_users
        },
        "pii_records": {
            "total": total_pii_records,
            "by_category": category_stats
        },
        "login_attempts": {
            "total": total_login_attempts,
            "successful": successful_logins
        }
    }

@router.get("/deletion-requests")
async def list_deletion_requests(
    admin_user: User = Depends(require_admin),
    db: Session = Depends(get_pii_db)
):
    requests = db.query(DeletionRequest).order_by(DeletionRequest.created_at.desc()).all()
    return {
        "requests": [
            {
                "id": r.id,
                "user_id": r.user_id,
                "user_email": r.user.email,
                "reason": r.reason,
                "status": r.status.value,
                "created_at": r.created_at.isoformat() + "Z"
            }
            for r in requests
        ]
    }

class DeletionRequestUpdate(BaseModel):
    status: str

@router.put("/deletion-requests/{request_id}")
async def update_deletion_request(
    request_id: int,
    update_data: DeletionRequestUpdate,
    admin_user: User = Depends(require_admin),
    db: Session = Depends(get_pii_db)
):
    try:
        new_status = DeletionRequestStatus(update_data.status)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid status")
        
    req = db.query(DeletionRequest).filter(DeletionRequest.id == request_id).first()
    if not req:
        raise HTTPException(status_code=404, detail="Request not found")
        
    req.status = new_status
    db.commit()
    return {"success": True, "message": f"Request status updated to {new_status.value}"}
