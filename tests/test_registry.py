"""Tests for the module registry and the generator contract types."""

import numpy as np
import pytest

from pt_igarss.generators.base import (
    STATUS_SUCCESS,
    GeneratorResult,
    PointCloud,
    TreeGenerator,
    TreeRecord,
)
from pt_igarss.registry import (
    create_generator,
    get_generator_class,
    list_generators,
    register_generator,
)


@pytest.fixture(autouse=True)
def _isolated_registry(monkeypatch: pytest.MonkeyPatch) -> None:
    """Give each test a throwaway copy of the module-global registry."""
    from pt_igarss import registry

    monkeypatch.setattr(registry, "_GENERATORS", dict(registry._GENERATORS))


class _DummyGenerator(TreeGenerator):
    name = "dummy"

    def default_params(self, tree_code: str) -> dict:
        return {}

    def generate(self, tree: TreeRecord, params: dict) -> GeneratorResult:
        return GeneratorResult(
            tree_uid=tree.tree_uid, generator=self.name, status=STATUS_SUCCESS
        )


def test_register_and_get_roundtrip() -> None:
    @register_generator()
    class _RegDummy(_DummyGenerator):
        name = "reg-dummy"

    assert get_generator_class("reg-dummy") is _RegDummy
    assert "reg-dummy" in list_generators()


def test_explicit_name_registration() -> None:
    @register_generator("explicit-name")
    class _Named(_DummyGenerator):
        name = "ignored"

    assert get_generator_class("explicit-name") is _Named


def test_duplicate_registration_raises() -> None:
    @register_generator()
    class _DupA(_DummyGenerator):
        name = "dup-name"

    with pytest.raises(ValueError, match="already registered"):

        @register_generator()
        class _DupB(_DummyGenerator):
            name = "dup-name"


def test_registration_without_name_raises() -> None:
    with pytest.raises(ValueError, match="no name"):

        @register_generator()
        class _Nameless:
            pass


def test_unknown_generator_keyerror_lists_available() -> None:
    register_generator()(_DummyGenerator)
    with pytest.raises(KeyError) as excinfo:
        get_generator_class("no-such-generator")
    message = str(excinfo.value)
    assert "no-such-generator" in message
    assert "dummy" in message


def test_create_generator_instantiates() -> None:
    register_generator()(_DummyGenerator)
    gen = create_generator("dummy")
    assert isinstance(gen, TreeGenerator)
    assert gen.name == "dummy"


def test_point_cloud_validates_shapes() -> None:
    with pytest.raises(ValueError, match="shape"):
        PointCloud(xyz=np.zeros((4, 2)))
    with pytest.raises(ValueError, match="attribute"):
        PointCloud(
            xyz=np.zeros((4, 3)),
            attributes={"surface": np.array(["trunk"] * 3)},
        )


def test_tree_record_defaults() -> None:
    tree = TreeRecord(tree_uid="0001", dbh=0.3, ht=12.0, tree_code="52", x=1.0, y=2.0)
    assert tree.z == 0.0
