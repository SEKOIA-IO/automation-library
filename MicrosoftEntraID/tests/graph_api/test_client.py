from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, Mock, patch

import pytest

from microsoft_entra_id_modules.graph_api import client as graph_api_client_module
from microsoft_entra_id_modules.graph_api.client import GraphApi

START_DATE = datetime(2025, 9, 1, tzinfo=UTC)

# (generator method, request builder, filtered field, page fixtures, expected ids)
LOG_TYPES = [
    pytest.param(
        "get_signin_logs",
        "sign_ins",
        "createdDateTime",
        ("signins_page_1", "signins_page_2"),
        ["0", "1", "2"],
        id="signins",
    ),
    pytest.param(
        "get_directory_audit_logs",
        "directory_audits",
        "activityDateTime",
        ("directory_audits_page_1", "directory_audits_page_2"),
        ["3", "4", "5"],
        id="directory_audits",
    ),
]


async def collect(graph_api_client: GraphApi, method: str, **kwargs) -> list:
    return [item async for item in getattr(graph_api_client, method)(start_date=START_DATE, **kwargs)]


def test_client_is_created_once(graph_api_client: GraphApi) -> None:
    graph_api_client._client = None
    credentials, client = Mock(), Mock()

    with patch.object(graph_api_client_module, "create_graph_client", return_value=(credentials, client)) as create:
        assert graph_api_client.client is client
        assert graph_api_client.client is client

    create.assert_called_once_with(
        tenant_id=graph_api_client._tenant_id,
        client_id=graph_api_client._client_id,
        client_secret=graph_api_client._client_secret,
    )
    assert graph_api_client._credentials is credentials


@pytest.mark.parametrize(
    "date, expected",
    [
        (datetime(2025, 9, 1, 12, 30, 15, tzinfo=UTC), "2025-09-01T12:30:15Z"),
        (datetime(2025, 9, 1, 12, 30, 15), "2025-09-01T12:30:15Z"),
        (datetime.fromisoformat("2025-09-01T14:30:15+02:00"), "2025-09-01T12:30:15Z"),
    ],
)
def test_format_date_converts_to_utc(date: datetime, expected: str) -> None:
    assert GraphApi._format_date(date) == expected


@pytest.mark.parametrize("method, builder, field, pages, expected_ids", LOG_TYPES)
@pytest.mark.parametrize(
    "end_date, expected_filter",
    [
        (None, "{field} ge 2025-09-01T00:00:00Z"),
        (datetime(2025, 9, 2, tzinfo=UTC), "{field} ge 2025-09-01T00:00:00Z and {field} le 2025-09-02T00:00:00Z"),
    ],
)
@pytest.mark.asyncio
async def test_logs_follow_next_links(
    request, graph_api_client: GraphApi, method, builder, field, pages, expected_ids, end_date, expected_filter
) -> None:
    request_builder = getattr(graph_api_client._client.audit_logs, builder)
    first_page, next_page = (request.getfixturevalue(page) for page in pages)
    request_builder.get.return_value = first_page
    request_builder.with_url.return_value.get.return_value = next_page

    items = await collect(graph_api_client, method, end_date=end_date)

    assert [item.id for item in items] == expected_ids
    request_builder.with_url.assert_called_once_with(first_page.odata_next_link)
    query_parameters = request_builder.get.call_args.kwargs["request_configuration"].query_parameters
    assert query_parameters.filter == expected_filter.format(field=field)
    assert query_parameters.orderby == [f"{field} asc"]


@pytest.mark.parametrize("method, builder, field, pages, expected_ids", LOG_TYPES)
@pytest.mark.parametrize(
    "first_page, next_page, yields_first_page",
    [
        (None, None, False),
        (SimpleNamespace(value=None, odata_next_link=None), None, False),
        ("first", None, True),
        ("first", SimpleNamespace(value=None, odata_next_link=None), True),
    ],
    ids=["no-response", "empty-page", "next-page-missing", "next-page-empty"],
)
@pytest.mark.asyncio
async def test_logs_handle_missing_pages(
    request,
    graph_api_client: GraphApi,
    method,
    builder,
    field,
    pages,
    expected_ids,
    first_page,
    next_page,
    yields_first_page,
) -> None:
    request_builder = getattr(graph_api_client._client.audit_logs, builder)
    if first_page == "first":
        first_page = request.getfixturevalue(pages[0])
    request_builder.get.return_value = first_page
    request_builder.with_url.return_value.get.return_value = next_page

    items = await collect(graph_api_client, method)

    assert items == (first_page.value if yields_first_page else [])


def http_client_with(aclose) -> SimpleNamespace:
    return SimpleNamespace(request_adapter=SimpleNamespace(http_client=SimpleNamespace(aclose=aclose)))


@pytest.mark.parametrize(
    "build_client",
    [
        pytest.param(lambda: None, id="no-client"),
        pytest.param(SimpleNamespace, id="no-request-adapter"),
        pytest.param(lambda: SimpleNamespace(request_adapter=SimpleNamespace(http_client=None)), id="no-http-client"),
        pytest.param(lambda: http_client_with(None), id="no-aclose"),
        pytest.param(lambda: http_client_with(Mock(return_value=None)), id="sync-aclose"),
        pytest.param(lambda: http_client_with(AsyncMock()), id="async-aclose"),
    ],
)
@pytest.mark.parametrize("has_credentials", [True, False])
@pytest.mark.asyncio
async def test_close_releases_transport_and_credentials(
    graph_api_client: GraphApi, build_client, has_credentials
) -> None:
    client = graph_api_client._client = build_client()
    credentials = graph_api_client._credentials = MagicMock(close=AsyncMock()) if has_credentials else None

    await graph_api_client.close()

    aclose = getattr(getattr(getattr(client, "request_adapter", None), "http_client", None), "aclose", None)
    if aclose is not None:
        aclose.assert_called_once_with()
    if credentials is not None:
        credentials.close.assert_awaited_once_with()
    assert graph_api_client._client is None
    assert graph_api_client._credentials is None


@pytest.mark.parametrize(
    "transport_error, credentials_error, expected_error",
    [
        (RuntimeError("transport"), None, "transport"),
        (None, RuntimeError("credentials"), "credentials"),
        (RuntimeError("transport"), RuntimeError("credentials"), "transport"),
    ],
)
@pytest.mark.asyncio
async def test_close_clears_references_and_raises_the_first_error(
    graph_api_client: GraphApi, transport_error, credentials_error, expected_error
) -> None:
    aclose = AsyncMock(side_effect=transport_error)
    graph_api_client._client = http_client_with(aclose)
    credentials = graph_api_client._credentials = MagicMock(close=AsyncMock(side_effect=credentials_error))

    with pytest.raises(RuntimeError, match=expected_error):
        await graph_api_client.close()

    aclose.assert_awaited_once_with()
    credentials.close.assert_awaited_once_with()
    assert graph_api_client._client is None
    assert graph_api_client._credentials is None


def test_encode_log_serializes_graph_models(signins_page_1) -> None:
    encoded = GraphApi.encode_log(signins_page_1.value[0])

    assert '"id": "0"' in encoded
    assert '"userPrincipalName": "u1@example.com"' in encoded


@pytest.mark.asyncio
async def test_close_closes_the_real_credential_of_the_graph_client() -> None:
    graph_api = GraphApi(
        client_id="client_id", client_secret="client_secret", tenant_id="00000000-0000-0000-0000-000000000000"
    )
    _ = graph_api.client
    credential = graph_api._credentials
    credential.close = AsyncMock()

    await graph_api.close()

    credential.close.assert_awaited_once_with()
