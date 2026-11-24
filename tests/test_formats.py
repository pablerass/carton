import pytest

from carton.formats import NotAcceptableError, negotiate_format


@pytest.mark.parametrize('accept, expected', [
    (None, 'json'),
    ('', 'json'),
    ('*/*', 'json'),
    ('application/json', 'json'),
    ('text/csv', 'csv'),
    ('TEXT/CSV', 'csv'),
    ('text/csv; charset=utf-8', 'csv'),
    ('text/*', 'csv'),
    ('application/*', 'json'),
    ('text/csv, application/json', 'json'),  # Ties are resolved with the default
    ('text/csv, application/json;q=0.9', 'csv'),
    ('application/json;q=0.5, text/csv;q=0.8', 'csv'),
    ('text/csv, */*;q=0.1', 'csv'),
    ('text/html, application/xhtml+xml, */*;q=0.8', 'json'),  # Browsers
    ('*/*, application/json;q=0', 'csv'),  # The most specific range wins
    ('text/csv;q=invalid, application/json;q=0.1', 'json'),
])
def test_negotiate_format(accept, expected):
    assert negotiate_format(accept) == expected


def test_negotiate_format_default():
    assert negotiate_format('*/*', default='csv') == 'csv'
    assert negotiate_format(None, default='csv') == 'csv'


@pytest.mark.parametrize('accept', ['text/html', 'application/xml', '*/*;q=0', 'text/csv;q=0, application/json;q=0'])
def test_negotiate_format_not_acceptable(accept):
    with pytest.raises(NotAcceptableError):
        negotiate_format(accept)
