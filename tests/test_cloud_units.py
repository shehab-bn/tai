from configparser import ConfigParser
from pathlib import Path

import pytest


@pytest.mark.parametrize("name", ["api", "web"])
def test_cloud_services_use_hardened_unit_settings(name):
    unit = Path(__file__).resolve().parents[1] / f"deploy/cloud/tosai-{name}.service"
    config = ConfigParser()
    config.read(unit)
    service = config["Service"]
    assert service["CapabilityBoundingSet"] == ""
    assert set(service["RestrictAddressFamilies"].split()) == {"AF_UNIX", "AF_INET", "AF_INET6"}
    for option in ("ProtectKernelTunables", "ProtectKernelModules", "ProtectControlGroups",
                   "RestrictNamespaces", "LockPersonality", "RestrictSUIDSGID"):
        assert service.getboolean(option)
    assert service["SystemCallFilter"] == "@system-service"
    assert service["IPAddressAllow"] == "localhost"
    if name == "api":
        assert {"10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "169.254.0.0/16",
                "fc00::/7", "fe80::/10"} <= set(service["IPAddressDeny"].split())
    else:
        assert service["IPAddressDeny"] == "any"
        assert service["MemoryMax"] == "512M"
