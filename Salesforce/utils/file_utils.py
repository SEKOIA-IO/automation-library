"""Contains all useful functions for working with files."""

from contextlib import suppress
from typing import Any, AsyncGenerator, Dict

import aiocsv
import aiofiles
from aiofiles import os as aiofiles_os
from aiohttp import ClientResponse
from loguru import logger


async def delete_file(file_name: str) -> None:
    """
    Delete file.

    Args:
        file_name: str
    """
    logger.info("Delete local file {file_name}", file_name=file_name)

    with suppress(FileNotFoundError):
        await aiofiles_os.remove(file_name)


async def save_response_to_temp_file(
    response: ClientResponse, chunk_size: int = 1024, temp_dir: str | None = None
) -> str:
    """
    Save response to temp file.

    The body is read chunk by chunk. If the download fails, the partial file is deleted.

    Args:
        response: ClientResponse
        chunk_size: int
        temp_dir: str | None - defaults to the system temporary directory

    Returns:
        str: path to temp file
    """
    async with aiofiles.tempfile.NamedTemporaryFile("wb", delete=False, dir=temp_dir) as file:
        file_name: str = file.name  # type: ignore

        try:
            while True:
                chunk = await response.content.read(chunk_size)
                if not chunk:
                    break

                await file.write(chunk)

        except BaseException:
            await delete_file(file_name)
            raise

        return file_name


async def csv_file_as_rows(
    file_path: str, encoding: str = "utf-8", delimiter: str = ","
) -> AsyncGenerator[Dict[str, Any], None]:
    """
    Read csv file as rows.

    Each row is a dict with keys from the header row.

    Args:
        file_path: str
        encoding: str
        delimiter: str

    Yields:
        dict[str, Any]:
    """
    async with aiofiles.open(file_path, encoding=encoding, newline="") as file:
        async for row in aiocsv.AsyncDictReader(file, delimiter=delimiter):
            yield row
