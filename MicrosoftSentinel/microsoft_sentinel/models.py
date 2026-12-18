from pydantic import BaseModel, Field
from typing import Optional, List, Dict, Any

from sekoia_automation.connector import DefaultConnectorConfiguration


class MicrosoftSentinelConfiguration(BaseModel):
    tenant_id: str = Field(..., description="Tenant ID")
    client_id: str = Field(..., description="Client ID ")
    client_secret: str = Field(description="Client Secret", json_schema_extra={"secret": True})
    subscription_id: str = Field(..., description="Subscription ID")
    resource_group: str = Field(..., description="Resource Group")
    workspace_name: str = Field(..., description="Workspace Name")


class MicrosoftSentinelConnectorConfiguration(DefaultConnectorConfiguration):
    chunk_size: int = 1000
    frequency: int = 60


class OwnerModel(BaseModel):
    additional_properties: Dict[str, Any]
    assigned_to: str | None = None
    email: str | None = None
    user_principal_name: str | None = None
    object_id: str | None = None


class AdditionalDataModel(BaseModel):
    additional_properties: Dict[str, Any]
    alerts_count: int | None = None
    bookmarks_count: int | None = None
    comments_count: int | None = None
    alert_product_names: List[str]
    tactics: List[str]


class MicrosoftSentinelResponseModel(BaseModel):
    additional_properties: Dict[str, Any]
    id: str
    name: str
    type: str
    system_data: Optional[str] = None
    etag: str
    additional_data: AdditionalDataModel
    classification: Optional[str] = None
    classification_comment: Optional[str] = None
    classification_reason: Optional[str] = None
    created_time_utc: Optional[str] = None
    description: Optional[str] = None
    first_activity_time_utc: Optional[str] = None
    incident_url: Optional[str] = None
    incident_number: Optional[int] = None
    labels: Optional[List[str]] = None
    last_activity_time_utc: Optional[str] = None
    last_modified_time_utc: Optional[str] = None
    owner: OwnerModel
    related_analytic_rule_ids: Optional[List[str]] = None
    severity: Optional[str] = None
    status: Optional[str] = None
    title: Optional[str] = None
    entities: Optional[List[Dict[str, Any]]] = None
