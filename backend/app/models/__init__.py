"""SQLAlchemy 2.0 ORM models registry (imported by Alembic and app startup)."""

from app.models.ads import AdProject, AdPromotion, CreativeMaterial
from app.models.auth import AuditLog, RoleTemplate, User, Workspace
from app.models.automation import AutomationActionLog, AutomationGlobalConfig, AutomationRule
from app.models.crm_leads import CapiEventLog, CrmOrder, CrmSyncState, UnifiedLead
from app.models.operations import BatchBuildTask, LlmConfig, OperationHistory
from app.models.platform import (
    AdAccount,
    AppCredential,
    OAuthToken,
    Project,
    TokenKeepaliveConfig,
    TokenRefreshLog,
)
from app.models.reports import (
    ReportAccountDaily,
    ReportMaterialDaily,
    ReportProjectDaily,
    ReportRealtimeSnapshot,
    SyncTask,
)

__all__ = [
    "Workspace",
    "User",
    "RoleTemplate",
    "AuditLog",
    "Project",
    "AppCredential",
    "OAuthToken",
    "AdAccount",
    "TokenKeepaliveConfig",
    "TokenRefreshLog",
    "AdProject",
    "AdPromotion",
    "CreativeMaterial",
    "ReportAccountDaily",
    "ReportProjectDaily",
    "ReportMaterialDaily",
    "ReportRealtimeSnapshot",
    "SyncTask",
    "UnifiedLead",
    "CrmOrder",
    "CapiEventLog",
    "CrmSyncState",
    "AutomationGlobalConfig",
    "AutomationRule",
    "AutomationActionLog",
    "OperationHistory",
    "BatchBuildTask",
    "LlmConfig",
]
