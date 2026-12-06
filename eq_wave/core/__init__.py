"""Core wave mechanics, signal processing, verification, and 9-section reporting engine."""

from .materials import AcousticMedium, ElasticMaterial, MATERIALS, AIR_STP
from .signal_tools import (
    compute_fft_1d,
    compute_fk_dispersion_2d,
    estimate_group_velocity_tof,
    sound_power_level_db,
    sound_pressure_level_db,
    a_weighting_db,
)
from .verifier import WaveCheckResult, WaveVerificationReport, WaveVerifier
from .reporter import generate_wave_report

__all__ = [
    "ElasticMaterial",
    "AcousticMedium",
    "MATERIALS",
    "AIR_STP",
    "compute_fft_1d",
    "compute_fk_dispersion_2d",
    "estimate_group_velocity_tof",
    "sound_power_level_db",
    "sound_pressure_level_db",
    "a_weighting_db",
    "WaveCheckResult",
    "WaveVerificationReport",
    "WaveVerifier",
    "generate_wave_report",
]
