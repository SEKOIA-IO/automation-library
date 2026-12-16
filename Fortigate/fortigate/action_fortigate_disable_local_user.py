from urllib.parse import quote

from fortigate.firewalls import FortigateFirewallsAction


class FortigateDisableLocalUserAction(FortigateFirewallsAction):
    """
    Action to disable a local user on a remote fortigate
    """

    def run(self, arguments: dict) -> dict:
        """
        Parameters
        ----------
        name: the fw local user account name (type string)

        Returns
        -------
        The name of the account (`name`) and the outcome on each firewall (`firewalls`).
        The action fails if the account could not be disabled on any firewall.
        """

        name = arguments["name"]

        payload: dict = {
            "json": {
                "status": "disable",
            }
        }

        # Encode the name, so that it can't change the path of the request (e.g. with a `/`)
        outcomes = self.request_firewalls("PUT", "user/local/" + quote(name, safe=""), payload)
        firewalls = self.report(f"disable the local user account {name}", outcomes)

        return {"name": name, "firewalls": firewalls}
