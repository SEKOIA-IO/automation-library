import json
from typing import Any
from unittest.mock import patch
from urllib.parse import urljoin

import pytest

# Adjust the import path according to your project structure
from sekoiaio.operation_center.synchronize_assets_with_ad import (
    SynchronizeAssetsWithAD,
)


# Mock Module class to provide configuration to the action
class MockModule:
    def __init__(self, configuration: dict[str, Any]):
        self.configuration = configuration


# Test class
class TestSynchronizeAssetsWithAD:
    @pytest.fixture
    def action_instance(self):
        """
        Fixture to create an instance of the SynchronizeAssetsWithAD action
        with a mocked module configuration.
        """
        configuration = {
            "base_url": "https://api.example.com",
            "api_key": "test_api_key",
        }
        module = MockModule(configuration=configuration)
        action = SynchronizeAssetsWithAD()
        action.module = module
        return action

    @pytest.fixture
    def arguments(self):
        """
        Fixture to provide the necessary arguments for running the action.
        """
        return {
            "user_ad_data": {
                "username": "jdoe",
                "email": "jdoe@example.com",
                "department": "engineering",
            },
            "asset_synchronization_configuration": {
                "asset_name_field": "username",
                "detection_properties": {
                    "email": ["email"],
                    "department": ["department"],
                },
                "contextual_properties": {
                    "dept": "department",
                },
            },
            "community_uuid": "community-1234",
        }

    @pytest.fixture
    def arguments_with_file(self):
        """
        Fixture to provide the necessary arguments for running the action
        with a user_ad_file.
        """
        return {
            "user_ad_data_path": "path/to/user_ad_file.json",
            "asset_synchronization_configuration": {
                "asset_name_field": "username",
                "detection_properties": {
                    "email": ["email"],
                    "department": ["department"],
                },
                "contextual_properties": {
                    "dept": "department",
                },
            },
            "community_uuid": "community-1234",
        }

    def test_no_asset_found_and_create(self, requests_mock, action_instance, arguments):
        """
        Test the SynchronizeAssetsWithAD action for the scenario where multiple assets are found,
        and one of them is edited while merging the others.
        """
        # Extract configuration from the mock module
        base_url = action_instance.module.configuration["base_url"]

        # URLs
        assets_url = urljoin(base_url + "/", "v2/asset-management/assets")
        create_url = urljoin(base_url + "/", "v2/asset-management/assets")

        # Helper functions to match specific GET requests
        def match_asset_name(request):
            search_query = request.qs.get("search", [None])[0]
            also_search = "also_search_in_detection_properties" in request.qs
            return search_query == "jdoe" and not also_search

        def match_detection_properties(request):
            return request.qs.get("also_search_in_detection_properties", [None])[0] == "true"

        # Mock GET request for asset name search (should return one asset)
        requests_mock.get(
            assets_url,
            additional_matcher=match_asset_name,
            json={
                "total": 0,
                "items": [],
            },
            status_code=200,
        )

        # Mock GET request for detection properties (should return two additional assets)
        requests_mock.get(
            assets_url,
            additional_matcher=match_detection_properties,
            json={
                "total": 0,
                "items": [],
            },
            status_code=200,
        )

        # Mock PUT request to update the destination asset
        requests_mock.post(
            create_url,
            json={"uuid": "asset_uuid_in_response"},  # Assume successful update with empty response
            status_code=200,
        )

        # Execute the action
        resp = action_instance.run(arguments)
        response = resp["data"][0]

        # Assertions
        assert response["created_asset"] is True, "Asset should not be created since it exists."
        assert response["destination_asset"] == "asset_uuid_in_response", "Destination asset UUID mismatch."
        assert set(response["found_assets"]) == set(), "Found assets mismatch."

        # Verify that the correct number of requests were made
        # Expected Requests:
        # 1. GET asset name search
        # 2. 2 GET for all the detection properties search
        # 3. PUT update asset
        # 4. POST merge assets
        assert len(requests_mock.request_history) == 4, (
            f"Expected 4 HTTP requests, got {len(requests_mock.request_history)}."
        )

        # Optionally, verify the payloads of PUT and POST requests
        # Verify PUT request payload
        post_requests = [req for req in requests_mock.request_history if req.method == "POST"]
        assert len(post_requests) == 1, "Expected one POST request."
        post_request = post_requests[0]
        expected_post_payload = {
            "name": "jdoe",
            "description": "",
            "type": "account",
            "category": "user",
            "reviewed": True,
            "source": "manual",
            "props": {"dept": "engineering"},
            "atoms": {"email": ["jdoe@example.com"], "department": ["engineering"]},
            "community_uuid": "community-1234",
        }
        assert post_request.json() == expected_post_payload, "POST request payload mismatch."

    def test_one_asset_found_and_merge(self, requests_mock, action_instance, arguments):
        """
        Test the SynchronizeAssetsWithAD action for the scenario where multiple assets are found,
        and one of them is edited while merging the others.
        """
        # Extract configuration from the mock module
        base_url = action_instance.module.configuration["base_url"]

        # URLs
        assets_url = urljoin(base_url + "/", "v2/asset-management/assets")
        update_url = urljoin(base_url + "/", "v2/asset-management/assets/asset-uuid-1")

        # Helper functions to match specific GET requests
        def match_asset_name(request):
            search_query = request.qs.get("search", [None])[0]
            also_search = "also_search_in_detection_properties" in request.qs
            return search_query == "jdoe" and not also_search

        def match_detection_properties(request):
            return request.qs.get("also_search_in_detection_properties", [None])[0] == "true"

        # Mock GET request for asset name search (should return one asset)
        requests_mock.get(
            assets_url,
            additional_matcher=match_asset_name,
            json={
                "total": 1,
                "items": [{"uuid": "asset-uuid-1", "name": "jdoe", "atoms": []}],
            },
            status_code=200,
        )

        # Mock GET request for detection properties (should return two additional assets)
        requests_mock.get(
            assets_url,
            additional_matcher=match_detection_properties,
            json={
                "total": 0,
                "items": [],
            },
            status_code=200,
        )

        # Mock PUT request to update the destination asset
        requests_mock.put(
            update_url,
            json={},  # Assume successful update with empty response
            status_code=200,
        )

        # Execute the action
        resp = action_instance.run(arguments)
        response = resp["data"][0]

        # Assertions
        assert response["created_asset"] is False, "Asset should not be created since it exists."
        assert response["destination_asset"] == "asset-uuid-1", "Destination asset UUID mismatch."
        assert set(response["found_assets"]) == {"asset-uuid-1"}, "Found assets mismatch."

        # Verify that the correct number of requests were made
        # Expected Requests:
        # 1. GET asset name search
        # 2. 2 GET for all the detection properties search
        # 3. PUT update asset
        # 4. POST merge assets
        assert len(requests_mock.request_history) == 4, (
            f"Expected 4 HTTP requests, got {len(requests_mock.request_history)}."
        )

        # Optionally, verify the payloads of PUT and POST requests
        # Verify PUT request payload
        put_requests = [req for req in requests_mock.request_history if req.method == "PUT"]
        assert len(put_requests) == 1, "Expected one PUT request."
        put_request = put_requests[0]
        expected_put_payload = {
            "name": "jdoe",
            "description": "",
            "type": "account",
            "category": "user",
            "reviewed": True,
            "source": "manual",
            "props": {"dept": "engineering"},
            "atoms": {"email": ["jdoe@example.com"], "department": ["engineering"]},
        }
        assert put_request.json() == expected_put_payload, "PUT request payload mismatch."

    def test_multiple_assets_found_and_merge(self, requests_mock, action_instance, arguments):
        """
        Test the SynchronizeAssetsWithAD action for the scenario where multiple assets are found,
        and one of them is edited while merging the others.
        """
        # Extract configuration from the mock module
        base_url = action_instance.module.configuration["base_url"]

        # URLs
        assets_url = urljoin(base_url + "/", "v2/asset-management/assets")
        merge_url = urljoin(base_url + "/", "v2/asset-management/assets/merge")
        update_url = urljoin(base_url + "/", "v2/asset-management/assets/asset-uuid-1")

        # Helper functions to match specific GET requests
        def match_asset_name(request):
            search_query = request.qs.get("search", [None])[0]
            also_search = "also_search_in_detection_properties" in request.qs
            return search_query == "jdoe" and not also_search

        def match_detection_properties(request):
            return request.qs.get("also_search_in_detection_properties", [None])[0] == "true"

        # Mock GET request for asset name search (should return one asset)
        requests_mock.get(
            assets_url,
            additional_matcher=match_asset_name,
            json={
                "total": 1,
                "items": [{"uuid": "asset-uuid-1", "name": "jdoe", "atoms": []}],
            },
            status_code=200,
        )

        # Mock GET request for detection properties (should return two additional assets)
        requests_mock.get(
            assets_url,
            additional_matcher=match_detection_properties,
            json={
                "total": 2,
                "items": [
                    {"uuid": "asset-uuid-2", "name": "asset2", "atoms": []},
                    {"uuid": "asset-uuid-3", "name": "asset3", "atoms": []},
                ],
            },
            status_code=200,
        )

        # Mock PUT request to update the destination asset
        requests_mock.put(
            update_url,
            json={},  # Assume successful update with empty response
            status_code=200,
        )

        # Mock POST request to merge assets
        requests_mock.post(
            merge_url,
            json={},  # Assume successful merge with empty response
            status_code=200,
        )

        # Execute the action
        resp = action_instance.run(arguments)
        response = resp["data"][0]

        # Assertions
        assert response["created_asset"] is False, "Asset should not be created since it exists."
        assert response["destination_asset"] == "asset-uuid-1", "Destination asset UUID mismatch."
        assert set(response["found_assets"]) == {
            "asset-uuid-1",
            "asset-uuid-2",
            "asset-uuid-3",
        }, "Found assets mismatch."

        # Verify that the correct number of requests were made
        # Expected Requests:
        # 1. GET asset name search
        # 2. 2 GET for all the detection properties search
        # 3. PUT update asset
        # 4. POST merge assets
        assert len(requests_mock.request_history) == 5, (
            f"Expected 5 HTTP requests, got {len(requests_mock.request_history)}."
        )

        # Optionally, verify the payloads of PUT and POST requests
        # Verify PUT request payload
        put_requests = [req for req in requests_mock.request_history if req.method == "PUT"]
        assert len(put_requests) == 1, "Expected one PUT request."
        put_request = put_requests[0]
        expected_put_payload = {
            "name": "jdoe",
            "description": "",
            "type": "account",
            "category": "user",
            "reviewed": True,
            "source": "manual",
            "props": {"dept": "engineering"},
            "atoms": {"email": ["jdoe@example.com"], "department": ["engineering"]},
        }
        assert put_request.json() == expected_put_payload, "PUT request payload mismatch."

        # Verify POST merge request payload
        post_merge_requests = [
            req for req in requests_mock.request_history if req.method == "POST" and req.url.endswith("/merge")
        ]
        assert len(post_merge_requests) == 1, "Expected one POST merge request."
        post_merge = post_merge_requests[0].json()
        expected_merge_payload = {
            "destination": "asset-uuid-1",
            "sources": ["asset-uuid-3", "asset-uuid-2"],
        }
        # Assert 'destination' field is equal
        assert post_merge["destination"] == expected_merge_payload["destination"], "Destination mismatch."

        # Assert 'sources' list contains the same elements, regardless of order
        assert set(post_merge["sources"]) == set(expected_merge_payload["sources"]), "Sources mismatch."

    def test_using_user_ad_file(self, requests_mock, action_instance, arguments_with_file):
        """
        Test the SynchronizeAssetsWithAD action using user_ad_file to provide user AD data.
        """
        # Define the mock user AD data to be returned when reading the file
        mock_user_ad_data = [
            {
                "username": "asmith",
                "email": "asmith@example.com",
                "department": "marketing",
            },
            {
                "username": "bjones",
                "email": "bjones@example.com",
                "department": "sales",
            },
        ]

        # Patch the `json_argument` method to return the mock_user_ad_data
        with patch.object(SynchronizeAssetsWithAD, "json_argument", return_value=mock_user_ad_data) as mock_json_arg:
            # Extract configuration from the mock module
            base_url = action_instance.module.configuration["base_url"]

            # URLs
            assets_url = urljoin(base_url + "/", "v2/asset-management/assets")
            create_url = urljoin(base_url + "/", "v2/asset-management/assets")

            # Define how many times each GET request should be expected
            # For each user in the file, the action will:
            # 1. GET asset by name
            # 2. GET assets by detection properties (email and department)
            # Therefore, total GET requests = 2 * number of users
            # Additionally, POST requests to create assets and merge if necessary

            # Mock GET requests for asset name searches (all return no assets)
            def match_asset_name(request):
                search_query = request.qs.get("search", [None])[0]
                also_search = "also_search_in_detection_properties" in request.qs
                return search_query in {"asmith", "bjones"} and not also_search

            requests_mock.get(
                assets_url,
                additional_matcher=match_asset_name,
                json={
                    "total": 0,
                    "items": [],
                },
                status_code=200,
            )

            # Mock GET requests for detection properties (all return no assets)
            def match_detection_properties(request):
                return request.qs.get("also_search_in_detection_properties", [None])[0] == "true"

            requests_mock.get(
                assets_url,
                additional_matcher=match_detection_properties,
                json={
                    "total": 0,
                    "items": [],
                },
                status_code=200,
            )

            # Mock POST requests to create new assets
            # Assuming two assets will be created
            create_responses = [
                {"uuid": "asset-uuid-asmith"},
                {"uuid": "asset-uuid-bjones"},
            ]

            # Use a side effect to return different responses for each POST create
            requests_mock.post(
                create_url,
                json=create_responses.pop(0),
                status_code=200,
            )
            requests_mock.post(
                create_url,
                json=create_responses.pop(0),
                status_code=200,
            )

            # Mock POST requests to merge assets (no sources to merge in this case)
            # Since no existing assets were found, no merge should occur
            # Therefore, no POST merge requests are expected

            # Execute the action
            resp = action_instance.run(arguments_with_file)
            response = resp["data"]

            # Assertions
            assert len(response) == 2, "Expected two response items for two users."
            # Check first user response
            response_item_1 = response[0]
            assert response_item_1["created_asset"] is True, "Asset for asmith should be created."
            assert response_item_1["destination_asset"] in [
                "asset-uuid-asmith",
                "asset-uuid-bjones",
            ], "Destination asset UUID for asmith mismatch."
            assert response_item_1["found_assets"] == [], "Found assets for asmith should be empty."

            # Check second user response
            response_item_2 = response[1]
            assert response_item_2["created_asset"] is True, "Asset for bjones should be created."
            assert response_item_2["destination_asset"] in [
                "asset-uuid-asmith",
                "asset-uuid-bjones",
            ], "Destination asset UUID for bjones mismatch."
            assert response_item_2["found_assets"] == [], "Found assets for bjones should be empty."

            assert len(requests_mock.request_history) == 8, (
                f"Expected 6 HTTP requests, got {len(requests_mock.request_history)}."
            )

            # Verify that `json_argument` was called once with the correct parameters
            mock_json_arg.assert_called_once_with("user_ad_data", arguments_with_file)

            # Verify the payloads of POST create requests
            post_create_requests = [
                req for req in requests_mock.request_history if req.method == "POST" and not req.url.endswith("/merge")
            ]
            assert len(post_create_requests) == 2, "Expected two POST create requests."

            expected_post_create_payloads = [
                {
                    "name": "asmith",
                    "description": "",
                    "type": "account",
                    "category": "user",
                    "reviewed": True,
                    "source": "manual",
                    "props": {"dept": "marketing"},
                    "atoms": {"email": ["asmith@example.com"], "department": ["marketing"]},
                    "community_uuid": "community-1234",
                },
                {
                    "name": "bjones",
                    "description": "",
                    "type": "account",
                    "category": "user",
                    "reviewed": True,
                    "source": "manual",
                    "props": {"dept": "sales"},
                    "atoms": {"email": ["bjones@example.com"], "department": ["sales"]},
                    "community_uuid": "community-1234",
                },
            ]

            for req, expected_payload in zip(post_create_requests, expected_post_create_payloads, strict=False):
                assert req.json() == expected_payload, (
                    f"POST create request payload mismatch for {expected_payload['name']}."
                )

    def test_get_assets_non_json_response_sets_action_error(self, requests_mock, action_instance, arguments):
        base_url = action_instance.module.configuration["base_url"]
        assets_url = urljoin(base_url + "/", "v2/asset-management/assets")

        def match_asset_name(request):
            search_query = request.qs.get("search", [None])[0]
            also_search = "also_search_in_detection_properties" in request.qs
            return search_query == "jdoe" and not also_search

        requests_mock.get(
            assets_url,
            additional_matcher=match_asset_name,
            text="Gateway Timeout",
            headers={"Content-Type": "text/html"},
            status_code=200,
            reason="OK",
        )

        resp = action_instance.run(arguments)

        assert resp is None
        assert action_instance.error_message is not None
        assert "Expected JSON response for GET assets" in action_instance.error_message
        assert "Gateway Timeout" in action_instance.error_message
        assert action_instance.logs
        assert any(
            log["level"] == "error" and "Expected JSON response for GET assets" in log["message"]
            for log in action_instance.logs
        )

    def test_missing_asset_name_returns_error(self, requests_mock, action_instance, arguments):
        """Test error when asset_name_field value is missing in user_ad_data."""
        arguments["user_ad_data"] = {"email": "test@example.com"}  # Missing 'username'

        resp = action_instance.run(arguments)

        assert resp is None
        assert action_instance.error_message is not None
        assert "does not contain the asset_name_field" in action_instance.error_message

    def test_missing_module_configuration_returns_error(self, action_instance, arguments):
        action_instance.module.configuration["base_url"] = ""

        resp = action_instance.run(arguments)

        assert resp is None
        assert action_instance.error_message is not None
        assert "Configuration must include base_url and api_key." in action_instance.error_message

    def test_missing_asset_name_field_configuration_returns_error(self, action_instance, arguments):
        arguments["asset_synchronization_configuration"].pop("asset_name_field")

        resp = action_instance.run(arguments)

        assert resp is None
        assert action_instance.error_message is not None
        assert "Configuration must include asset_name_field." in action_instance.error_message

    def test_get_assets_http_error_sets_error(self, requests_mock, action_instance):
        base_url = action_instance.module.configuration["base_url"]
        assets_url = urljoin(base_url + "/", "v2/asset-management/assets")
        requests_mock.get(assets_url, status_code=500, text="boom", reason="Server Error")

        resp = action_instance.get_assets("jdoe", community_uuid="community-1234")

        assert resp is None
        assert action_instance.error_message is not None
        assert "HTTP GET request failed" in action_instance.error_message

    def test_post_request_http_error_sets_error(self, requests_mock, action_instance):
        base_url = action_instance.module.configuration["base_url"]
        endpoint = "v2/asset-management/assets"
        requests_mock.post(urljoin(base_url + "/", endpoint), status_code=500, text="boom", reason="Server Error")

        resp = action_instance.post_request(endpoint, json.dumps({"name": "jdoe"}))

        assert resp is None
        assert action_instance.error_message is not None
        assert "HTTP POST request failed" in action_instance.error_message

    def test_put_request_http_error_sets_error(self, requests_mock, action_instance):
        base_url = action_instance.module.configuration["base_url"]
        endpoint = "v2/asset-management/assets/asset-uuid-1"
        requests_mock.put(urljoin(base_url + "/", endpoint), status_code=500, text="boom", reason="Server Error")

        action_instance.put_request(endpoint, json.dumps({"name": "jdoe"}))

        assert action_instance.error_message is not None
        assert "HTTP PUT request failed" in action_instance.error_message

    def test_merge_assets_http_error_sets_error(self, requests_mock, action_instance):
        base_url = action_instance.module.configuration["base_url"]
        endpoint = "v2/asset-management/assets/merge"
        requests_mock.post(urljoin(base_url + "/", endpoint), status_code=500, text="boom", reason="Server Error")

        action_instance.merge_assets("asset-uuid-1", ["asset-uuid-2"])

        assert action_instance.error_message is not None
        assert "HTTP POST merge request failed" in action_instance.error_message

    def test_detection_property_lookup_error_aborts(self, requests_mock, action_instance, arguments):
        base_url = action_instance.module.configuration["base_url"]
        assets_url = urljoin(base_url + "/", "v2/asset-management/assets")

        def match_asset_name(request):
            return (
                request.qs.get("search", [None])[0] == "jdoe"
                and "also_search_in_detection_properties" not in request.qs
            )

        def match_detection(request):
            return request.qs.get("also_search_in_detection_properties", [None])[0] == "true"

        requests_mock.get(
            assets_url,
            additional_matcher=match_asset_name,
            json={"total": 1, "items": [{"uuid": "asset-uuid-1", "name": "jdoe", "atoms": []}]},
            status_code=200,
        )
        requests_mock.get(
            assets_url,
            additional_matcher=match_detection,
            status_code=500,
            text="boom",
            reason="Server Error",
        )

        resp = action_instance.run(arguments)

        assert resp is None
        assert action_instance.error_message is not None
        assert "HTTP GET request failed" in action_instance.error_message

    def test_put_failure_aborts_run(self, requests_mock, action_instance, arguments):
        base_url = action_instance.module.configuration["base_url"]
        assets_url = urljoin(base_url + "/", "v2/asset-management/assets")
        update_url = urljoin(base_url + "/", "v2/asset-management/assets/asset-uuid-1")

        def match_asset_name(request):
            return (
                request.qs.get("search", [None])[0] == "jdoe"
                and "also_search_in_detection_properties" not in request.qs
            )

        def match_detection(request):
            return request.qs.get("also_search_in_detection_properties", [None])[0] == "true"

        requests_mock.get(
            assets_url,
            additional_matcher=match_asset_name,
            json={"total": 1, "items": [{"uuid": "asset-uuid-1", "name": "jdoe", "atoms": []}]},
            status_code=200,
        )
        requests_mock.get(
            assets_url,
            additional_matcher=match_detection,
            json={"total": 0, "items": []},
            status_code=200,
        )
        requests_mock.put(update_url, status_code=500, text="boom", reason="Server Error")

        resp = action_instance.run(arguments)

        assert resp is None
        assert action_instance.error_message is not None
        assert "HTTP PUT request failed" in action_instance.error_message

    def test_unexpected_asset_name_search_response_aborts(self, requests_mock, action_instance, arguments):
        base_url = action_instance.module.configuration["base_url"]
        assets_url = urljoin(base_url + "/", "v2/asset-management/assets")

        def match_asset_name(request):
            return (
                request.qs.get("search", [None])[0] == "jdoe"
                and "also_search_in_detection_properties" not in request.qs
            )

        requests_mock.get(
            assets_url,
            additional_matcher=match_asset_name,
            json={"total": 1, "items": [{"uuid": "asset-uuid-1", "name": "someone-else", "atoms": []}]},
            status_code=200,
        )
        requests_mock.get(
            assets_url,
            additional_matcher=lambda request: (
                request.qs.get("also_search_in_detection_properties", [None])[0] == "true"
            ),
            json={"total": 0, "items": []},
            status_code=200,
        )

        resp = action_instance.run(arguments)

        assert resp is None
        assert action_instance.error_message is not None
        assert "Unexpected asset name search response" in action_instance.error_message

    def test_create_asset_http_error_aborts(self, requests_mock, action_instance, arguments):
        base_url = action_instance.module.configuration["base_url"]
        assets_url = urljoin(base_url + "/", "v2/asset-management/assets")

        def match_asset_name(request):
            return (
                request.qs.get("search", [None])[0] == "jdoe"
                and "also_search_in_detection_properties" not in request.qs
            )

        def match_detection(request):
            return request.qs.get("also_search_in_detection_properties", [None])[0] == "true"

        requests_mock.get(
            assets_url, additional_matcher=match_asset_name, json={"total": 0, "items": []}, status_code=200
        )
        requests_mock.get(
            assets_url, additional_matcher=match_detection, json={"total": 0, "items": []}, status_code=200
        )
        requests_mock.post(assets_url, status_code=500, text="boom", reason="Server Error")

        resp = action_instance.run(arguments)

        assert resp is None
        assert action_instance.error_message is not None
        assert "HTTP POST request failed" in action_instance.error_message

    def test_create_asset_missing_uuid_aborts(self, requests_mock, action_instance, arguments):
        base_url = action_instance.module.configuration["base_url"]
        assets_url = urljoin(base_url + "/", "v2/asset-management/assets")

        def match_asset_name(request):
            return (
                request.qs.get("search", [None])[0] == "jdoe"
                and "also_search_in_detection_properties" not in request.qs
            )

        def match_detection(request):
            return request.qs.get("also_search_in_detection_properties", [None])[0] == "true"

        requests_mock.get(
            assets_url, additional_matcher=match_asset_name, json={"total": 0, "items": []}, status_code=200
        )
        requests_mock.get(
            assets_url, additional_matcher=match_detection, json={"total": 0, "items": []}, status_code=200
        )
        requests_mock.post(assets_url, json={}, status_code=200)

        resp = action_instance.run(arguments)

        assert resp is None
        assert action_instance.error_message is not None
        assert "Asset creation response does not contain uuid." in action_instance.error_message

    def test_merge_failure_after_creation_aborts(self, requests_mock, action_instance, arguments):
        base_url = action_instance.module.configuration["base_url"]
        assets_url = urljoin(base_url + "/", "v2/asset-management/assets")
        merge_url = urljoin(base_url + "/", "v2/asset-management/assets/merge")

        def match_asset_name(request):
            return (
                request.qs.get("search", [None])[0] == "jdoe"
                and "also_search_in_detection_properties" not in request.qs
            )

        def match_detection(request):
            return request.qs.get("also_search_in_detection_properties", [None])[0] == "true"

        requests_mock.get(
            assets_url, additional_matcher=match_asset_name, json={"total": 0, "items": []}, status_code=200
        )
        requests_mock.get(
            assets_url,
            additional_matcher=match_detection,
            json={"total": 1, "items": [{"uuid": "asset-uuid-2", "name": "other"}]},
            status_code=200,
        )
        requests_mock.post(assets_url, json={"uuid": "asset-uuid-1"}, status_code=200)
        requests_mock.post(merge_url, status_code=500, text="boom", reason="Server Error")

        resp = action_instance.run(arguments)

        assert resp is None
        assert action_instance.error_message is not None
        assert "HTTP POST merge request failed" in action_instance.error_message

    def test_multiple_assets_with_same_name_aborts(self, requests_mock, action_instance, arguments):
        base_url = action_instance.module.configuration["base_url"]
        assets_url = urljoin(base_url + "/", "v2/asset-management/assets")

        def match_asset_name(request):
            return (
                request.qs.get("search", [None])[0] == "jdoe"
                and "also_search_in_detection_properties" not in request.qs
            )

        requests_mock.get(
            assets_url,
            additional_matcher=match_asset_name,
            json={"total": 2, "items": [{"uuid": "asset-uuid-1"}, {"uuid": "asset-uuid-2"}]},
            status_code=200,
        )
        requests_mock.get(
            assets_url,
            additional_matcher=lambda request: (
                request.qs.get("also_search_in_detection_properties", [None])[0] == "true"
            ),
            json={"total": 0, "items": []},
            status_code=200,
        )

        resp = action_instance.run(arguments)

        assert resp is None
        assert action_instance.error_message is not None
        assert "Unexpected asset name search response" in action_instance.error_message

    def test_merge_failure_for_existing_asset_aborts(self, requests_mock, action_instance, arguments):
        base_url = action_instance.module.configuration["base_url"]
        assets_url = urljoin(base_url + "/", "v2/asset-management/assets")
        merge_url = urljoin(base_url + "/", "v2/asset-management/assets/merge")

        def match_asset_name(request):
            return (
                request.qs.get("search", [None])[0] == "jdoe"
                and "also_search_in_detection_properties" not in request.qs
            )

        def match_detection(request):
            return request.qs.get("also_search_in_detection_properties", [None])[0] == "true"

        requests_mock.get(
            assets_url,
            additional_matcher=match_asset_name,
            json={"total": 1, "items": [{"uuid": "asset-uuid-1", "name": "jdoe", "atoms": []}]},
            status_code=200,
        )
        requests_mock.get(
            assets_url,
            additional_matcher=match_detection,
            json={"total": 1, "items": [{"uuid": "asset-uuid-2", "name": "other"}]},
            status_code=200,
        )
        requests_mock.post(merge_url, status_code=500, text="boom", reason="Server Error")

        resp = action_instance.run(arguments)

        assert resp is None
        assert action_instance.error_message is not None
        assert "HTTP POST merge request failed" in action_instance.error_message

    def test_searches_are_scoped_to_the_community(self, requests_mock, action_instance, arguments):
        base_url = action_instance.module.configuration["base_url"]
        assets_url = urljoin(base_url + "/", "v2/asset-management/assets")
        requests_mock.get(assets_url, json={"total": 0, "items": []}, status_code=200)
        requests_mock.post(assets_url, json={"uuid": "asset-uuid-1"}, status_code=200)

        resp = action_instance.run(arguments)

        assert resp is not None
        get_requests = [req for req in requests_mock.request_history if req.method == "GET"]
        assert len(get_requests) == 3
        assert all(req.qs.get("community_uuids") == ["community-1234"] for req in get_requests)

    def test_same_value_in_several_fields_is_searched_once(self, requests_mock, action_instance):
        base_url = action_instance.module.configuration["base_url"]
        assets_url = urljoin(base_url + "/", "v2/asset-management/assets")
        requests_mock.get(assets_url, json={"total": 0, "items": []}, status_code=200)
        requests_mock.post(assets_url, json={"uuid": "asset-uuid-1"}, status_code=200)
        arguments = {
            "user_ad_data": {
                "sAMAccountName": "jdoe",
                "mail": "jdoe@example.com",
                "cn": "John Doe",
                "name": "John Doe",
                "displayName": "John Doe",
            },
            "asset_synchronization_configuration": {
                "asset_name_field": "sAMAccountName",
                "detection_properties": {
                    "email": ["mail"],
                    "username": ["cn", "name", "displayName"],
                },
            },
            "community_uuid": "community-1234",
        }

        resp = action_instance.run(arguments)

        assert resp is not None
        flagged_searches = [
            req.qs["search"][0]
            for req in requests_mock.request_history
            if req.method == "GET" and "also_search_in_detection_properties" in req.qs
        ]
        # requests_mock lowercases query string values
        assert flagged_searches == ["jdoe@example.com", "john doe"]

    def test_session_retries_idempotent_calls_on_overload(self, action_instance):
        for prefix in ("https://", "http://"):
            retry = action_instance.session.adapters[prefix].max_retries
            assert retry.total == 3
            assert 504 in retry.status_forcelist
            assert 500 not in retry.status_forcelist
            assert set(retry.allowed_methods) == {"GET", "PUT"}
            # the last error response reaches the action error path instead of raising
            assert retry.raise_on_status is False
