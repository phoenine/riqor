from __future__ import annotations

import unittest

from tools.artifact_record import ArtifactRecordError
from tools.artifacts import ArtifactActionError
from tools.bootstrap import InitError
from tools.contracts import ContractError
from tools.environment import EnvironmentFileError
from tools.errors import AgentNextError
from tools.knowledge import KnowledgeError
from tools.lifecycle import LifecycleError
from tools.registration import RegistrationError
from tools.run_access import RunAccessError
from tools.workflow_registry import WorkflowRegistryError


class ErrorBaseTests(unittest.TestCase):
    def test_every_recoverable_error_shares_one_base(self) -> None:
        for error in (
            ArtifactActionError,
            ArtifactRecordError,
            ContractError,
            EnvironmentFileError,
            InitError,
            KnowledgeError,
            LifecycleError,
            RegistrationError,
            RunAccessError,
            WorkflowRegistryError,
        ):
            with self.subTest(error=error.__name__):
                self.assertTrue(issubclass(error, AgentNextError))
                self.assertTrue(issubclass(error, ValueError))

    def test_one_except_clause_catches_any_recoverable_failure(self) -> None:
        try:
            raise KnowledgeError("page is stale")
        except AgentNextError as exc:
            self.assertEqual(str(exc), "page is stale")
        else:  # pragma: no cover - the raise above always matches
            self.fail("AgentNextError did not catch a subclass")
