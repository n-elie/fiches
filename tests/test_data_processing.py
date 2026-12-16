"""
Tests pour app.utils.data_processing : fonctions pures testables sans UNIFI.
"""

import pytest
import numpy as np
import pyopenms as oms

from app.utils.data_processing import (
    RTRange,
    str_to_ionization_method,
    extract_trace_name,
    filter_centroid_peaks,
    downsample_profile,
    average_spectrum,
    centroid_experiment,
    load_mzml_spectra,
)


class TestRTRange:
    def test_init(self):
        rt = RTRange(low=1.0, high=2.0)
        assert rt.low == 1.0
        assert rt.high == 2.0

    def test_dataclass_fields(self):
        rt = RTRange(1.0, 2.0)
        assert rt.low == 1.0 and rt.high == 2.0


class TestStrToIonizationMethod:
    def test_esi(self):
        assert str_to_ionization_method('ESI') == oms.IonSource.IonizationMethod.ESI

    def test_case_insensitive(self):
        assert str_to_ionization_method('esi') == oms.IonSource.IonizationMethod.ESI

    def test_unknown_returns_null(self):
        assert str_to_ionization_method('NOTAMETHOD') == oms.IonSource.IonizationMethod.IONMETHODNULL

    def test_empty_string(self):
        assert str_to_ionization_method('') == oms.IonSource.IonizationMethod.IONMETHODNULL


class TestExtractTraceName:
    def test_returns_string(self):
        result = extract_trace_name('Function 1')
        assert isinstance(result, str)

    def test_with_prefix(self):
        result = extract_trace_name('MS Function 1')
        assert isinstance(result, str)


class TestFilterCentroidPeaks:
    def _make_spectrum(self, mzs, intensities):
        spec = oms.MSSpectrum()
        spec.set_peaks((np.array(mzs, dtype=np.float64), np.array(intensities, dtype=np.float64)))
        return spec

    def test_returns_spectrum(self):
        spec = self._make_spectrum([100.0, 200.0], [1e6, 1e6])
        result = filter_centroid_peaks(spec, abs_threshold=1e3, rel_threshold=0.01)
        assert result is not None
        mzs, _ = result.get_peaks()
        assert len(mzs) >= 0  # ne plante pas

    def test_empty_spectrum(self):
        spec = self._make_spectrum([], [])
        result = filter_centroid_peaks(spec)
        mzs, _ = result.get_peaks()
        assert len(mzs) == 0


