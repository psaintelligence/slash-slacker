from collections.abc import Iterable
from typing import Any, cast

from . import arg_types


def Float(
    minimum: float | None = None,
    maximum: float | None = None,
    help: str | None = None,
    default: Any = arg_types.UNSET,
) -> float:
    """Input arg schema float type."""
    return cast(float, arg_types.FloatType(minimum=minimum, maximum=maximum, help=help, default=default))


def Int(
    minimum: int | None = None,
    maximum: int | None = None,
    help: str | None = None,
    default: Any = arg_types.UNSET,
) -> int:
    """Input arg schema integer type."""
    return cast(int, arg_types.IntType(minimum=minimum, maximum=maximum, help=help, default=default))


def String(
    minimum_length: int | None = None,
    maximum_length: int | None = None,
    help: str | None = None,
    default: Any = arg_types.UNSET,
) -> str:
    """Input arg schema string type.

    If the only arg is of String type, then the string will contain the full body of the command.
    """
    return cast(
        str,
        arg_types.StringType(
            minimum_length=minimum_length,
            maximum_length=maximum_length,
            help=help,
            default=default,
        ),
    )


def Enum(
    values: Iterable[str],
    help: str | None = None,
    default: Any = arg_types.UNSET,
) -> str:
    """Input arg enum type. Will validate that the input value is one of the given values."""
    return cast(str, arg_types.EnumType(values=values, help=help, default=default))


def UnknownLengthList(
    arg_type: Any,
    help: str | None = None,
    default: Any = arg_types.UNSET,
) -> list[Any]:
    """Input arg type. Will grow to encompass N space-delimited args.

    Must be the last argument in the arg list.
    """
    return cast(list[Any], arg_types.UnknownLengthListType(arg_type=arg_type, help=help, default=default))


def Flag(help: str | None = None) -> bool:
    """Input flag arg. True iff ``--<arg_name>`` is found in the command body."""
    return cast(bool, arg_types.FlagType(help=help))


def Option(
    arg_type: Any = None,
    default: Any = None,
    help: str | None = None,
) -> Any:
    """Input key-value option arg parsed from ``--<arg_name> <value>`` or ``--<arg_name>=<value>``."""
    return arg_types.OptionType(arg_type=arg_type, default=default, help=help)
