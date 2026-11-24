"""Output formats shared by the CLI and the API, see docs/adr/0002-cli-and-api-parity.md."""
import csv
import io
import json
from collections.abc import Sequence
from typing import Literal, TextIO, TypeGuard

from pydantic import BaseModel

OutputFormat = Literal['csv', 'json']

OUTPUT_FORMATS: tuple[OutputFormat, ...] = ('csv', 'json')
MEDIA_TYPES: dict[OutputFormat, str] = {'json': 'application/json', 'csv': 'text/csv'}


class NotAcceptableError(ValueError):
    """No output format is acceptable for an HTTP Accept header."""


def negotiate_format(accept: str | None, default: OutputFormat = 'json') -> OutputFormat:
    """Choose the output format for an HTTP Accept header, following RFC 9110 section 12.5.1.

    Each format gets the quality of the most specific media range that matches it, and the one
    with the highest quality is chosen, 'default' on ties. Raise NotAcceptableError if every
    format has quality 0.
    """
    if not accept or not accept.strip():
        return default

    # Quality of each media range, by specificity: 'type/subtype', 'type/*' or '*/*'
    ranges: dict[str, float] = {}
    for item in accept.split(','):
        media_range, *params = (part.strip() for part in item.split(';'))
        if not media_range:
            continue
        quality = 1.0
        for param in params:
            name, _, value = param.partition('=')
            if name.strip().lower() == 'q':
                try:
                    quality = float(value)
                except ValueError:
                    quality = 0.0
        ranges[media_range.lower()] = quality

    def quality(output_format: OutputFormat) -> float:
        media_type = MEDIA_TYPES[output_format]
        for media_range in (media_type, media_type.split('/')[0] + '/*', '*/*'):
            if media_range in ranges:
                return ranges[media_range]
        return 0.0

    best = max(OUTPUT_FORMATS, key=lambda output_format: (quality(output_format), output_format == default))
    if quality(best) <= 0:
        raise NotAcceptableError(f"None of {', '.join(MEDIA_TYPES.values())} is acceptable")
    return best


def _is_record(model_type: object) -> TypeGuard[type[BaseModel]]:
    """Whether the fields of a nested model are CSV columns, instead of a single cell.

    Models that define how they are shown as text, such as intervals or designers, are values.
    """
    return isinstance(model_type, type) and issubclass(model_type, BaseModel) and model_type.__str__ is BaseModel.__str__


def _csv_columns(model_type: type[BaseModel]) -> list[str]:
    return [column
            for field, info in model_type.model_fields.items()
            for column in (_csv_columns(info.annotation) if _is_record(info.annotation) else [field])]


def _csv_row(model: BaseModel) -> dict[str, CsvValue]:
    row: dict[str, CsvValue] = {}
    for field, info in type(model).model_fields.items():
        value = getattr(model, field)
        row |= _csv_row(value) if _is_record(info.annotation) else {field: _csv_value(value)}
    return row


type CsvValue = str | int | float | bool | None


def _csv_value(value) -> CsvValue:
    """Flatten a field value into a single CSV cell."""
    if isinstance(value, set | list):
        return ', '.join(sorted(str(v) for v in value))
    if isinstance(value, BaseModel):
        return str(value)
    return value


def write_output[M: BaseModel](items: Sequence[M], item_type: type[M], output: TextIO,
                               output_format: OutputFormat = 'csv') -> None:
    """Write a list of models as JSON, or as CSV with a row per model.

    In CSV, the fields of nested records are inlined as columns, see _is_record.
    """
    if output_format == 'json':
        json.dump([item.model_dump(mode='json') for item in items], output, indent=2)
        output.write('\n')
        return

    writer = csv.DictWriter(output, fieldnames=_csv_columns(item_type))
    writer.writeheader()
    writer.writerows(_csv_row(item) for item in items)


def format_output[M: BaseModel](items: Sequence[M], item_type: type[M], output_format: OutputFormat) -> str:
    """Return a list of models written with write_output as a string."""
    output = io.StringIO(newline='')
    write_output(items, item_type, output, output_format)
    return output.getvalue()
