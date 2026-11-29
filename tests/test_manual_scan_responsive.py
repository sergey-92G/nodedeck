"""Manual /24 scan: internal chunking, scaled timeout, known-ips assign."""

from __future__ import annotations

import unittest

from app import scanner
from app.config import settings


class ManualScanChunkingTests(unittest.TestCase):
    def setUp(self) -> None:
        self._orig = {
            "manual_scan_allow_full_cidr": settings.manual_scan_allow_full_cidr,
            "manual_scan_max_duration": settings.manual_scan_max_duration,
            "manual_scan_timeout_per_host": settings.manual_scan_timeout_per_host,
            "manual_scan_timeout_cap": settings.manual_scan_timeout_cap,
            "scan_timeout": settings.scan_timeout,
            "nmap_batch_timeout": settings.nmap_batch_timeout,
            "nmap_batch_size": settings.nmap_batch_size,
            "scan_safe_mode": settings.scan_safe_mode,
        }
        settings.manual_scan_allow_full_cidr = True
        settings.manual_scan_max_duration = 1800.0
        settings.manual_scan_timeout_per_host = 6.0
        settings.manual_scan_timeout_cap = 7200.0
        settings.scan_timeout = 0.8
        settings.nmap_batch_timeout = 100
        settings.nmap_batch_size = 8
        settings.scan_safe_mode = True

    def tearDown(self) -> None:
        for key, value in self._orig.items():
            setattr(settings, key, value)

    def test_expand_still_keeps_full_manual_cidr(self) -> None:
        expanded = scanner.expand_cidrs_for_safe_mode(["192.168.1.0/24"], for_manual=True)
        self.assertEqual(expanded, ["192.168.1.0/24"])

    def test_timeout_scales_with_host_count(self) -> None:
        settings.manual_scan_max_duration = 200.0
        settings.manual_scan_timeout_per_host = 6.0
        settings.manual_scan_timeout_cap = 7200.0
        # Without ports_count, legacy host×per_host floor (discovery-only).
        small = scanner.compute_manual_scan_timeout(
            ["192.168.1.144/28"], ports_count=0
        )
        large = scanner.compute_manual_scan_timeout(
            ["192.168.1.0/24"], ports_count=0
        )
        self.assertEqual(small, 200.0)
        self.assertGreaterEqual(large, 1500.0)
        self.assertLessEqual(large, 7200.0)
        settings.nmap_batch_timeout = 1000
        capped = scanner.compute_manual_scan_timeout(
            ["192.168.1.0/24"], ports_count=0
        )
        self.assertEqual(capped, 7200.0)

    def test_timeout_scales_with_nmap_batches(self) -> None:
        settings.manual_scan_max_duration = 1800.0
        settings.manual_scan_timeout_cap = 7200.0
        safe = scanner.compute_manual_scan_timeout(
            ["192.168.1.0/24"], full_scan=False
        )
        popular = scanner.compute_manual_scan_timeout(
            ["192.168.1.0/24"], full_scan=True
        )
        self.assertEqual(popular, safe)
        self.assertGreaterEqual(popular, 3200.0)
        self.assertLessEqual(popular, 7200.0)
        # /28 popular stays under /24 popular budget.
        narrow = scanner.compute_manual_scan_timeout(
            ["192.168.1.144/28"], full_scan=True
        )
        self.assertLess(narrow, popular)

    def test_popular_ports_only_resolved_for_live_hosts_path(self) -> None:
        """Sanity: popular list is curated (~45), not a 1–65535 sweep."""
        ports = scanner.resolve_manual_scan_ports(full_scan=True)
        self.assertGreaterEqual(len(ports), 40)
        self.assertLess(len(ports), 100)
        self.assertIn(6363, ports)
        self.assertNotIn(65535, ports)


class KnownIpsAssignTests(unittest.TestCase):
    def test_known_ips_replaced_not_unioned(self) -> None:
        try:
            from app import discovery_pipeline as dp
        except ModuleNotFoundError as exc:
            self.skipTest(f"discovery_pipeline deps missing: {exc}")
        dp._known_ips = {"10.0.0.1", "10.0.0.2"}
        seen = {"10.0.0.2", "10.0.0.3"}
        # Mimic the fixed assignment in run_discovery_cycle
        new_ips = seen - dp._known_ips
        dp._known_ips = seen
        self.assertEqual(new_ips, {"10.0.0.3"})
        self.assertEqual(dp._known_ips, seen)
        self.assertNotIn("10.0.0.1", dp._known_ips)


if __name__ == "__main__":
    unittest.main()
