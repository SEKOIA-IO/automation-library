"""SentinelOne data models for API responses."""

from typing import Any

from pydantic import BaseModel


class NetworkInterface(BaseModel):
    """SentinelOne Network Interface."""

    id: str
    name: str | None = None
    physical: str | None = None
    inet: list[str] | None = None
    inet6: list[str] | None = None
    gatewayMacAddress: str | None = None
    gatewayIp: str | None = None


class ActiveDirectory(BaseModel):
    """SentinelOne Active Directory information."""

    lastUserDistinguishedName: str | None = None
    lastUserMemberOf: list[str] | None = None
    computerDistinguishedName: str | None = None
    computerMemberOf: list[str] | None = None
    userPrincipalName: str | None = None
    mail: str | None = None


class Location(BaseModel):
    """SentinelOne Location."""

    id: str
    name: str
    scope: str


class Tag(BaseModel):
    """SentinelOne Tag."""

    id: str
    key: str
    value: str
    assignedAt: str | None = None
    assignedBy: str | None = None
    assignedById: str | None = None


class SentinelOneAgent(BaseModel):
    """SentinelOne Agent/Device.

    Represents a complete agent/device entity from the SentinelOne API.
    """

    id: str
    createdAt: str
    updatedAt: str
    groupUpdatedAt: str | None = None
    policyUpdatedAt: str | None = None
    accountId: str
    accountName: str | None = None
    siteId: str
    siteName: str | None = None
    groupId: str | None = None
    groupName: str | None = None
    licenseKey: str | None = None
    uuid: str
    agentVersion: str | None = None
    networkInterfaces: list[NetworkInterface] | None = None
    domain: str | None = None
    computerName: str | None = None
    osName: str | None = None
    osRevision: str | None = None
    osArch: str | None = None
    osUsername: str | None = None
    osStartTime: str | None = None
    osType: str | None = None
    totalMemory: int | None = None
    modelName: str | None = None
    machineType: str | None = None
    cpuId: str | None = None
    cpuCount: int | None = None
    coreCount: int | None = None
    externalIp: str | None = None
    groupIp: str | None = None
    activeThreats: int | None = None
    infected: bool | None = None
    threatRebootRequired: bool | None = None
    lastActiveDate: str | None = None
    isActive: bool | None = None
    isUpToDate: bool | None = None
    networkStatus: str | None = None
    registeredAt: str | None = None
    isPendingUninstall: bool | None = None
    isUninstalled: bool | None = None
    isDecommissioned: bool | None = None
    encryptedApplications: bool | None = None
    lastLoggedInUserName: str | None = None
    activeDirectory: ActiveDirectory | None = None
    scanStatus: str | None = None
    scanStartedAt: str | None = None
    scanFinishedAt: str | None = None
    scanAbortedAt: str | None = None
    fullDiskScanLastUpdatedAt: str | None = None
    mitigationMode: str | None = None
    mitigationModeSuspicious: str | None = None
    userActionsNeeded: list[str] | None = None
    missingPermissions: list[str] | None = None
    consoleMigrationStatus: str | None = None
    appsVulnerabilityStatus: str | None = None
    inRemoteShellSession: bool | None = None
    allowRemoteShell: bool | None = None
    locations: list[Location] | None = None
    locationType: str | None = None
    externalId: str | None = None
    serialNumber: str | None = None
    machineSid: str | None = None
    installerType: str | None = None
    rangerVersion: str | None = None
    rangerStatus: str | None = None
    lastIpToMgmt: str | None = None
    operationalState: str | None = None
    operationalStateExpiration: str | None = None
    remoteProfilingState: str | None = None
    remoteProfilingStateExpiration: str | None = None
    networkQuarantineEnabled: bool | None = None
    firewallEnabled: bool | None = None
    locationEnabled: bool | None = None
    cloudProviders: dict[str, Any] | None = None
    storageType: str | None = None
    storageName: str | None = None
    detectionState: str | None = None
    firstFullModeTime: str | None = None
    tags: dict[str, list[Tag]] | None = None
    showAlertIcon: bool | None = None
    lastSuccessfulScanDate: str | None = None
    proxyStates: dict[str, bool | None] | None = None
    containerizedWorkloadCounts: dict[str, int | None] | None = None
    hasContainerizedWorkload: bool | None = None
    isAdConnector: bool | None = None
    isHyperAutomate: bool | None = None
    activeProtection: list[str] | None = None
