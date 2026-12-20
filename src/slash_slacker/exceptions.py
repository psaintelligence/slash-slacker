class SlashSlackerException(Exception):
    """
    Base Exception for all Slash Slacker Exceptions
    """


class NoSigningSecretException(SlashSlackerException):
    """
    Exception raised when no signing secret is provided.
    """


class DuplicateCommandException(SlashSlackerException):
    """
    Exception raised when a command is registered twice.
    """


class MultipleSlashSlackerRequestParametersException(SlashSlackerException):
    """
    Exception raised when a command function has multiple SlashSlackerRequest parameters.
    """


class ParamAfterUnknownLengthListException(SlashSlackerException):
    """
    Exception raised when a command function has a parameter after an UnknownLengthList parameter.
    """


class InvalidDefaultValueException(SlashSlackerException):
    """
    Exception raised when a command function has a parameter with an invalid default value.
    """


class InvalidAnnotationException(SlashSlackerException):
    """
    Exception raised when a command function has a parameter with an invalid annotation.
    """
