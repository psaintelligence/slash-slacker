import math
from abc import ABC, abstractmethod
from collections.abc import Iterable
from typing import Any, cast


class _UnsetType:
    def __repr__(self) -> str:
        return "UNSET"


UNSET: Any = _UnsetType()


class BaseArgType(ABC):
    help: str | None = None
    default: Any = UNSET

    @property
    def has_default(self) -> bool:
        return self.default is not UNSET

    def default_value(self) -> Any:
        return self.default

    def _format_default_suffix(self) -> str:
        return f" [default: {self.default!r}]" if self.has_default else ""

    def _format_global_repr(self, expr: str) -> str:
        return f"[{expr}]" if self.has_default else expr

    @abstractmethod
    def parse(self, value: Any) -> Any:
        pass

    @abstractmethod
    def help_repr(self) -> str:
        pass

    @abstractmethod
    def global_help_repr(self, name: str) -> str:
        pass


class FloatType(BaseArgType):
    help: str | None = None
    minimum: float | None = None
    maximum: float | None = None

    def __init__(
        self,
        help: str | None = None,
        minimum: float | None = None,
        maximum: float | None = None,
        default: Any = UNSET,
    ):
        if minimum is not None and (isinstance(minimum, bool) or not math.isfinite(minimum)):
            raise ValueError("minimum must be a finite number.")
        if maximum is not None and (isinstance(maximum, bool) or not math.isfinite(maximum)):
            raise ValueError("maximum must be a finite number.")
        if minimum is not None and maximum is not None and minimum > maximum:
            raise ValueError("minimum must be less than or equal to maximum.")
        self.help = help
        self.minimum = minimum
        self.maximum = maximum
        self.default = UNSET
        if default is not UNSET:
            if default is None:
                self.default = None
            else:
                parsed = self.parse(default)
                if parsed is None:
                    raise ValueError(f"Invalid default value {default!r} for {self.help_repr()}.")
                self.default = parsed

    def parse(self, value: Any) -> float | None:
        if isinstance(value, bool):
            return None
        try:
            parsed_value = float(value)
        except (ValueError, TypeError):
            return None
        if not math.isfinite(parsed_value):
            return None
        if (self.maximum is not None and parsed_value > self.maximum) or (
            self.minimum is not None and parsed_value < self.minimum
        ):
            return None
        return parsed_value

    def help_repr(self) -> str:
        qualifiers = ""
        if self.minimum is not None and self.maximum is not None:
            qualifiers = f" ({self.maximum} >= val >= {self.minimum})"
        elif self.minimum is not None:
            qualifiers = f" (val >= {self.minimum})"
        elif self.maximum is not None:
            qualifiers = f" ({self.maximum} >= val)"
        return f"float{qualifiers}{self._format_default_suffix()}"

    def global_help_repr(self, name: str) -> str:
        return self._format_global_repr(f"{name}:float")


class IntType(BaseArgType):
    help: str | None = None
    minimum: int | None = None
    maximum: int | None = None

    def __init__(
        self,
        help: str | None = None,
        minimum: int | None = None,
        maximum: int | None = None,
        default: Any = UNSET,
    ):
        if minimum is not None and isinstance(minimum, bool):
            raise ValueError("minimum must not be a bool.")
        if maximum is not None and isinstance(maximum, bool):
            raise ValueError("maximum must not be a bool.")
        if minimum is not None and maximum is not None and minimum > maximum:
            raise ValueError("minimum must be less than or equal to maximum.")
        self.help = help
        self.minimum = minimum
        self.maximum = maximum
        self.default = UNSET
        if default is not UNSET:
            if default is None:
                self.default = None
            else:
                parsed = self.parse(default)
                if parsed is None:
                    raise ValueError(f"Invalid default value {default!r} for {self.help_repr()}.")
                self.default = parsed

    def parse(self, value: Any) -> int | None:
        if isinstance(value, bool):
            return None
        try:
            parsed_value = int(value)
        except (ValueError, TypeError):
            return None
        if (self.maximum is not None and parsed_value > self.maximum) or (
            self.minimum is not None and parsed_value < self.minimum
        ):
            return None
        return parsed_value

    def help_repr(self) -> str:
        qualifiers = ""
        if self.minimum is not None and self.maximum is not None:
            qualifiers = f" ({self.maximum} >= val >= {self.minimum})"
        elif self.minimum is not None:
            qualifiers = f" (val >= {self.minimum})"
        elif self.maximum is not None:
            qualifiers = f" ({self.maximum} >= val)"
        return f"int{qualifiers}{self._format_default_suffix()}"

    def global_help_repr(self, name: str) -> str:
        return self._format_global_repr(f"{name}:int")


