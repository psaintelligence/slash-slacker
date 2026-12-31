from slash_slacker.slash_slacker import _parse_command_text


class TestParseCommandText:
    def test_none_returns_help(self):
        command, args, flags = _parse_command_text(None)
        assert command == "help"
        assert args == ""
        assert flags == set()

    def test_empty(self):
        command, args, flags = _parse_command_text("")
        assert command == ""
        assert args == ""
        assert flags == set()

    def test_just_command(self):
        command, args, flags = _parse_command_text("a_command")
        assert command == "a_command"
        assert args == ""
        assert flags == set()

        command, args, flags = _parse_command_text("a-com45mand")
        assert command == "a-com45mand"
        assert args == ""
        assert flags == set()

    def test_single_arg(self):
        command, args, flags = _parse_command_text("command test")
        assert command == "command"
        assert args == "test"
        assert flags == set()

        command, args, flags = _parse_command_text("command test-test")
        assert command == "command"
        assert args == "test-test"
        assert flags == set()

        command, args, flags = _parse_command_text("command 1dsf52gfds'[]zc98")
        assert command == "command"
        assert args == "1dsf52gfds'[]zc98"
        assert flags == set()

    def test_no_arg_single_flag(self):
        command, args, flags = _parse_command_text("command --help")
        assert command == "command"
        assert args == ""
        assert flags == {"help"}

        command, args, flags = _parse_command_text("--help")
        assert command == ""
        assert args == ""
        assert flags == {"help"}

    def test_multiple_args(self):
        command, args, flags = _parse_command_text("command these are args")
        assert command == "command"
        assert args == "these are args"
        assert flags == set()

        command, args, flags = _parse_command_text("command these are 4 args")
        assert command == "command"
        assert args == "these are 4 args"
        assert flags == set()

        command, args, flags = _parse_command_text(r"command th\asd43dse ar5\[e 421% argsdsf--test")
        assert command == "command"
        assert args == r"th\asd43dse ar5\[e 421% argsdsf--test"
        assert flags == set()

    def test_multiple_args_and_flags(self):
        command, args, flags = _parse_command_text("command dsgfka 798dsf --help --another-flag --another-FLAG")
        assert command == "command"
        assert args == "dsgfka 798dsf"
        assert flags == {"help", "another-flag", "another-FLAG"}

    def test_multiple_args_and_spacing(self):
        command, args, flags = _parse_command_text("command     this   is a    test")
        assert command == "command"
        assert args == "this is a test"
        assert flags == set()

    def test_flag_ordering(self):
        command, args, flags = _parse_command_text("command this --help   is a --another-flag test")
        assert command == "command"
        assert args == "this is a test"
        assert flags == {"help", "another-flag"}

    def test_flag_ordering_2(self):
        command, args, flags = _parse_command_text("command --help this is a test--test --test")
        assert command == "command"
        assert args == "this is a test--test"
        assert flags == {"help", "test"}

    def test_em_dash_flags_normalized_and_stripped(self):
        command, args, flags = _parse_command_text("cmd arg —visible")
        assert command == "cmd"
        assert args == "arg"
        assert flags == {"visible"}

        command, args, flags = _parse_command_text("—help")
        assert command == ""
        assert args == ""
        assert flags == {"help"}

        command, args, flags = _parse_command_text("cmd —flag1 —flag2 arg")
        assert command == "cmd"
        assert args == "arg"
        assert flags == {"flag1", "flag2"}

    def test_spaced_em_dash_prose_preserved(self):
        command, args, flags = _parse_command_text("echo hello — world")
        assert command == "echo"
        assert args == "hello — world"
        assert flags == set()

    def test_tabs_and_newlines_around_command_and_flags(self):
        assert _parse_command_text("echo\nhello") == ("echo", "hello", set())
        assert _parse_command_text("echo line1\nline2") == ("echo", "line1\nline2", set())
        assert _parse_command_text("cmd arg\n--flag") == ("cmd", "arg", {"flag"})
        assert _parse_command_text("cmd --flag1\t--flag2 arg") == ("cmd", "arg", {"flag1", "flag2"})
        assert _parse_command_text("--") == ("--", "", set())

    def test_option_equals_whitespace_does_not_steal_next_arg(self):
        from slash_slacker.slash_slacker import _parse_command_invocation

        _cmd, _args, _flags, _opts, err = _parse_command_invocation(
            "greet --limit= bob",
            value_options=("limit",),
        )
        assert err == "Option '--limit' requires a value."

    def test_unclosed_quoted_option_with_escapes_falls_back_cleanly(self):
        from slash_slacker.slash_slacker import _parse_command_invocation

        cmd, args, _flags, opts, err = _parse_command_invocation(
            'greet --tag "foo\\"bar baz',
            value_options=("tag",),
        )
        assert err is None
        assert cmd == "greet"
        assert opts["tag"] == '"foo\\"bar'
        assert args == "baz"
