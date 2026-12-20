from slash_slacker.arg_types import (
    EnumType,
    FloatType,
    IntType,
    StringType,
    UnknownLengthListType,
)


class TestFloatType:
    def test_parse_empty(self):
        v = FloatType()
        assert v.parse(None) is None

    def test_parse_valid(self):
        v = FloatType()
        assert v.parse("1.0") == 1.0
        assert v.parse("10") == 10.0

    def test_negative(self):
        v = FloatType()
        assert v.parse("-100") == -100.0

    def test_minimum(self):
        v = FloatType(minimum=10.0)
        assert v.parse("100.0") == 100.0

    def test_minimum_should_fail(self):
        v = FloatType(minimum=10.0)
        assert v.parse("-10.0") is None

    def test_maximum(self):
        v = FloatType(maximum=10)
        assert v.parse("1") == 1.0

    def test_maximum_should_fail(self):
        v = FloatType(maximum=10)
        assert v.parse("100.0") is None

    def test_list(self):
        v = FloatType()
        assert v.parse(["1", "0", "0"]) is None

    def test_non_finite_values_rejected(self):
        unbounded = FloatType()
        bounded = FloatType(minimum=0.0, maximum=10.0)
        for bad in ("nan", "NaN", "-nan", "inf", "+inf", "-inf", "Infinity", float("nan"), float("inf"), float("-inf")):
            assert unbounded.parse(bad) is None
            assert bounded.parse(bad) is None

    def test_help_repr(self):
        assert FloatType().help_repr() == "float"
        assert FloatType(minimum=1.0).help_repr() == "float (val >= 1.0)"
        assert FloatType(maximum=5.0).help_repr() == "float (5.0 >= val)"
        assert FloatType(minimum=1.0, maximum=5.0).help_repr() == "float (5.0 >= val >= 1.0)"


class TestIntType:
    def test_parse_empty(self):
        v = IntType()
        assert v.parse(None) is None

    def test_parse_valid(self):
        v = IntType()
        assert v.parse("1.0") is None
        assert v.parse("10") == 10

    def test_negative(self):
        v = IntType()
        assert v.parse("-100") == -100

    def test_minimum(self):
        v = IntType(minimum=10)
        assert v.parse("100") == 100

    def test_minimum_should_fail(self):
        v = IntType(minimum=10)
        assert v.parse("-10") is None

    def test_maximum(self):
        v = IntType(maximum=10)
        assert v.parse("1") == 1

    def test_maximum_should_fail(self):
        v = IntType(maximum=10)
        assert v.parse("100") is None

    def test_list(self):
        v = IntType()
        assert v.parse(["1", "0", "0"]) is None

    def test_help_repr(self):
        assert IntType().help_repr() == "int"
        assert IntType(minimum=1).help_repr() == "int (val >= 1)"
        assert IntType(maximum=5).help_repr() == "int (5 >= val)"
        assert IntType(minimum=1, maximum=5).help_repr() == "int (5 >= val >= 1)"


class TestStringType:
    def test_empty(self):
        v = StringType()
        assert v.parse("") == ""

    def test_none(self):
        v = StringType()
        assert v.parse(None) is None

    def test_good(self):
        v = StringType()
        assert v.parse("thisisastring") == "thisisastring"

    def test_with_spaces(self):
        v = StringType()
        assert v.parse("this is a string") == "this is a string"

    def test_minimum_length(self):
        v = StringType(minimum_length=10)
        assert v.parse("1234567890") == "1234567890"
        assert v.parse("123456789") is None

    def test_maximum(self):
        v = StringType(maximum_length=10)
        assert v.parse("12345678901") is None
        assert v.parse("1234567") == "1234567"

    def test_help_repr(self):
        assert StringType().help_repr() == "string"
        assert StringType(minimum_length=2).help_repr() == "string (length >= 2)"
        assert StringType(maximum_length=10).help_repr() == "string (10 >= length)"
        assert StringType(minimum_length=2, maximum_length=10).help_repr() == "string (10 >= length >= 2)"


class TestEnumType:
    def test_empty(self):
        v = EnumType(values={"test"})
        assert v.parse("") is None

    def test_no_match(self):
        v = EnumType(values={"test"})
        assert v.parse("another-value") is None

    def test_match(self):
        v = EnumType(values={"test"})
        assert v.parse("test") == "test"

    def test_help_repr_is_sorted(self):
        v = EnumType(values={"zebra", "alpha", "middle"})
        assert v.help_repr() == "enum (alpha|middle|zebra)"
        assert v.global_help_repr("choice") == "choice:alpha|middle|zebra"


class TestUnknownLengthListType:
    def test_empty(self):
        v = UnknownLengthListType(arg_type=StringType())
        assert v.parse("") == []
        assert v.parse([]) == []

    def test_one(self):
        v = UnknownLengthListType(arg_type=StringType())
        assert v.parse("one") == ["one"]

    def test_one_arg(self):
        v = UnknownLengthListType(arg_type=StringType())
        assert v.parse(["one"]) == ["one"]

    def test_multiple_args(self):
        v = UnknownLengthListType(arg_type=StringType())
        assert v.parse(["one", "two"]) == ["one", "two"]

    def test_good_type_conversion(self):
        v = UnknownLengthListType(arg_type=FloatType())
        assert v.parse(["1.0", "200"]) == [1.0, 200.0]

    def test_bad_type_conversion(self):
        v = UnknownLengthListType(arg_type=FloatType())
        assert v.parse(["asf", "200"]) is None
