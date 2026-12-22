from fortigate.firewalls import FortigateFirewallsAction


class FortigateAddIPAction(FortigateFirewallsAction):
    """
    Action to Add an IP Address on a remote fortigate
    """

    def run(self, arguments: dict) -> dict:
        """
        Parameters
        ----------
        name: the fw address object name (type string)
        ip: the ip address to be blocked, (for ex: '1.1.1.1') (type string)
        associated_interface: interface of the object, leave blank for 'Any' (default: Any) (type string)
        comment: (default none) (type string)

        Returns
        -------
        The address object sent to the firewalls (`json`) and the outcome on each firewall (`firewalls`).
        The action fails if the address could not be added on any firewall.
        """

        name = arguments["name"]
        ip = arguments["ip"]
        associated_interface = arguments.get("associated_interface", "")
        comment = arguments.get("comment", "")

        payload: dict = {
            "json": {
                "type": "ipmask",
                "name": name,
                "subnet": ip + "/32",
                "associated-interface": associated_interface,
                "comment": comment,
            }
        }

        outcomes = self.request_firewalls("POST", "firewall/address/", payload)
        firewalls = self.report(f"add the IP address {ip}", outcomes)

        return {**payload, "firewalls": firewalls}
