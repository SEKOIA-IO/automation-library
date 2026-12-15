from sekoia_automation.action import Action

from .client import ApiClient
from .models import HostnameEntry, HostnamesResult


class GetHostnamesByIP(Action):
    """
    Action to analyze a HarfangLab job that lists the process
    """

    def run(self, arguments) -> dict:
        target_ip = arguments.get("target_ip", "")
        get_only_last_seen = arguments.get("get_only_last_seen", False)

        client: ApiClient = ApiClient(
            instance_url=self.module.configuration["url"], token=self.module.configuration["api_token"]
        )

        job_url = f"{client.instance_url}/api/data/endpoint/Agent/"
        params: dict = {"ipaddress": target_ip}

        response = client.get(url=job_url, params=params)
        response.raise_for_status()

        data = response.json()

        # Check if data is a dictionary with a key "results" or directly a list
        result = data.get("results") if isinstance(data, dict) else data

        hostnames = [HostnameEntry(**entry) for entry in result or []]  # type: ignore
        if get_only_last_seen and hostnames:
            # No agent may match the target IP: return an empty list instead of failing
            most_recent_hostname = max(hostnames, key=lambda x: x.lastseen)
            hostnames_result = HostnamesResult(hostnames=[most_recent_hostname])
        else:
            hostnames_result = HostnamesResult(hostnames=hostnames)

        return hostnames_result.model_dump()