class StringType(BaseArgType):
    help: str | None = None
    minimum_length: int | None = None
    maximum_length: int | None = None

    def __init__(
        self,
        help: str | None = None,
        minimum_length: int | None = None,
        maximum_length: int | None = None,
        default: Any = UNSET,
    ):
        if minimum_length is not None and (isinstance(minimum_length, bool) or minimum_length < 0):
            raise ValueError("minimum_length must be a non-negative integer.")
        if maximum_length is not None and (isinstance(maximum_length, bool) or maximum_length < 0):
            raise ValueError("maximum_length must be a non-negative integer.")
        if minimum_length is not None and maximum_length is not None and minimum_length > maximum_length:
            raise ValueError("minimum_length must be less than or equal to maximum_length.")
        self.help = help
        self.minimum_length = minimum_length
        self.maximum_length = maximum_length
        self.default = UNSET
        if default is not UNSET:
            if default is None:
                self.default = None
            else:
                parsed = self.parse(default)
                if parsed is None:
                    raise ValueError(f"Invalid default value {default!r} for {self.help_repr()}.")
                self.default = parsed

    def parse(self, value: Any) -> str | None:
        if value is None:
            return None
        try:
            parsed_value = str(value)
        except (ValueError, TypeError):
            return None
        if (self.maximum_length is not None and len(parsed_value) > self.maximum_length) or (
            self.minimum_length is not None and len(parsed_value) < self.minimum_length
        ):
            return None
        return parsed_value

    def help_repr(self) -> str:
        qualifiers = ""
        if self.minimum_length is not None and self.maximum_length is not None:
            qualifiers = f" ({self.maximum_length} >= length >= {self.minimum_length})"
        elif self.minimum_length is not None:
            qualifiers = f" (length >= {self.minimum_length})"
        elif self.maximum_length is not None:
            qualifiers = f" ({self.maximum_length} >= length)"
        return f"string{qualifiers}{self._format_default_suffix()}"

    def global_help_repr(self, name: str) -> str:
        return self._format_global_repr(f"{name}:text")


class EnumType(BaseArgType):
    help: str | None = None
    values: frozenset[str]

    def __init__(
        self,
        values: Iterable[str],
        help: str | None = None,
        default: Any = UNSET,
    ):
        frozen = frozenset(values)
        if not frozen:
            raise ValueError("values must not be empty.")
        self.help = help
        self.values = frozen
        self.default = UNSET
        if default is not UNSET:
            if default is None:
                self.default = None
            else:
                parsed = self.parse(default)
                if parsed is None:
                    raise ValueError(f"Invalid default value {default!r} for {self.help_repr()}.")
                self.default = parsed

    def parse(self, value: Any) -> str | None:
        if value is None:
            return None
        value_str = str(value)
        if value_str not in self.values:
            return None
        return value_str

    def help_repr(self) -> str:
        return f"enum ({'|'.join(sorted(self.values))}){self._format_default_suffix()}"

    def global_help_repr(self, name: str) -> str:
        return self._format_global_repr(f"{name}:{'|'.join(sorted(self.values))}")


class UnknownLengthListType(BaseArgType):
    help: str | None = None
    arg_type: BaseArgType

    def __init__(
        self,
        arg_type: BaseArgType,
        help: str | None = None,
        default: Any = UNSET,
    ):
        arg_type_obj: Any = arg_type
        if not isinstance(arg_type_obj, BaseArgType) or isinstance(arg_type_obj, UnknownLengthListType):
            raise TypeError("arg_type must be a non-nested BaseArgType instance.")
        self.arg_type = arg_type
        self.help = help
        self.default = UNSET
        if default is not UNSET:
            if default is None:
                self.default = None
            else:
                parsed = self.parse(default)
                if parsed is None:
                    raise ValueError(f"Invalid default value {default!r} for {self.help_repr()}.")
                self.default = tuple(parsed)

    def default_value(self) -> Any:
        if isinstance(self.default, tuple):
            return list(cast(tuple[Any, ...], self.default))
        return self.default

    def parse(self, value: Any) -> list[Any] | None:
        if value is None:
            return None
        parsed_items: list[Any] = []
        raw_items: Any = value.split() if isinstance(value, str) else value
        try:
            items = iter(raw_items)
        except TypeError:
            return None
        for arg in items:
            parsed_items.append(self.arg_type.parse(arg))
        if None in parsed_items:
            return None
        return parsed_items

    def help_repr(self) -> str:
        default_obj: Any = self.default
        if isinstance(default_obj, tuple):
            suffix = f" [default: {list(cast(tuple[Any, ...], default_obj))!r}]"
        elif self.has_default:
            suffix = self._format_default_suffix()
        else:
            suffix = ""
        return f"{self.arg_type.help_repr()} [...]{suffix}"

    def global_help_repr(self, name: str) -> str:
        return self._format_global_repr(f"{self.arg_type.global_help_repr(name)} [...]")


class FlagType:
    help: str | None = None

    def __init__(self, help: str | None = None):
        self.help = help

    def global_help_repr(self, name: str) -> str:
        return f"[--{name}]"


class OptionType:
    arg_type: BaseArgType
    default: Any
    help: str | None

    def __init__(
        self,
        arg_type: BaseArgType | None = None,
        default: Any = None,
        help: str | None = None,
    ):
        resolved: Any = arg_type if arg_type is not None else StringType()
        if not isinstance(resolved, BaseArgType) or isinstance(resolved, UnknownLengthListType):
            raise TypeError("Option arg_type must be a non-list BaseArgType instance.")
        self.arg_type = resolved
        self.help = help
        if default is None:
            self.default = None
        else:
            parsed = self.arg_type.parse(default)
            if parsed is None:
                raise ValueError(f"Invalid default value {default!r} for option type {self.arg_type.help_repr()}.")
            self.default = parsed

    def parse(self, value: Any) -> Any:
        return self.arg_type.parse(value)

    def help_repr(self) -> str:
        return f"{self.arg_type.help_repr()} [default: {self.default!r}]"

    def global_help_repr(self, name: str) -> str:
        return f"[--{name} <{self.arg_type.help_repr()}>]"
