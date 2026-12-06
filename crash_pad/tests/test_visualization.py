"""Headless Matplotlib visualization sanity tests."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

import matplotlib.pyplot as plt

from crash_pad.core.dynamics import DynamicConfig, PulseSpec, simulate_base_acceleration
from crash_pad.core.expansion_tube import ExpansionTubeAbsorber, ExpansionTubeParams
from crash_pad.viz.plotting import (
    plot_characteristics_dashboard,
    plot_cross_section,
    plot_dynamic_dashboard,
)


class TestVisualization(unittest.TestCase):
    def test_all_plots_render_to_png(self) -> None:
        params = ExpansionTubeParams(
            inner_diameter=0.070,
            thickness=0.0025,
            mandrel_diameter=0.082,
            cone_angle_deg=16.0,
            stroke_length=0.42,
            friction=0.12,
        )
        ab = ExpansionTubeAbsorber(params, "S235_mild_steel")
        pulse = PulseSpec(pulse_type="rect", amplitude_g=10.0, duration=0.050)
        dyn = simulate_base_acceleration(ab, pulse, DynamicConfig(mass=1000.0))

        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            fig_cs, ax = plt.subplots(figsize=(8, 4))
            plot_cross_section(ab, stroke=dyn.peak_stroke, ax=ax)
            p1 = tmp / "cross_section.png"
            fig_cs.savefig(p1)
            plt.close(fig_cs)

            p2 = tmp / "characteristics.png"
            fig_ch = plot_characteristics_dashboard(ab, stroke_preview=dyn.peak_stroke, save_path=p2)
            plt.close(fig_ch)

            p3 = tmp / "dynamic.png"
            fig_dy = plot_dynamic_dashboard(ab, dyn, target_accel_g=3.5, save_path=p3)
            plt.close(fig_dy)

            for path in (p1, p2, p3):
                self.assertTrue(path.exists())
                self.assertGreater(path.stat().st_size, 10_000)


if __name__ == "__main__":
    unittest.main()