class TestDownsampleProfile:
    def test_downsample_large(self):
        mzs = np.linspace(100, 200, 10000)
        intens = np.sin(mzs)
        spec = oms.MSSpectrum()
        spec.set_peaks((mzs, intens))
        result = downsample_profile(spec, max_points=100)
        mzs_out, _ = result.get_peaks()
        assert len(mzs_out) <= 100

    def test_small_spectrum_unchanged(self):
        mzs = np.array([100.0, 101.0, 102.0])
        intens = np.array([1.0, 2.0, 3.0])
        spec = oms.MSSpectrum()
        spec.set_peaks((mzs, intens))
        result = downsample_profile(spec, max_points=1000)
        mzs_out, _ = result.get_peaks()
        assert len(mzs_out) == 3
        
    def _make_profile_with_peak(self, center=150.0, half_width=0.5, n_peak_points=50, n_noise=5000):
        """Spectre profilé : un pic gaussien autour de `center` + bruit uniforme ailleurs."""
        rng = np.random.default_rng(42)
        peak_mz = np.linspace(center - half_width, center + half_width, n_peak_points)
        peak_int = 1000.0 * np.exp(-0.5 * ((peak_mz - center) / 0.1) ** 2)
        noise_mz = rng.uniform(100.0, 200.0, n_noise)
        noise_mz = noise_mz[(noise_mz < center - half_width - 0.1) | (noise_mz > center + half_width + 0.1)]
        noise_int = rng.uniform(0.0, 5.0, noise_mz.size)
        mzs = np.concatenate([peak_mz, noise_mz])
        intens = np.concatenate([peak_int, noise_int])
        order = np.argsort(mzs)
        spec = oms.MSSpectrum()
        spec.set_peaks((mzs[order], intens[order]))
        return spec, peak_mz

    def test_resolution_preserved_around_centroid_peak(self):
        spec, peak_mz = self._make_profile_with_peak()
        result = downsample_profile(spec, max_points=500, centroid_mzs=[150.0], peak_window=0.5)
        mzs_out, intens_out = result.get_peaks()
        assert len(mzs_out) <= 500
        # tous les points du pic dans la fenêtre doivent être conservés
        in_window = (peak_mz >= 149.5) & (peak_mz <= 150.5)
        assert np.all(np.isin(peak_mz[in_window], mzs_out))
        # le sommet du pic est conservé
        assert intens_out.max() > 900.0

    def test_noise_reduced_outside_peak_window(self):
        spec, peak_mz = self._make_profile_with_peak(n_noise=20000)
        result = downsample_profile(spec, max_points=300, centroid_mzs=[150.0], peak_window=0.5)
        mzs_out, _ = result.get_peaks()
        assert len(mzs_out) <= 300
        n_peak_kept = np.sum((mzs_out >= 149.5) & (mzs_out <= 150.5))
        assert n_peak_kept == len(peak_mz)
        n_noise_kept = len(mzs_out) - n_peak_kept
        assert n_noise_kept < 20000

    def test_fallback_threshold_without_centroid(self):
        mzs = np.linspace(100, 200, 5000)
        intens = np.where((mzs > 149) & (mzs < 151), 1000.0, 1.0)
        spec = oms.MSSpectrum()
        spec.set_peaks((mzs, intens))
        result = downsample_profile(spec, max_points=200)
        mzs_out, intens_out = result.get_peaks()
        assert len(mzs_out) <= 200
        # repli sans centroid_mzs : tous les points > 1 % du max conservés
        n_signal = np.sum((mzs > 149) & (mzs < 151))
        if n_signal <= 200:
            assert np.all(np.isin(mzs[(mzs > 149) & (mzs < 151)], mzs_out))

    def test_signal_larger_than_max_points(self):
        spec, _ = self._make_profile_with_peak(n_peak_points=2000, n_noise=100)
        result = downsample_profile(spec, max_points=100, centroid_mzs=[150.0], peak_window=0.5)
        mzs_out, _ = result.get_peaks()
        assert len(mzs_out) <= 100

    def test_sorted_output(self):
        spec, _ = self._make_profile_with_peak(n_noise=3000)
        result = downsample_profile(spec, max_points=200, centroid_mzs=[150.0])
        mzs_out, _ = result.get_peaks()
        assert np.all(np.diff(mzs_out) >= 0)


class TestAverageSpectrum:
    def test_average_with_spectra(self):
        exp = oms.MSExperiment()
        for i in range(3):
            spec = oms.MSSpectrum()
            spec.set_peaks((np.array([100.0 + i]), np.array([1000.0])))
            spec.setRT(i * 0.1 + 0.1)
            spec.setMSLevel(1)
            exp.addSpectrum(spec)
        result = average_spectrum(exp, RTRange(0.0, 0.5))
        mzs, intens = result.get_peaks()
        assert len(mzs) >= 1


class TestCentroidExperiment:
    def test_centroid_with_spectrum(self):
        exp = oms.MSExperiment()
        spec = oms.MSSpectrum()
        spec.set_peaks((np.array([100.0, 100.01, 100.02]), np.array([100.0, 1000.0, 100.0])))
        spec.setMSLevel(1)
        exp.addSpectrum(spec)
        result = centroid_experiment(exp)
        assert result is not None


class TestLoadMzmlSpectra:
    def test_nonexistent_raises(self):
        with pytest.raises(Exception):
            load_mzml_spectra('/nonexistent.mzML')

    def test_invalid_content_raises(self, tmp_path):
        f = tmp_path / 'bad.mzML'
        f.write_text('garbage')
        with pytest.raises(Exception):
            load_mzml_spectra(str(f))