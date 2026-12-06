"""Wave signal processing utilities: 1D FFT, 2D f-k dispersion extraction, ToF group velocity, dB scales."""

from __future__ import annotations

from typing import Tuple

import numpy as np
from scipy.signal import hilbert


def compute_fft_1d(signal: np.ndarray, dt: float, window: bool = True) -> Tuple[np.ndarray, np.ndarray]:
    """Return (freqs_hz, single_sided_amplitude) of a real 1D time signal."""
    n = len(signal)
    if window:
        w = np.hanning(n)
        scale = 2.0 / np.sum(w)
        sig = signal * w
    else:
        scale = 2.0 / n
        sig = signal
    freqs = np.fft.rfftfreq(n, d=dt)
    amp = np.abs(np.fft.rfft(sig)) * scale
    amp[0] *= 0.5
    return freqs, amp


def compute_fk_dispersion_2d(
    field_xt: np.ndarray, dx: float, dt: float
) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Compute 2D-FFT wavenumber-frequency (k, f) dispersion spectrum from space-time wavefield u(x, t).

    Parameters
    ----------
    field_xt : ndarray, shape (Nx, Nt)
        Space-time wavefield sampled uniformly at spacing dx [m] and time step dt [s].
    dx : float
        Spatial grid spacing [m].
    dt : float
        Time step [s].

    Returns
    -------
    k_pos : ndarray [rad/m]
        Positive spatial wavenumbers (rad/m).
    f_pos : ndarray [Hz]
        Positive frequencies (Hz).
    mag_kf : ndarray, shape (len(k_pos), len(f_pos))
        Normalized 2D-FFT magnitude spectrum.
    """
    nx, nt = field_xt.shape
    wx = np.hanning(nx)[:, None]
    wt = np.hanning(nt)[None, :]
    win_field = field_xt * wx * wt

    # Zero-pad 2x for smooth dispersion ridges
    nk = int(2 ** np.ceil(np.log2(max(2 * nx, 256))))
    nf = int(2 ** np.ceil(np.log2(max(2 * nt, 512))))

    spec = np.fft.fft2(win_field, s=(nk, nf))
    k_all = 2.0 * np.pi * np.fft.fftfreq(nk, d=dx)
    f_all = np.fft.fftfreq(nf, d=dt)

    k_mask = k_all >= 0
    f_mask = f_all >= 0
    k_pos = k_all[k_mask]
    f_pos = f_all[f_mask]
    # Combine +/-k branches symmetrically so both right- and left-going waves appear on +k axis
    mag_pos = np.abs(spec[np.ix_(k_mask, f_mask)])
    mag_neg = np.abs(np.flip(spec[np.ix_(~k_mask, f_mask)], axis=0))
    n_min = min(mag_pos.shape[0], mag_neg.shape[0])
    mag_comb = mag_pos.copy()
    mag_comb[:n_min] = np.maximum(mag_comb[:n_min], mag_neg[:n_min])
    peak = float(np.max(mag_comb)) + 1e-30
    return k_pos, f_pos, mag_comb / peak


def estimate_group_velocity_tof(
    sig_a: np.ndarray, sig_b: np.ndarray, dt: float, distance: float
) -> Tuple[float, float]:
    """Estimate wavepacket group velocity c_g = distance / delta_t using Hilbert envelope peak arrival."""
    env_a = np.abs(hilbert(sig_a))
    env_b = np.abs(hilbert(sig_b))
    t_a = float(np.argmax(env_a)) * dt
    t_b = float(np.argmax(env_b)) * dt
    delta_t = t_b - t_a
    cg = distance / delta_t if abs(delta_t) > 1e-12 else np.nan
    return float(cg), float(delta_t)


def sound_power_level_db(power_w: np.ndarray | float, w_ref: float = 1e-12) -> np.ndarray:
    """Acoustic sound power level L_w [dB re 1 pW]."""
    arr = np.asarray(power_w, dtype=float)
    return 10.0 * np.log10(np.maximum(arr, 1e-30) / w_ref)


def sound_pressure_level_db(p_rms_pa: np.ndarray | float, p_ref: float = 20e-6) -> np.ndarray:
    """Acoustic sound pressure level L_p [dB re 20 uPa]."""
    arr = np.asarray(p_rms_pa, dtype=float)
    return 20.0 * np.log10(np.maximum(arr, 1e-30) / p_ref)


def a_weighting_db(freqs_hz: np.ndarray) -> np.ndarray:
    """Standard IEC 61672 A-weighting curve [dB] vs frequency [Hz]."""
    f = np.maximum(np.asarray(freqs_hz, dtype=float), 1.0)
    f2 = f**2
    num = (12194.0**2) * (f**4)
    den = (
        (f2 + 20.6**2)
        * np.sqrt((f2 + 107.7**2) * (f2 + 737.9**2))
        * (f2 + 12194.0**2)
    )
    ra = num / den
    return 20.0 * np.log10(ra) + 2.0
