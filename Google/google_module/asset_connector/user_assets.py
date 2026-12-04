from collections.abc import Generator
from functools import cached_property
from typing import Any

from googleapiclient.errors import HttpError
from pydantic import ValidationError
from sekoia_automation.asset_connector.models.ocsf.group import Group
from sekoia_automation.asset_connector.models.ocsf.user import UserOCSFModel

from google_module.asset_connector.base import GoogleWorkspaceAssetConnector, access_hint, is_access_denied
from google_module.asset_connector.mappers import UserMapper
from google_module.asset_connector.models import DirectoryGroup, DirectoryMember, DirectoryUser

# Key of the groups whose member is the whole customer, i.e. every user
EVERY_USER = "*"
USER_SCOPE = "https://www.googleapis.com/auth/admin.directory.user.readonly"
GROUP_SCOPE = "https://www.googleapis.com/auth/admin.directory.group.readonly"


def unique_groups(groups: list[Group]) -> list[Group]:
    """Drop repeated groups by uid, keeping the first occurrence."""
    seen: set[str | None] = set()
    unique = []
    for group in groups:
        if group.uid not in seen:
            seen.add(group.uid)
            unique.append(group)
    return unique


class GoogleWorkspaceUserAssetConnector(GoogleWorkspaceAssetConnector):
    """Collect Google Workspace users and their direct groups from the Admin SDK Directory API."""

    KIND = "user"
    ID_FIELD = "id"
    ACCESS_HINT = access_hint(USER_SCOPE, GROUP_SCOPE)

    CUSTOMER = "my_customer"

    _groups: dict[str, list[Group]]

    @cached_property
    def directory(self) -> Any:
        """Directory API client for users, acting as the configured Google Workspace administrator."""
        return self._build_service("admin", "directory_v1", USER_SCOPE)

    @cached_property
    def groups_directory(self) -> Any:
        """Directory API client for groups, with its own scope so a missing group scope does not block users."""
        return self._build_service("admin", "directory_v1", GROUP_SCOPE)

    def _groups_by_user(self) -> dict[str, list[Group]]:
        """Return the groups each user is a direct member of, groups of every user under `EVERY_USER`."""
        groups_by_user: dict[str, list[Group]] = {}
        directory = self.groups_directory
        for raw_group in self._list(directory.groups(), "groups", customer=self.CUSTOMER, maxResults=200):
            try:
                group = DirectoryGroup.model_validate(raw_group)
            except ValidationError as error:
                self.log(f"Skipping Google Workspace group {raw_group.get('id')}: {error!r}", level="warning")
                continue
            if group.directMembersCount == "0":
                continue
            ocsf_group = Group(uid=group.id, name=group.name or group.email, desc=group.description or None)
            try:
                for raw_member in self._list(directory.members(), "members", groupKey=group.id, maxResults=200):
                    member = DirectoryMember.model_validate(raw_member)
                    if member.type == "USER" and member.id:
                        groups_by_user.setdefault(member.id, []).append(ocsf_group)
                    elif member.type == "CUSTOMER":
                        groups_by_user.setdefault(EVERY_USER, []).append(ocsf_group)
            except HttpError as error:
                # Group deleted between groups.list and members.list, or a group the administrator cannot read
                if error.status_code == 404:
                    reason = "not found"
                elif is_access_denied(error):
                    reason = "access denied"
                else:
                    raise
                self.log(f"Skipping Google Workspace group {group.id}: {reason}", level="warning")
        return groups_by_user

    def _groups_or_none(self) -> dict[str, list[Group]]:
        """Groups by user, empty when access to groups is denied so users are still collected."""
        try:
            return self._groups_by_user()
        except Exception as error:
            if not is_access_denied(error):
                raise
            self.log(
                f"Collecting users without groups, groups access denied: {error!r}. {self.ACCESS_HINT}", level="error"
            )
            return {}

    def _raw_assets(self) -> Generator[dict[str, Any], None, None]:
        self._groups = self._groups_or_none()
        yield from self._list(self.directory.users(), "users", customer=self.CUSTOMER, maxResults=500)
        self._groups = {}  # Not kept in memory until the next cycle

    def _map(self, raw_asset: dict[str, Any]) -> UserOCSFModel:
        user = DirectoryUser.model_validate(raw_asset)
        groups = unique_groups(self._groups.get(user.id, []) + self._groups.get(EVERY_USER, []))
        return UserMapper(user, groups).map()

    def get_mapped_fields(self) -> dict[str, str]:
        """Return the Directory API -> OCSF field mapping used for schema-change fingerprinting."""
        return {
            "creationTime": "time",
            "id": "user.uid, user.account.uid",
            "primaryEmail": "user.name, user.email_addr, user.domain, user.account.name",
            "name.fullName": "user.full_name",
            "name.displayName": "user.display_name",
            "isEnrolledIn2Sv": "user.has_mfa",
            "isAdmin": "user.type",
            "isDelegatedAdmin": "user.type",
            "members.list.id": "user.groups",
            "organizations.name": "user.org.name",
            "orgUnitPath": "user.org.ou_name",
            "name.givenName": "user.ldap_person.given_name",
            "name.familyName": "user.ldap_person.surname",
            "organizations.title": "user.ldap_person.job_title",
            "organizations.department": "user.ldap_person.department",
            "organizations.location": "user.ldap_person.office_location",
            "externalIds.value": "user.ldap_person.employee_uid",
            "suspended": "enrichments.access_control.data.is_enabled",
            "archived": "enrichments.access_control.data.is_enabled",
            "lastLoginTime": "enrichments.access_control.data.last_logon",
        }
