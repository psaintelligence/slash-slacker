import math
from abc import ABC, abstractmethod
from typing import Any


class BaseArgType(ABC):
    help: str | None = None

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
    ):
        self.help = help
        self.minimum = minimum
        self.maximum = maximum

    def parse(self, value: Any) -> float | None:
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
        return f"float{qualifiers}"

    def global_help_repr(self, name: str) -> str:
        return f"{name}:float"


class IntType(BaseArgType):
    help: str | None = None
    minimum: int | None = None
    maximum: int | None = None

    def __init__(
        self,
        help: str | None = None,
        minimum: int | None = None,
        maximum: int | None = None,
    ):
        self.help = help
        self.minimum = minimum
        self.maximum = maximum

    def parse(self, value: Any) -> int | None:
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
        return f"int{qualifiers}"

    def global_help_repr(self, name: str) -> str:
        return f"{name}:int"


class StringType(BaseArgType):
    help: str | None = None
    minimum_length: int | None = None
    maximum_length: int | None = None

    def __init__(
        self,
        help: str | None = None,
        minimum_length: int | None = None,
        maximum_length: int | None = None,
    ):
        self.help = help
        self.minimum_length = minimum_length
        self.maximum_length = maximum_length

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
        return f"string{qualifiers}"

    def global_help_repr(self, name: str) -> str:
        return f"{name}:text"


class EnumType(BaseArgType):
    help: str | None = None
    values: set[str]

    def __init__(
        self,
        values: set[str],
        help: str | None = None,
    ):
        self.help = help
        self.values = values

    def parse(self, value: Any) -> str | None:
        value = str(value)
        if value not in self.values:
            return None
        return value

    def help_repr(self) -> str:
        return f"enum ({'|'.join(sorted(self.values))})"

    def global_help_repr(self, name: str) -> str:
        return f"{name}:{'|'.join(sorted(self.values))}"


class UnknownLengthListType(BaseArgType):
    help: str | None = None
    arg_type: BaseArgType

    def __init__(self, arg_type: BaseArgType, help: str | None = None):
        self.arg_type = arg_type
        self.help = help

    def parse(self, value: Any) -> list[Any] | None:
        parsed_items: list[Any] = []
        if isinstance(value, str):
            value = [a for a in value.split(" ") if a != ""]
        for arg in value:
            parsed_items.append(self.arg_type.parse(arg))
        if None in parsed_items:
            return None
        return parsed_items

    def help_repr(self) -> str:
        return f"{self.arg_type.help_repr()} [...]"

    def global_help_repr(self, name: str) -> str:
        return f"{self.arg_type.global_help_repr(name)} [...]"


class FlagType:
    help: str | None = None

    def __init__(self, help: str | None = None):
        self.help = help

    def global_help_repr(self, name: str) -> str:
        return f"[--{name}]"
