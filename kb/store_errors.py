"""The errors of a server collection for the readers that both stores share.

The shared readers name the classes of the module sqlite3 in their except lines. An error of the server is a subclass, so one line serves both
stores. Stopped has the text that SQLite gives to a statement that a handler ended."""
import sqlite3

HALTED = 'interrupted'


class Stopped(sqlite3.OperationalError):
    """The time limit or the caller ended the statement."""

    def __init__(self, text=HALTED):
        super().__init__(text)


class Refused(sqlite3.OperationalError):
    """The server refused the statement."""
