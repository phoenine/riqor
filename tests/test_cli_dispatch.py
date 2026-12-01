from __future__ import annotations

import argparse
import unittest

from tools import cli


class CommandDispatchTests(unittest.TestCase):
    def _choices(self) -> dict:
        parser = cli.build_parser()
        return next(
            action
            for action in parser._actions
            if isinstance(action, argparse._SubParsersAction)
        ).choices

    def test_every_subcommand_has_a_handler(self) -> None:
        missing = set(self._choices()) - set(cli._COMMANDS)
        self.assertEqual(missing, set(), "add the new subcommand to _COMMANDS")

    def test_no_handler_is_registered_for_a_removed_subcommand(self) -> None:
        stale = set(cli._COMMANDS) - set(self._choices())
        self.assertEqual(stale, set())
