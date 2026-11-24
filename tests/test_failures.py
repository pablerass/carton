import json
import logging

import httpx2
import pytest

from carton.failures import (
    FAILURES_LOGGER,
    FailureFileHandler,
    configure_failure_recording,
    recording_failures,
)
from carton.providers.bgg_provider import BGG_API_URLS, BggGameNotFoundError, BggProvider

BOARDGAME_URL = f"{BGG_API_URLS.xml}/boardgame/1?stats=1"
BROKEN_XML = "<boardgames><boardgame><name>Missing everything else</name></boardgame></boardgames>"
NOT_FOUND_XML = '<boardgames><boardgame><error message="Item not found"/></boardgame></boardgames>'


class ListHandler(logging.Handler):
    def __init__(self) -> None:
        super().__init__()
        self.records: list[logging.LogRecord] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.records.append(record)


@pytest.fixture
def failures():
    handler = ListHandler()
    logger = logging.getLogger(FAILURES_LOGGER)
    logger.addHandler(handler)
    yield handler.records
    logger.removeHandler(handler)


@pytest.fixture(autouse=True)
def no_failure_files(monkeypatch):
    monkeypatch.delenv('CARTON_FAILURES_DIR', raising=False)
    yield
    configure_failure_recording()


async def test_unprocessable_response_is_recorded(httpx_mock, failures):
    httpx_mock.add_response(url=BOARDGAME_URL, text=BROKEN_XML)

    async with BggProvider() as bgg:
        with pytest.raises(AttributeError) as error:
            await bgg.boardgame_by_id(1)

    [record] = failures
    assert record.levelno == logging.ERROR
    assert record.exc_info and record.exc_info[1] is error.value
    assert record.failure_context['response']['text'] == BROKEN_XML


async def test_error_status_is_recorded(httpx_mock, failures):
    httpx_mock.add_response(url=BOARDGAME_URL, status_code=500, text="Oops")

    async with BggProvider() as bgg:
        with pytest.raises(httpx2.HTTPStatusError):
            await bgg.boardgame_by_id(1)

    [record] = failures
    assert record.failure_context['response']['status_code'] == 500


async def test_expected_errors_are_not_recorded(httpx_mock, failures):
    httpx_mock.add_response(url=BOARDGAME_URL, text=NOT_FOUND_XML)

    async with BggProvider() as bgg:
        with pytest.raises(BggGameNotFoundError):
            await bgg.boardgame_by_id(1)

    assert failures == []


def test_failures_do_not_reach_regular_logs():
    # caplog cannot be used, as pytest adds its handlers to non propagating loggers too
    root_handler = ListHandler()
    logging.getLogger().addHandler(root_handler)
    try:
        with pytest.raises(ValueError), recording_failures({'huge': 'context'}):
            raise ValueError("Invalid id")
    finally:
        logging.getLogger().removeHandler(root_handler)

    assert root_handler.records == []


async def test_file_handler_stores_response(httpx_mock, tmp_path):
    httpx_mock.add_response(url=BOARDGAME_URL, text=BROKEN_XML, headers={'X-Test': 'yes'})
    failures_dir = tmp_path / 'failures'
    configure_failure_recording(failures_dir)

    async with BggProvider(api_key='secret') as bgg:
        with pytest.raises(AttributeError):
            await bgg.boardgame_by_id(1)

    [failure_file] = failures_dir.iterdir()
    content = failure_file.read_text()
    failure = json.loads(content)
    assert failure['logger'] == FAILURES_LOGGER
    assert failure['context']['request'] == {'method': 'GET', 'url': BOARDGAME_URL}
    assert failure['context']['response']['status_code'] == 200
    assert failure['context']['response']['headers']['x-test'] == 'yes'
    assert failure['context']['response']['text'] == BROKEN_XML
    assert failure['error']['type'] == 'AttributeError'
    assert failure['error']['traceback']
    assert 'secret' not in content


def test_recording_failures_outside_providers(tmp_path):
    configure_failure_recording(tmp_path)

    with pytest.raises(ValueError), recording_failures({'games_file': 'games.csv', 'line': 3}):
        raise ValueError("Invalid id")

    [failure_file] = tmp_path.iterdir()
    failure = json.loads(failure_file.read_text())
    assert failure['context'] == {'games_file': 'games.csv', 'line': 3}
    assert failure['error']['type'] == 'ValueError'


def test_unwritable_directory_does_not_hide_error(tmp_path, monkeypatch):
    monkeypatch.setattr(logging, 'raiseExceptions', False)
    not_a_directory = tmp_path / 'file'
    not_a_directory.write_text('')
    configure_failure_recording(not_a_directory)

    with pytest.raises(ValueError), recording_failures({}):
        raise ValueError("Invalid id")


def test_configure_failure_recording(monkeypatch, tmp_path):
    logger = logging.getLogger(FAILURES_LOGGER)

    def file_handlers():
        return [h for h in logger.handlers if isinstance(h, FailureFileHandler)]

    assert configure_failure_recording() is None
    assert file_handlers() == []

    monkeypatch.setenv('CARTON_FAILURES_DIR', str(tmp_path))
    handler = configure_failure_recording()
    assert handler is not None and handler.directory == tmp_path

    # Configuring again replaces the previous handler
    other = configure_failure_recording(tmp_path / 'other')
    assert file_handlers() == [other]
