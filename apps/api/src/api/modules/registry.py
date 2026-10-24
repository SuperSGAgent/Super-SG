"""Application composition root; adding a business requires one registration."""

from api.modules.journey import journey_module
from api.platform.capabilities import CapabilityRegistry


def independent_modules():
    return CapabilityRegistry([journey_module()])
