"""Adapter factories that switch between Mock and live PyAnsys via config.USE_MOCK."""

from __future__ import annotations

from typing import Any

import config
from .mock_mapdl import MockMAPDL
from .mock_mechanical import MockMechanical


def create_mapdl(use_mock: bool | None = None, **kwargs: Any) -> Any:
    """Return ``MockMAPDL`` when mocking, or launch real PyMAPDL when offline."""
    mock_mode = config.is_mock_ansys(use_mock)
    if mock_mode:
        return MockMAPDL(**kwargs)

    from ansys.mapdl.core import launch_mapdl

    launch_kwargs: dict[str, Any] = {"nproc": config.MAPDL_NPROC}
    if config.MAPDL_EXEC_PATH is not None:
        launch_kwargs["exec_file"] = str(config.MAPDL_EXEC_PATH)
    launch_kwargs.update(kwargs)
    return launch_mapdl(**launch_kwargs)


def create_mechanical(use_mock: bool | None = None, **kwargs: Any) -> Any:
    """Return ``MockMechanical`` when mocking, or launch real PyMechanical offline."""
    mock_mode = config.is_mock_ansys(use_mock)
    if mock_mode:
        return MockMechanical(**kwargs)

    from ansys.mechanical.core import launch_mechanical

    launch_kwargs: dict[str, Any] = {}
    if config.MECHANICAL_PORT is not None:
        launch_kwargs["port"] = config.MECHANICAL_PORT
    launch_kwargs.update(kwargs)
    return launch_mechanical(**launch_kwargs)
