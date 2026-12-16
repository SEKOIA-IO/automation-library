"""Tests for file utilities."""

import csv
import os
from unittest.mock import AsyncMock, MagicMock

import aiofiles
import pytest
from aiohttp import ClientSession
from aioresponses import aioresponses

from utils.file_utils import csv_file_as_rows, delete_file, save_response_to_temp_file


@pytest.fixture
def random_text(session_faker) -> str:
    """
    Fixture for random text.

    Args:
        session_faker: Faker
    """
    nb_sentences = session_faker.pyint(min_value=2, max_value=10)

    return session_faker.paragraph(nb_sentences=nb_sentences)


@pytest.mark.asyncio
async def test_delete_file(tmp_path, session_faker, random_text):
    """
    Test delete_file.

    Args:
        tmp_path: Path
        session_faker: Faker
        random_text: str
    """
    file_path = os.path.join(tmp_path, session_faker.word())
    with open(file_path, "w+") as file:
        file.write(random_text)

    assert os.path.exists(file_path)

    await delete_file(file_path)

    assert not os.path.exists(file_path)


@pytest.mark.asyncio
async def test_csv_file_content(tmp_path, session_faker, csv_content):
    """
    Test read file content as csv.

    Args:
        tmp_path: Path
        session_faker: Faker
        csv_content: str
    """
    file_path = os.path.join(tmp_path, session_faker.word())
    with open(file_path, "w+") as file:
        file.write(csv_content)

    result = []
    async for row in csv_file_as_rows(file_path):
        result.append(row)

    assert result == list(csv.DictReader(csv_content.splitlines(), delimiter=","))

    await delete_file(file_path)

    assert not os.path.exists(file_path)


@pytest.mark.asyncio
async def test_save_response_to_temporary_file(tmp_path, session_faker):
    """
    Test save response to file.

    Args:
        tmp_path: Path
        session_faker: Faker
    """
    data = session_faker.json(data_columns={"test": ["name", "name", "name"]}, num_rows=1000)
    with aioresponses() as mocked_responses:
        url = session_faker.uri()
        mocked_responses.get(url=url, status=200, body=data, headers={"Content-Length": "{0}".format(len(data))})

        session = ClientSession()
        async with session.get(url) as response:
            file_path = await save_response_to_temp_file(response, temp_dir=str(tmp_path))

    assert os.path.exists(file_path)

    async with aiofiles.open(file_path, encoding="utf-8") as file:
        content = await file.read()

        assert content == data

    await delete_file(file_path)

    assert not os.path.exists(file_path)


@pytest.mark.asyncio
async def test_save_response_to_temporary_file_reads_the_body_by_chunks(tmp_path):
    """
    The body is read chunk by chunk and written to the disk, never loaded in memory at once.

    Args:
        tmp_path: Path
    """
    chunks = [b"EVENT_ID,VALUE\n", b"1,value-1\n", b"2,value-2\n", b""]
    response = MagicMock()
    response.content.read = AsyncMock(side_effect=chunks)

    file_path = await save_response_to_temp_file(response, chunk_size=16, temp_dir=str(tmp_path))

    # Every read is bounded by the chunk size: no read() without argument, which would load the whole body
    assert [call.args for call in response.content.read.await_args_list] == [(16,)] * len(chunks)
    with open(file_path, "rb") as file:
        assert file.read() == b"".join(chunks)

    await delete_file(file_path)


@pytest.mark.asyncio
async def test_save_response_to_temporary_file_removes_partial_file_on_error(tmp_path):
    """
    A download interrupted in the middle does not leave a partial file on the disk.

    Args:
        tmp_path: Path
    """
    response = MagicMock()
    response.content.read = AsyncMock(side_effect=[b"EVENT_ID,VALUE\n", ConnectionResetError("connection lost")])

    with pytest.raises(ConnectionResetError):
        await save_response_to_temp_file(response, temp_dir=str(tmp_path))

    assert os.listdir(tmp_path) == []


@pytest.mark.asyncio
async def test_delete_missing_file(tmp_path):
    """
    Deleting a file that no longer exists does not fail.

    Args:
        tmp_path: Path
    """
    await delete_file(os.path.join(tmp_path, "missing.csv"))


@pytest.mark.asyncio
async def test_csv_file_content_with_multiline_values(tmp_path):
    """
    Quoted values spanning several lines are read as a single value.

    Args:
        tmp_path: Path
    """
    file_path = os.path.join(tmp_path, "multiline.csv")
    with open(file_path, "w", newline="") as file:
        file.write('EVENT_ID,QUERY\r\n1,"SELECT Id\r\nFROM Account"\r\n2,simple\r\n')

    result = [row async for row in csv_file_as_rows(file_path)]

    assert result == [{"EVENT_ID": "1", "QUERY": "SELECT Id\r\nFROM Account"}, {"EVENT_ID": "2", "QUERY": "simple"}]
